import logging
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from cryptography.fernet import Fernet
from fastapi import HTTPException
from sqlalchemy.orm import Session, sessionmaker

from ..core.ssh import HostKeyRequired, SSHConnectionError, open_ssh_connection
from ..core.ssh_commands import CommandExecutionError, run_command
from ..inspection_models import InspectionTask
from ..models import Host, utc_now
from ..repositories import inspections as repository
from ..repositories.ssh_connections import get_asset
from ..schemas.inspections import CheckPayload, InspectionConfig, InspectionInput
from .inspection_checks import InspectionCheckError, collect
from .ssh_assets import resolve_plan

logger = logging.getLogger(__name__)
MAX_INSPECTION_WORKERS = 4
MAX_PENDING_HOSTS = 64


class InspectionManager:
    def __init__(self, sessions: sessionmaker[Session], cipher: Fernet,
                 on_completed: Callable[[str, threading.Event], None] | None = None):
        self.sessions = sessions
        self.cipher = cipher
        self.on_completed = on_completed
        self.lock = threading.Lock()
        self.stopping = threading.Event()
        self.active: set[int] = set()
        self.tasks: dict[str, tuple[threading.Event, int]] = {}
        self.persistence_failed = threading.Event()
        with sessions() as session:
            repository.interrupt_unfinished(session)
        self.executor = ThreadPoolExecutor(max_workers=MAX_INSPECTION_WORKERS, thread_name_prefix="inspection")

    @staticmethod
    def record_preflight_failures(task: InspectionTask, failed_ids: set[int]) -> None:
        # 和计划确认一起提交，避免已知失败的主机再次发起 SSH 连接。
        now = utc_now()
        for host in task.hosts:
            if host.host_id not in failed_ids:
                continue
            host.status = "failed"
            host.failure_code = "ssh_preflight_failed"
            host.finished_at = now
            for check in host.checks:
                check.status = "skipped"
                check.error_code = host.failure_code
                check.finished_at = now
        task.completed_hosts = task.failed_hosts = len(failed_ids)
        if task.failed_hosts == task.host_count:
            task.status = "failed"
            task.finished_at = now

    def start(self, session: Session, data: InspectionInput, config: InspectionConfig,
              before_commit: Callable[[InspectionTask], None] | None = None,
              cancel: threading.Event | None = None) -> InspectionTask:
        connection = session.connection()
        # SELECT 可只开启 Session 逻辑事务；AI 入口则已持有 BEGIN IMMEDIATE 写事务。
        if not connection.connection.driver_connection.in_transaction:
            connection.exec_driver_sql("BEGIN IMMEDIATE")
        else:
            # 复用真实事务；无行更新确保其持写锁，也不误把显式读事务当作写事务。
            connection.exec_driver_sql("UPDATE inspection_tasks SET id = id WHERE 0")
        snapshots = []
        for selected in data.hosts:
            asset = get_asset(session, "host", selected.id)
            if not isinstance(asset, Host):
                raise HTTPException(404, "主机不存在")
            if asset.version != selected.version:
                raise HTTPException(409, "主机已变更，请刷新后重试")
            plan = resolve_plan(session, self.cipher, "host", selected.id)
            snapshots.append({"host_id": asset.id, "asset_created_at": asset.created_at,
                              "host_name": asset.name or asset.address, "address": plan.target.address,
                              "port": asset.port, "username": asset.username,
                              "group_name": repository.get_group_name(session, asset.group_id),
                              "asset_snapshot": plan.snapshot})
        host_ids = {item.id for item in data.hosts}
        unsubmitted_run_ids = []
        unsubmitted_host_ids: set[int] = set()
        with self.lock:
            if self.stopping.is_set() or self.persistence_failed.is_set() or len(self.active) + len(host_ids) > MAX_PENDING_HOSTS:
                raise HTTPException(503, "巡检队列不可用")
            if self.active & host_ids:
                raise HTTPException(409, "所选主机已有巡检正在执行")
            task = repository.create_task(session, data, snapshots, config, before_commit)
            queued = [host for host in task.hosts if host.status == "queued"]
            notify_completed = task.status in repository.TERMINAL
            self.active.update(host.host_id for host in queued)
            cancel = cancel if cancel is not None else threading.Event()
            # 调度本身占一个计数，直到完成回调交接后才释放，避免活动状态出现空档。
            self.tasks[task.id] = (cancel, len(queued) + 1)
            for index, host in enumerate(queued):
                try:
                    self.executor.submit(self._run_host, task.id, host.id, host.host_id, cancel)
                except Exception as exc:
                    logger.error("Inspection task %s dispatch failed: %s", task.id, type(exc).__name__)
                    unsubmitted = queued[index:]
                    task_id = task.id
                    unsubmitted_run_ids = [item.id for item in unsubmitted]
                    unsubmitted_host_ids = {item.host_id for item in unsubmitted}
                    remaining = self.tasks[task_id][1] - len(unsubmitted)
                    self.tasks[task_id] = (cancel, remaining)
                    session.rollback()
                    break
        try:
            # 创建提交已释放写锁；调度失败的落库不能在 manager lock 内重新等待写锁。
            if unsubmitted_run_ids:
                with self.sessions() as update_session:
                    try:
                        repository.interrupt_unsubmitted(update_session, task.id, unsubmitted_run_ids)
                    except Exception:
                        self.persistence_failed.set()
                        raise
                session.expire_all()
                task = repository.get_task(session, task.id)
                notify_completed = task.status in repository.TERMINAL
            if notify_completed and self.on_completed is not None and not cancel.is_set():
                self.on_completed(task.id, cancel)
            return task
        finally:
            if unsubmitted_host_ids:
                with self.lock:
                    self.active.difference_update(unsubmitted_host_ids)
            self._release_task(task.id)

    def _release_task(self, task_id: str, host_id: int | None = None) -> None:
        with self.lock:
            if host_id is not None:
                self.active.discard(host_id)
            state = self.tasks.get(task_id)
            if state is not None:
                cancel, remaining = state
                if remaining == 1:
                    self.tasks.pop(task_id, None)
                else:
                    self.tasks[task_id] = (cancel, remaining - 1)

    def cancel(self, task_id: str) -> None:
        with self.lock:
            state = self.tasks.get(task_id)
            if state is not None:
                state[0].set()

    def activity(self, task_ids: list[str]) -> tuple[bool, bool]:
        with self.lock:
            events = [self.tasks[task_id][0] for task_id in task_ids if task_id in self.tasks]
            return bool(events), any(event.is_set() for event in events)

    def close(self) -> None:
        with self.lock:
            self.stopping.set()
            for event, _ in self.tasks.values():
                event.set()
        self.executor.shutdown(wait=True, cancel_futures=True)
        with self.sessions() as session:
            repository.interrupt_unfinished(session)

    def _run_host(self, task_id: str, run_id: str, host_id: int, cancel: threading.Event) -> None:
        def save(session: Session) -> None:
            try:
                session.commit()
            except Exception:
                self.persistence_failed.set()
                raise

        try:
            with self.sessions() as session:
                host = repository.get_host_run(session, run_id)
                task = repository.get_task(session, task_id)
                if host is None or task is None:
                    raise ValueError("巡检记录不存在")
                config = InspectionConfig.model_validate(task.config)
                deadline = time.monotonic() + config.host_timeout_seconds
                interrupted = cancel.is_set() or self.stopping.is_set()
                failure_code = "interrupted" if interrupted else None
                if not interrupted:
                    host.status = "running"
                    host.started_at = utc_now()
                    save(session)
                    repository.summarize_task(session, task_id)
                try:
                    if not interrupted and not cancel.is_set():
                        plan = resolve_plan(session, self.cipher, "host", host_id)
                        if plan.snapshot != host.asset_snapshot:
                            raise HTTPException(409, "资产已变更")
                        session.rollback()
                        if cancel.is_set() or self.stopping.is_set():
                            failure_code, interrupted = "interrupted", True
                        else:
                            with open_ssh_connection(plan.target, plan.jump, timeout_seconds=config.host_timeout_seconds) as client:
                                for check in host.checks:
                                    if cancel.is_set() or self.stopping.is_set() or self.persistence_failed.is_set():
                                        failure_code, interrupted = "interrupted", True
                                        break
                                    if time.monotonic() >= deadline:
                                        failure_code = "timeout"
                                        break
                                    check.status = "running"
                                    check.started_at = utc_now()
                                    save(session)
                                    try:
                                        runner = lambda command: run_command(
                                            client, command, config.command_timeout_seconds, deadline, cancel=cancel)
                                        payload = collect(check.check_id, runner, config)
                                        check.payload = payload.model_dump(mode="json")
                                        check.conclusion = payload.conclusion
                                        check.status = "completed"
                                    except CommandExecutionError as exc:
                                        if exc.code == "interrupted":
                                            check.status, check.error_code = "interrupted", "interrupted"
                                            failure_code, interrupted = "interrupted", True
                                        else:
                                            check.status, check.error_code = "failed", exc.code
                                            if not exc.connected:
                                                failure_code = "connection"
                                    except InspectionCheckError as exc:
                                        check.status, check.error_code = "failed", exc.code
                                    except Exception as exc:
                                        check.status, check.error_code = "failed", "internal"
                                        logger.error("Inspection check %s/%s failed: %s", run_id, check.check_id, type(exc).__name__)
                                    check.finished_at = utc_now()
                                    save(session)
                                    # 不对断开的会话自动重连，剩余检查明确标记为未执行。
                                    if failure_code is not None:
                                        break
                except HostKeyRequired:
                    failure_code = "host_key_required"
                except SSHConnectionError as exc:
                    failure_code = exc.code
                except HTTPException:
                    failure_code = "asset_changed"
                except Exception as exc:
                    if self.persistence_failed.is_set():
                        raise
                    failure_code = "internal"
                    logger.error("Inspection host %s failed: %s", run_id, type(exc).__name__)
                if cancel.is_set() or self.stopping.is_set():
                    failure_code, interrupted = "interrupted", True
                for check in host.checks:
                    if check.status in ("queued", "running"):
                        check.status = "interrupted" if interrupted else "skipped"
                        check.error_code = failure_code or "not_executed"
                        check.finished_at = utc_now()
                successes = sum(check.status == "completed" for check in host.checks)
                host.status = "interrupted" if interrupted else (
                    "completed" if successes == len(host.checks) else "partial" if successes else "failed")
                host.failure_code = failure_code or ("check_failed" if host.status != "completed" else None)
                host.finished_at = utc_now()
                save(session)
                completed = repository.summarize_task(session, task_id)
        except Exception as exc:
            # 落库失败后不继续接受任务或展示陈旧状态；恢复数据库并重启后标记未完成项中断。
            self.persistence_failed.set()
            logger.error("Inspection host %s persistence failed: %s", run_id, type(exc).__name__)
        else:
            if completed and self.on_completed is not None and not cancel.is_set():
                # 主机结果已提交，后续报告或任务唤醒失败由对应执行器处理。
                try:
                    self.on_completed(task_id, cancel)
                except Exception as exc:
                    logger.error("Inspection completion callback task=%s failed: %s", task_id, type(exc).__name__)
                    raise
        finally:
            self._release_task(task_id, host_id)

    def ensure_available(self) -> None:
        if self.persistence_failed.is_set():
            raise HTTPException(503, "巡检记录持久化失败")
