"""直接执行查看命令，或执行用户已确认的非破坏性修改计划。"""

import logging
import shlex
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import PurePosixPath
from uuid import uuid4

from cryptography.fernet import Fernet
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy.orm import Session, sessionmaker

from ..ai_models import AIProposal
from ..core.ssh import HostKeyRequired, SSHConnectionError, open_ssh_connection
from ..core.ssh_workflows import CommandStep, WorkflowEvent, run_workflow
from ..repositories import ai as repository
from ..schemas.ai import OperationExecution, OperationHostResult, OperationInput, OperationStepResult
from .ai_command_policy import validate_command
from .ssh_assets import ConnectionPlan, resolve_plan

logger = logging.getLogger(__name__)
MAX_OPERATION_WORKERS = 4


class AIOperationManager:
    def __init__(self, sessions: sessionmaker[Session], cipher: Fernet):
        self.sessions, self.cipher = sessions, cipher
        self.guard = threading.Lock()
        self.stopping = threading.Event()
        self.persistence_failed = threading.Event()
        self.tasks: dict[str, tuple[str, threading.Event, set[int]]] = {}
        self.on_completed: Callable[[str], None] | None = None
        with sessions() as session:
            repository.interrupt_operations(session)
        self.executor = ThreadPoolExecutor(max_workers=MAX_OPERATION_WORKERS, thread_name_prefix="ai-operation")

    def ensure_available(self) -> None:
        if self.persistence_failed.is_set():
            raise HTTPException(503, "运维执行记录保存失败，结果尚未确认，请恢复存储后重启服务")

    def activity(self, session_id: str) -> tuple[bool, bool]:
        self.ensure_available()
        with self.guard:
            events = [cancel for owner, cancel, _ in self.tasks.values() if owner == session_id]
            return bool(events), any(cancel.is_set() for cancel in events)

    def ensure_idle(self, session_id: str) -> None:
        if self.activity(session_id)[0]:
            raise HTTPException(409, "会话的运维命令仍在执行，请等待执行结束")

    def cancel(self, session_id: str) -> None:
        with self.guard:
            for owner, cancel, _ in self.tasks.values():
                if owner == session_id:
                    cancel.set()

    def close(self) -> None:
        with self.guard:
            self.stopping.set()
            for _, cancel, _ in self.tasks.values():
                cancel.set()
        self.executor.shutdown(wait=True)
        with self.sessions() as session:
            repository.interrupt_operations(session)

    def start(self, session: Session, proposal: AIProposal, cancelled: threading.Event) -> None:
        try:
            data = OperationInput(name=proposal.name, host_ids=[host["id"] for host in proposal.hosts],
                                  commands=proposal.commands)
        except (KeyError, ValidationError):
            raise HTTPException(409, "运维计划无效，请重新准备") from None
        try:
            kinds = [validate_command(command.command)[0] for command in data.commands]
        except ValueError:
            raise HTTPException(409, "运维计划包含禁止或无法可靠分类的命令") from None
        if "modify" not in kinds:
            raise HTTPException(409, "查看命令无需计划，请在对话中直接查询")
        plans, secrets = self._prepare(session, data, proposal.hosts)
        execution = self._execution(data, proposal.hosts)
        proposal_id, session_id = proposal.id, proposal.session_id
        host_ids = set(data.host_ids)
        with self.guard:
            self.ensure_available()
            if self.stopping.is_set() or len(self.tasks) >= MAX_OPERATION_WORKERS:
                raise HTTPException(503, "运维执行器不可用")
            if any(owner == session_id or targets & host_ids for owner, _, targets in self.tasks.values()):
                raise HTTPException(409, "会话或目标主机已有运维命令正在执行")
            if cancelled.is_set():
                raise HTTPException(409, "请求已取消")
            cancel = threading.Event()
            # 后台取消信号独立于确认 HTTP 请求，断开确认响应不会重复提交或重跑命令。
            self.tasks[proposal_id] = (session_id, cancel, host_ids)
            proposal.status = "confirmed"
            proposal.execution = execution
            try:
                session.commit()
            except Exception:
                self.tasks.pop(proposal_id)
                raise
            try:
                self.executor.submit(self._run, proposal_id, plans, data, execution, secrets, cancel)
            except Exception as exc:
                self.tasks.pop(proposal_id)
                self._skip_remaining(execution, "dispatch_failed")
                execution["status"], execution["error_code"] = "failed", "dispatch_failed"
                self._save(proposal_id, execution)
                logger.error("AI operation %s dispatch failed: %s", proposal_id, type(exc).__name__)

    def _prepare(self, session: Session, data: OperationInput, hosts: list[dict]) -> tuple[list[ConnectionPlan], tuple[str, ...]]:
        plans: list[ConnectionPlan] = []
        for host in hosts:
            plan = resolve_plan(session, self.cipher, "host", host["id"])
            if (plan.version != host["version"] or not host.get("asset_snapshot")
                    or plan.snapshot != host["asset_snapshot"]):
                raise HTTPException(409, "主机已变更，请重新准备运维计划")
            for endpoint in (plan.jump, plan.target):
                if endpoint is not None and endpoint.trusted_key is None:
                    raise HTTPException(409, {"code": "ssh_identity_required", "target": {
                        "target_type": endpoint.target_type, "target_id": endpoint.target_id}})
            plans.append(plan)
        secrets = tuple(secret for plan in plans for endpoint in (plan.target, plan.jump) if endpoint is not None
                        for secret in (endpoint.password, endpoint.private_key) if secret)
        secret_parts = set(secrets)
        secret_parts.update(line for secret in secrets for line in secret.splitlines() if len(line) > 3)
        if any(secret in command.command for secret in secret_parts for command in data.commands):
            raise HTTPException(422, "运维命令不能包含连接凭据")
        return plans, secrets

    @staticmethod
    def _execution(data: OperationInput, hosts: list[dict]) -> dict:
        return OperationExecution(hosts=[OperationHostResult(
            id=host["id"], name=host["name"], address=host["address"],
            steps=[OperationStepResult(name=command.name) for command in data.commands])
            for host in hosts]).model_dump(mode="json")

    def readonly(self, session_id: str, data: OperationInput, hosts: list[dict], *,
                 save: Callable[[dict], None], cancel: threading.Event | None = None,
                 can_dispatch: Callable[[], bool] | None = None,
                 deadline: float | None = None) -> dict:
        if any(validate_command(command.command)[0] != "read" for command in data.commands):
            raise HTTPException(422, "直接执行仅接受查看命令")
        with self.sessions() as session:
            plans, secrets = self._prepare(session, data, hosts)
        execution = self._execution(data, hosts)
        cancel = cancel if cancel is not None else threading.Event()
        task_id, host_ids = uuid4().hex, set(data.host_ids)
        with self.guard:
            self.ensure_available()
            if self.stopping.is_set() or len(self.tasks) >= MAX_OPERATION_WORKERS:
                raise HTTPException(503, "运维执行器不可用")
            if any(owner == session_id or targets & host_ids for owner, _, targets in self.tasks.values()):
                raise HTTPException(409, "会话或目标主机已有运维命令正在执行")
            if cancel.is_set():
                raise HTTPException(409, "请求已取消")
            self.tasks[task_id] = (session_id, cancel, host_ids)
        try:
            # 派发前、步骤边界及完成后独立保存，后续模型失败不丢失执行事实。
            self.executor.submit(self._execute, plans, data, execution, secrets, cancel,
                                 lambda: save(execution), deadline, can_dispatch, readonly=True).result()
            return {"name": data.name, "commands": [command.model_dump() for command in data.commands],
                    "execution": execution}
        finally:
            with self.guard:
                self.tasks.pop(task_id, None)

    def _save(self, proposal_id: str, execution: dict) -> None:
        try:
            with self.sessions() as session:
                repository.save_operation_execution(session, proposal_id, execution)
        except Exception:
            self.persistence_failed.set()
            raise

    @staticmethod
    def _skip_remaining(execution: dict, code: str) -> None:
        for host in execution["hosts"]:
            if host["status"] == "queued":
                host["status"], host["error_code"] = "skipped", code
            for step in host["steps"]:
                if step["status"] == "queued":
                    step["status"], step["error_code"] = "skipped", "not_executed"

    def _check_plan(self, expected: ConnectionPlan) -> None:
        with self.sessions() as session:
            current = resolve_plan(session, self.cipher, "host", expected.target.target_id)
            if current.snapshot != expected.snapshot or current.target != expected.target or current.jump != expected.jump:
                raise HTTPException(409, "资产、凭据或服务器信任已变更")

    def _run_host(self, host: dict, plan: ConnectionPlan, data: OperationInput,
                  secrets: tuple[str, ...], cancel: threading.Event, save: Callable[[], None],
                  deadline: float | None = None, can_dispatch: Callable[[], bool] | None = None,
                  *, readonly: bool) -> None:
        host["status"] = "running"
        save()

        def record(event: WorkflowEvent) -> None:
            if self.persistence_failed.is_set():
                raise RuntimeError("执行记录保存失败")
            if event.kind == "step_start":
                self._check_plan(plan)
                if can_dispatch is not None and not can_dispatch():
                    cancel.set()
                    return
                host["steps"][event.step_index]["status"] = "running"
                # 派发前落库；服务崩溃后对未取得退出码的步骤保守标记为未知，绝不重跑。
                save()
            elif event.kind == "output":
                host["steps"][event.step_index][event.stream] += event.text
            elif event.kind == "step_end":
                host["steps"][event.step_index].update(
                    status=event.status, exit_status=event.exit_status, error_code=event.error_code)
                save()

        try:
            self._check_plan(plan)
            if cancel.is_set():
                host["status"], host["error_code"] = "failed", "interrupted"
                return
            steps = []
            for command in data.commands:
                _, normalized = validate_command(command.command)
                # sudo 自身也可能返回 1，只有直接执行的 grep 能明确判定未匹配。
                direct_grep = readonly and PurePosixPath(shlex.split(normalized)[0]).name == "grep"
                steps.append(CommandStep(command.name, normalized, command.timeout_seconds,
                                         success_exit_codes=(0, 1) if direct_grep else (0,)))
            remaining = deadline - time.monotonic() if deadline is not None else 900
            if remaining <= 0:
                host["status"], host["error_code"] = "failed", "timeout"
                return
            with open_ssh_connection(plan.target, plan.jump, timeout_seconds=remaining) as client:
                remaining = deadline - time.monotonic() if deadline is not None else 900
                if remaining <= 0:
                    host["status"], host["error_code"] = "failed", "timeout"
                    return
                result = run_workflow(client, steps, min(900, remaining),
                                      on_event=record, cancel=cancel, secrets=secrets)
            host["status"], host["error_code"] = result.status, result.error_code
            host["steps"] = [asdict(step) for step in result.steps]
        except HostKeyRequired:
            host["status"], host["error_code"] = "failed", "host_key_required"
        except SSHConnectionError as exc:
            host["status"], host["error_code"] = "failed", exc.code
        except HTTPException as exc:
            host["status"], host["error_code"] = "failed", "configuration" if exc.status_code == 422 else "asset_changed"
        except Exception as exc:
            if self.persistence_failed.is_set():
                raise
            host["status"], host["error_code"] = "failed", "internal"
            logger.error("AI operation host %s failed: %s", host["id"], type(exc).__name__)
        finally:
            # 异常发生在派发标记之后时，无法证明命令没有执行。
            for step in host["steps"]:
                if step["status"] == "running":
                    step["status"], step["error_code"] = "unknown", host["error_code"] or "unknown"
                    host["status"] = "unknown"

    def _execute(self, plans: list[ConnectionPlan], data: OperationInput, execution: dict,
                 secrets: tuple[str, ...], cancel: threading.Event, save: Callable[[], None],
                 deadline: float | None = None, can_dispatch: Callable[[], bool] | None = None,
                 *, readonly: bool = False) -> None:
        execution["status"] = "running"
        save()
        for host, plan in zip(execution["hosts"], plans):
            if cancel.is_set() or self.stopping.is_set() or (can_dispatch is not None and not can_dispatch()):
                execution["status"], execution["error_code"] = "interrupted", "interrupted"
                break
            self._run_host(host, plan, data, secrets, cancel, save, deadline, can_dispatch, readonly=readonly)
            save()
            if host["status"] != "succeeded":
                execution["status"] = host["status"]
                if host["error_code"] == "interrupted" and host["status"] != "unknown":
                    execution["status"] = "interrupted"
                execution["error_code"] = host["error_code"]
                break
        else:
            execution["status"] = "succeeded"
        self._skip_remaining(execution, execution["error_code"] or "not_executed")
        save()

    def _run(self, proposal_id: str, plans: list[ConnectionPlan], data: OperationInput,
             execution: dict, secrets: tuple[str, ...], cancel: threading.Event) -> None:
        try:
            self._execute(plans, data, execution, secrets, cancel, lambda: self._save(proposal_id, execution))
        except Exception as exc:
            self.persistence_failed.set()
            logger.error("AI operation %s persistence failed: %s", proposal_id, type(exc).__name__)
        finally:
            with self.guard:
                self.tasks.pop(proposal_id, None)
        if not self.persistence_failed.is_set() and self.on_completed is not None:
            self.on_completed(proposal_id)
