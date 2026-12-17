"""单进程 Agent 批次调度、持久状态及控制提交。"""

from contextlib import contextmanager
from datetime import timezone
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import logging
import queue
import sqlite3
import threading
from time import monotonic_ns
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from ..ai_models import (AGENT_TASK_TERMINAL, AGENT_WORK_IN_FLIGHT,
                         AIAgentTask, AIAgentWork, AIMessage, AIMessageAttachment, AIProposal, AIToolHistory)
from ..inspection_models import InspectionAIReport, InspectionTask
from ..models import utc_now
from ..repositories import ai as conversations
from ..repositories import ai_tasks as repository
from ..schemas.ai import (AgentControlResult, AgentTaskEvent, AgentTaskInput, AgentTaskSnapshot,
                          AgentTaskUsage, AgentInputRequest, AgentResumeRequest, AgentFinishTask,
                          AgentAskUser, AgentCheckpoint, AgentEventData, AgentSupplement)
from ..schemas.pagination import PageResponse
from .ai_chat import ASSET_TOOLS, AgentRunContext, ChatManager, MAX_CHAT_OPERATIONS
from .ai_chat import readonly_summary, undispatched
from .ai_feature_models import load_feature_models
from .ai_command_policy import validate_command
from .ai_investigation import next_plan, command_evidence, requires_approval
from .ai_provider import ProviderError, TokenUsage
from .ai_task_resources import ActiveClock, ResourcePaused, blocking_reasons, known_tokens, merge_usage

logger = logging.getLogger(__name__)
MAX_AGENT_WORKERS = 8


class ScopeChanged(Exception):
    """The next batch must incorporate accepted user input before dispatch."""


def _control_digest(data: AgentSupplement | AgentResumeRequest) -> str:
    return sha256(json.dumps(data.model_dump(mode="json", exclude={"request_id"}),
                             ensure_ascii=False, sort_keys=True,
                              separators=(",", ":")).encode("utf-8")).hexdigest()


def _readonly_identity(arguments: dict) -> dict | None:
    commands = arguments.get("commands")
    if not isinstance(commands, list) or not commands:
        return None
    normalized = []
    for command in commands:
        if not isinstance(command, dict) or not isinstance(command.get("command"), str):
            return None
        kind, literal = validate_command(command["command"])
        if kind != "read":
            return None
        normalized.append({"command": literal, "timeout_seconds": command.get("timeout_seconds", 30)})
    return {"host_ids": arguments.get("host_ids"), "commands": normalized}


def _work_digest(kind: str, action: str, arguments: dict) -> str:
    identity = _readonly_identity(arguments) if kind == "tool" and action in ("execute_readonly", "prepare_operation") else None
    return _input_digest(identity if identity is not None else arguments)


def _input_digest(arguments: dict) -> str:
    return sha256(json.dumps(arguments, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":")).encode("utf-8")).hexdigest()


def can_supplement(record: AIAgentTask) -> bool:
    return (record.status in ("running", "queued") and not record.proposal_id
            and not record.checkpoint.get("finish_only") and bool(record.checkpoint.get("investigation"))
            and all(goal["kind"] not in ("inspection", "operation")
                    for goal in record.checkpoint["investigation"]["goals"]))


def snapshot(session: Session, record: AIAgentTask, *, control_action: str | None = None,
             control_request_id: str | None = None, worker_active: bool = False) -> AgentTaskSnapshot:
    count = repository.in_flight_count(session, record.id)
    control = None
    if control_action is not None:
        work = repository.control_result(session, record.id, control_action, control_request_id)
        if work is not None:
            control = AgentControlResult(request_id=work.request_id, action=work.action,
                                         accepted_version=work.result_refs["accepted_version"])
    actions = [] if record.status in AGENT_TASK_TERMINAL or record.status == "cancelling" else ["stop"]
    if record.status == "waiting_input" and record.input_id is not None and not count:
        actions.append("inputs")
    if (record.status in ("interrupted", "paused") and not count
            and record.owner_generation is None and not worker_active):
        actions.append("resume")
    if record.status in ("waiting_approval", "paused") and record.proposal_id is not None:
        proposal = session.get(AIProposal, record.proposal_id)
        if proposal is not None and proposal.session_id == record.session_id and proposal.status == "pending":
            actions.append("decision")
    if can_supplement(record):
        actions.append("supplement")
    checkpoint = AgentCheckpoint.model_validate(record.checkpoint)
    scope = checkpoint.investigation or {}
    hosts = {h["id"]: h["name"] for h in scope.get("hosts", [])}
    subjects = [goal["subject"] for goal in scope.get("goals", [])]
    checked = {i for item in checkpoint.evidence if set(item["subjects"]).intersection(subjects) for i in item["checked"]}
    plans = [item["id"] for item in checkpoint.plans]
    if record.proposal_id and record.proposal_id not in plans:
        plans.append(record.proposal_id)
    return AgentTaskSnapshot(
        subjects=subjects, targets=list(hosts.values()),
        checked=[name for key, name in hosts.items() if key in checked], proposal_ids=plans,
        mode=record.mode, goal=record.goal, trigger_message_id=record.trigger_message_id,
        supplements=[item for item in record.inputs if "request_id" in item],
        sample_count=len(checkpoint.observations), observation_ms=sum(s["elapsed_ms"] for s in checkpoint.observations),
        agent_task_id=record.id, session_id=record.session_id, request_id=record.request_id,
        status=record.status, outcome=record.outcome, version=record.version,
        last_event_seq=record.last_event_seq, resource_limits=record.resource_limits,
        usage=AgentTaskUsage.model_validate(record.usage), blocking_reasons=record.blocking_reasons,
        in_flight_count=count, allowed_actions=actions, input_id=record.input_id,
        input_question=record.checkpoint.get("waiting_question"),
        proposal_id=record.proposal_id,
        answer_message_id=str(record.answer_message_id) if record.answer_message_id is not None else None,
        control_result=control, created_at=record.created_at.replace(tzinfo=timezone.utc),
        updated_at=record.updated_at.replace(tzinfo=timezone.utc))


class AgentTaskManager:
    def __init__(self, sessions: sessionmaker[Session], chat: ChatManager, inspections, analysis):
        self.sessions, self.chat = sessions, chat
        self.inspections, self.analysis = inspections, analysis
        self.closed = threading.Event()
        self.persistence_failed = threading.Event()
        self.generation = str(uuid4())
        self.guard = threading.RLock()
        self.work_changed = threading.Condition(self.guard)
        self.executor = ThreadPoolExecutor(max_workers=MAX_AGENT_WORKERS, thread_name_prefix="ai-agent")
        self.ready: deque[str] = deque()
        self.queued: set[str] = set()
        self.active: dict[str, tuple[str, str, threading.Event]] = {}
        self.cancellations: dict[str, threading.Event] = {}
        self.contexts: dict[str, AgentRunContext] = {}
        self.subscribers: dict[str, set[queue.Queue]] = {}
        self.clocks: dict[tuple[str, str, str], ActiveClock] = {}
        self.heartbeat_stop = threading.Event()
        self.interrupt_unfinished()
        self.chat.ensure_agent_available = self.ensure_available
        self.heartbeat = threading.Thread(target=self._heartbeat, name="ai-agent-resources", daemon=True)
        self.heartbeat.start()

    def ensure_available(self) -> None:
        if self.persistence_failed.is_set():
            raise HTTPException(503, "当前服务异常，请稍后再试/联系管理员或开发者")

    def _ensure_accepting(self) -> None:
        self.ensure_available()
        if self.closed.is_set():
            raise HTTPException(503, "当前服务异常，请稍后再试/联系管理员或开发者")

    @contextmanager
    def _session(self, *, write: bool = False, public_read: bool = False):
        self.ensure_available()
        started = monotonic_ns()
        phase = "begin"
        try:
            with self.sessions() as session:
                session.execute(text("BEGIN IMMEDIATE" if write else "BEGIN"))
                phase = "write" if write else "read"
                yield session
                self.ensure_available()
                if write:
                    phase = "commit"
                    session.commit()
                    # Samples are proposals until COMMIT succeeds; a failed write cannot advance time.
                    self.clocks.update(session.info.get("agent_clocks", {}))
        except SQLAlchemyError as exc:
            cause = getattr(exc, "orig", None)
            code = getattr(cause, "sqlite_errorcode", 0)
            busy = code & 0xff in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)
            # 仅外部查询没有待提交的派发、资源或唤醒状态。
            if write or not public_read or not busy:
                self.persistence_failed.set()
            logger.error("Agent storage phase=%s public_read=%s elapsed_ms=%d error=%s sqlite=%s",
                         phase, public_read, (monotonic_ns() - started) // 1_000_000,
                         type(exc).__name__, getattr(cause, "sqlite_errorname", None))
            raise

    def interrupt_unfinished(self) -> None:
        with self._session(write=True) as session:
            repository.interrupt_unfinished(session)
            for record in session.scalars(select(AIAgentTask).where(AIAgentTask.status == "interrupted")):
                self._refresh_resources(session, record)

    def _refresh_resources(self, session: Session, record: AIAgentTask, *, changed: bool = False) -> None:
        reasons = blocking_reasons(record.resource_limits, AgentTaskUsage.model_validate(record.usage))
        if reasons == record.blocking_reasons and not changed:
            return
        record.blocking_reasons = reasons
        record.version += 1
        repository.append_event(session, record, "resource_change", AgentEventData(
            status=record.status, outcome=record.outcome, version=record.version, reason="settled"))

    def _sample_resources(self, session: Session, record: AIAgentTask, *,
                          start: str | None = None, end: str | None = None, close: bool = False) -> None:
        key = (record.id, record.run_id, self.generation)
        staged = session.info.setdefault("agent_clocks", {})
        clock = staged.get(key, self.clocks.get(key))
        if clock is not None or start is not None:
            now = monotonic_ns()
            if clock is None:
                clock = ActiveClock(now)
            updated, elapsed = clock.sample(now, start=start, end=end, close=close)
            usage = AgentTaskUsage.model_validate(record.usage)
            usage.known_active_milliseconds += elapsed
            record.usage = usage.model_dump(mode="json")
            record.active_interval_open = bool(updated.work_ids)
            record.last_sample_at = utc_now()
            staged[key] = updated
        self._refresh_resources(session, record)

    def _heartbeat(self) -> None:
        while not self.heartbeat_stop.wait(1):
            if self.persistence_failed.is_set():
                return
            try:
                with self.guard:
                    for (task_id, run_id, generation), clock in tuple(self.clocks.items()):
                        if not clock.work_ids:
                            continue
                        with self._session(write=True) as session:
                            record = session.get(AIAgentTask, task_id)
                            if (record is not None and record.run_id == run_id
                                    and record.owner_generation == generation):
                                self._sample_resources(session, record)
            except SQLAlchemyError:
                # _session records the failure once. Storage failure is not a retry loop.
                return
            except Exception as exc:
                if not self.persistence_failed.is_set():
                    self.persistence_failed.set()
                    logger.error("AI agent resource sampling failed: %s", type(exc).__name__)
                return

    @staticmethod
    def _work_blocked(session: Session, record: AIAgentTask, kind: str, action: str,
                      arguments: dict, finish_from_work_id: str | None) -> bool:
        if not record.blocking_reasons:
            return False
        if (kind == "analysis" and action == "finish_task" and arguments.get("outcome") != "pending"
                and finish_from_work_id is not None and "active_time_unknown" not in record.blocking_reasons):
            source = session.get(AIAgentWork, finish_from_work_id)
            if (source is not None and source.agent_task_id == record.id and source.run_id == record.run_id
                    and source.kind == "model" and source.action == "model_request" and source.status == "completed"):
                return False
        return any(reason != "token_usage_unknown" or kind != "tool" for reason in record.blocking_reasons)

    def _settlement_work(self, session: Session, context: AgentRunContext,
                         work_id: str) -> tuple[AIAgentTask, AIAgentWork]:
        record = repository.task(session, context.task_id)
        work = session.get(AIAgentWork, work_id)
        if (context.generation != self.generation or record.run_id != context.run_id or work is None
                or work.agent_task_id != record.id or work.run_id != context.run_id):
            raise HTTPException(409, "任务执行段或工作项已失效")
        if work.status in AGENT_WORK_IN_FLIGHT:
            return self._owned_work(session, context, work_id, settling=True)
        if work.status == "prepared" or work.finished_at is None:
            raise HTTPException(409, "任务执行段或工作项已失效")
        return record, work

    @staticmethod
    def _settle_usage(record: AIAgentTask, work: AIAgentWork, incoming: TokenUsage | None) -> None:
        previous = work.usage
        settled = merge_usage(previous, incoming)
        before = known_tokens(previous or {})
        after = known_tokens(settled)
        usage = AgentTaskUsage.model_validate(record.usage)
        usage.known_input_tokens += after[0] - before[0]
        usage.known_output_tokens += after[1] - before[1]
        usage.known_total_tokens += after[2] - before[2]
        unknown = set(usage.unknown_usage_work_ids)
        if settled["status"] == "complete":
            unknown.discard(UUID(work.id))
        else:
            unknown.add(UUID(work.id))
        usage.unknown_usage_work_ids = sorted(unknown, key=str)
        usage.token_usage_complete = not unknown
        record.usage = usage.model_dump(mode="json")
        work.usage = settled

    def close(self) -> None:
        with self.chat.guard, self.guard:
            self.closed.set()
            for cancel in self.cancellations.values():
                cancel.set()
        try:
            self.executor.shutdown(wait=True)
        finally:
            self.heartbeat_stop.set()
            self.heartbeat.join()
        try:
            self.interrupt_unfinished()
        finally:
            with self.guard:
                self.ready.clear()
                self.queued.clear()
                self.contexts.clear()
                self.clocks.clear()

    def accept(self, session_id: str, data: AgentTaskInput) -> AgentTaskSnapshot:
        """持久接受并入队；请求去重先于互斥、容量及历史冲突判断。"""
        with self.chat.guard:
            self.ensure_available()
            self.chat._expire_reservations()
            with self._session() as session:
                conversations.require_session(session, session_id, writable=True)
                previous = repository.submitted(session, session_id, str(data.request_id), repository.submission_digest(data))
                if previous is not None:
                    return snapshot(session, previous, worker_active=previous.id in self.active)
                task_ids = conversations.linked_task_ids(session, session_id)
            self._ensure_accepting()
            with self._session() as session:
                repository.ensure_session_idle(session, session_id)
                self._ensure_capacity(session, session_id)
            self.chat.operations.ensure_idle(session_id)
            self.inspections.ensure_available()
            self.analysis.ensure_available()
            if self.inspections.activity(task_ids)[0] or self.analysis.activity(task_ids)[0]:
                raise HTTPException(409, "会话关联的巡检或分析仍在运行")
            max_tokens = load_feature_models(self.chat.data_dir).chat_max_tokens
            with self._session(write=True) as session:
                conversation = conversations.require_session(session, session_id, writable=True)
                repository.ensure_session_idle(session, session_id)
                history_updated_at = conversation.updated_at
                if data.mode == "regenerate":
                    conversation, message, _ = self.chat.regeneration_source(
                        session, session_id, data.message_id, data.expected_updated_at)
                else:
                    connection = conversations.connection(session, conversation.connection_id)
                    if connection is None or connection.config_version != conversation.connection_version:
                        raise HTTPException(409, "模型连接已修改，请新建会话")
                    conversations.ensure_messages_idle(session, session_id)
                    message = conversations.add_user(session, conversation, data.content, commit=False)
                    for attachment in data.attachments:
                        raw = attachment.decode()
                        message.attachments.append(AIMessageAttachment(
                            name=attachment.name, size=len(raw), media_type=attachment.media_type,
                            encrypted=self.chat.cipher.encrypt(raw)))
                    session.flush()
                record = repository.stage_task(session, conversation, data, message, history_updated_at, max_tokens)
                task_id, result = record.id, snapshot(session, record)
            self._enqueue(task_id)
        return result

    def read(self, task_id: str, control_action: str | None = None,
             control_request_id: str | None = None) -> AgentTaskSnapshot:
        if (control_action is None) != (control_request_id is None):
            raise HTTPException(422, "参数格式不正确，请检查该字段")
        with self.guard, self._session(public_read=True) as session:
            return snapshot(session, repository.task(session, task_id),
                            control_action=control_action, control_request_id=control_request_id,
                            worker_active=task_id in self.active)

    def list_tasks(self, session_id: str, page: int, page_size: int,
              request_id: str | None = None) -> PageResponse[AgentTaskSnapshot]:
        with self.guard, self._session(public_read=True) as session:
            conversations.require_session(session, session_id)
            records, total = repository.session_tasks(session, session_id, page, page_size, request_id)
            return PageResponse[AgentTaskSnapshot](items=[snapshot(
                session, item, worker_active=item.id in self.active) for item in records], total=total)

    def cancel_session(self, session_id: str) -> None:
        with self.chat.guard, self.guard:
            with self._session(write=True) as session:
                conversations.require_session(session, session_id, writable=True)
                record = session.scalar(select(AIAgentTask).where(
                    AIAgentTask.session_id == session_id, AIAgentTask.status.not_in(AGENT_TASK_TERMINAL)))
                if record is None:
                    return
                task_id = record.id
                if record.status != "cancelling":
                    self._settle_work(session, record, in_flight=False)
                    # 工作项之间也可能仍持有执行线程，须等该批次 finally 后才释放会话。
                    status = "cancelling" if task_id in self.active or repository.in_flight_count(session, task_id) else "cancelled"
                    repository.change_state(session, record, status, reason="stop_requested")
                    if status == "cancelled":
                        record.owner_generation = None
                        repository.finish_pending_message(session, record)
            cancel = self.cancellations.get(task_id)
            if cancel is not None:
                cancel.set()
            if task_id not in self.active:
                self.contexts.pop(task_id, None)
                self.queued.discard(task_id)
                self.ready = deque(item for item in self.ready if item != task_id)

    @contextmanager
    def subscribe(self, task_id: str):
        channel = queue.Queue(maxsize=256)
        with self.guard:
            self.subscribers.setdefault(task_id, set()).add(channel)
        try:
            yield channel
        finally:
            with self.guard:
                listeners = self.subscribers[task_id]
                listeners.remove(channel)
                if not listeners:
                    del self.subscribers[task_id]

    def publish(self, task_id: str, kind: str, fragment: str) -> None:
        with self.guard:
            for channel in self.subscribers.get(task_id, ()):
                if channel.full():
                    continue
                if channel.qsize() == channel.maxsize - 1:
                    channel.put_nowait(None)
                else:
                    channel.put_nowait((kind, fragment))

    def event_batch(self, task_id: str, after_seq: int) -> tuple[list[AgentTaskEvent], bool]:
        with self._session(public_read=True) as session:
            record = repository.task(session, task_id)
            if after_seq > record.last_event_seq:
                raise HTTPException(409, "事件位置已超出当前任务范围")
            rows = repository.events(session, task_id, after_seq)
            expected_seq = after_seq + 1
            result = []
            for row in rows:
                if row.seq != expected_seq:
                    raise HTTPException(409, "事件记录无法继续读取")
                result.append(AgentTaskEvent(
                    agent_task_id=row.agent_task_id, seq=row.seq, kind=row.kind,
                    work_id=row.work_id, data=row.data, occurred_at=row.occurred_at.replace(tzinfo=timezone.utc)))
                expected_seq += 1
            if not rows and after_seq < record.last_event_seq:
                raise HTTPException(409, "事件记录无法继续读取")
            ended = record.status in (*AGENT_TASK_TERMINAL, "interrupted")
            return result, ended and expected_seq - 1 == record.last_event_seq

    def _enqueue(self, task_id: str) -> None:
        with self.guard:
            self.ensure_available()
            if self.closed.is_set() or task_id in self.queued:
                return
            # 提问/批准可能在旧批次 finally 前完成，保留这次唤醒直到旧 owner 退出。
            self.ready.append(task_id)
            self.queued.add(task_id)
            self._schedule_locked()

    def _schedule_locked(self) -> None:
        remaining = len(self.ready)
        while (remaining and self.ready and len(self.active) < MAX_AGENT_WORKERS
               and not self.closed.is_set() and not self.persistence_failed.is_set()):
            remaining -= 1
            task_id = self.ready.popleft()
            if task_id in self.active:
                self.ready.append(task_id)
                continue
            self.queued.discard(task_id)
            with self._session(write=True) as session:
                record = session.get(AIAgentTask, task_id)
                if record is None or record.status != "queued":
                    continue
                run_id, generation = record.run_id, self.generation
                repository.claim(session, record, generation, record.version)
            cancel = threading.Event()
            self.active[task_id] = (run_id, generation, cancel)
            self.cancellations[task_id] = cancel
            try:
                self.executor.submit(self._run_batch, task_id, run_id, generation, cancel)
            except Exception as exc:
                self._batch_finished(task_id, run_id, generation, cancel, "failed")
                logger.error("AI agent task %s could not be scheduled: %s", task_id, type(exc).__name__)

    def _run_batch(self, task_id: str, run_id: str, generation: str, cancel: threading.Event) -> None:
        action = "failed"
        try:
            self.ensure_available()
            if self.closed.is_set():
                return
            with self.guard:
                context = self.contexts.get(task_id)
                if context is not None and (context.run_id != run_id or context.generation != generation):
                    self.contexts.pop(task_id)
                    context = None
            if context is None:
                context = self.chat.prepare_agent_context(task_id, generation)
                if context.run_id != run_id or context.generation != generation:
                    raise HTTPException(409, "任务执行段已失效")
                with self.guard:
                    self.contexts[task_id] = context
            action = self.chat.run_agent_batch(context, cancel, self)
        except ScopeChanged:
            action = "continue"
        except ResourcePaused:
            action = "paused"
        except SQLAlchemyError as exc:
            if not self.persistence_failed.is_set():
                self.persistence_failed.set()
                logger.error("AI agent task %s persistence failed: %s", task_id, type(exc).__name__)
        except ProviderError as exc:
            # ProviderError 仅携带本地定义的错误描述，不记录底层异常或请求内容。
            logger.error("Agent task=%s run=%s provider failure=%s", task_id, run_id, exc)
        except Exception as exc:
            logger.error("AI agent task %s failed: %s", task_id, type(exc).__name__)
        finally:
            self._batch_finished(task_id, run_id, generation, cancel, action)

    def _batch_finished(self, task_id: str, run_id: str, generation: str,
                        cancel: threading.Event, action: str) -> None:
        with self.guard:
            if self.active.get(task_id) != (run_id, generation, cancel):
                return
            keep_context = False
            try:
                if not self.persistence_failed.is_set():
                    with self._session(write=True) as session:
                        record = session.get(AIAgentTask, task_id)
                        if record is not None and record.run_id == run_id:
                            self._sample_resources(session, record, close=True)
                        # 控制请求可能已换 run_id，但该根任务仍只有眼前这个旧 worker。
                        if record is not None and record.status == "cancelling":
                            self._settle_work(session, record)
                            self._refresh_resources(session, record)
                            record.owner_generation = None
                            repository.change_state(session, record, "cancelled", reason="stop_requested")
                            repository.finish_pending_message(session, record)
                        elif (record is not None and record.run_id == run_id
                               and record.owner_generation == generation):
                            if self.closed.is_set():
                                self._settle_work(session, record)
                                self._refresh_resources(session, record)
                                record.owner_generation = None
                            elif record.status == "running":
                                unsettled = session.scalar(select(AIAgentWork.id).where(
                                    AIAgentWork.agent_task_id == task_id,
                                    AIAgentWork.status.in_(("prepared", *AGENT_WORK_IN_FLIGHT))).limit(1))
                                if (action in ("completed", "waiting_input", "waiting_approval")
                                        and len(record.inputs) != self.contexts[task_id].input_count):
                                    action = "continue"
                                if action == "paused" or (action == "continue" and record.blocking_reasons
                                                          and unsettled is None):
                                    self._settle_work(session, record)
                                    self._refresh_resources(session, record)
                                    record.owner_generation = None
                                    repository.change_state(session, record, "paused", reason="settled")
                                elif action == "continue" and unsettled is None:
                                    record.owner_generation = None
                                    repository.change_state(session, record, "queued", reason="settled")
                                    keep_context = len(record.inputs) == self.contexts[task_id].input_count
                                else:
                                    self._fail_record(session, record)
                            elif record.status in ("waiting_input", "waiting_approval", "waiting_tasks", "paused"):
                                if action == "failed":
                                    self._fail_record(session, record)
                                else:
                                    record.owner_generation = None
                                    if record.blocking_reasons and record.status != "paused":
                                        repository.change_state(session, record, "paused", reason="settled")
                        if record is not None and record.status == "queued" and task_id not in self.queued:
                            self.ready.append(task_id)
                            self.queued.add(task_id)
            finally:
                self.active.pop(task_id)
                if self.cancellations.get(task_id) is cancel:
                    self.cancellations.pop(task_id)
                context = self.contexts.get(task_id)
                if (not keep_context and context is not None
                        and context.run_id == run_id and context.generation == generation):
                    self.contexts.pop(task_id)
                key = (task_id, run_id, generation)
                clock = self.clocks.get(key)
                if clock is not None and not clock.work_ids and not keep_context:
                    self.clocks.pop(key)
            self._schedule_locked()

    @staticmethod
    def _owned_work(session: Session, context: AgentRunContext, work_id: str,
                    *, settling: bool = False) -> tuple[AIAgentTask, AIAgentWork]:
        record = repository.task(session, context.task_id)
        work = session.get(AIAgentWork, work_id)
        states = ("running", "cancelling", "paused") if settling else ("running",)
        if (record.status not in states or record.run_id != context.run_id
                or record.owner_generation != context.generation or work is None
                or work.agent_task_id != record.id or work.run_id != context.run_id
                or work.status not in AGENT_WORK_IN_FLIGHT):
            raise HTTPException(409, "任务执行段或工作项已失效")
        return record, work

    def begin_work(self, context, kind: str, action: str, arguments: dict, *,
                   finish_from_work_id: str | None = None) -> str:
        digest = _work_digest(kind, action, arguments)
        work_id = str(uuid4())
        with self.guard:
            while True:
                with self._session(write=True) as session:
                    self._ensure_accepting()
                    record = repository.task(session, context.task_id)
                    if len(record.inputs) != context.input_count:
                        raise ScopeChanged()
                    if (record.status != "running" or record.run_id != context.run_id
                            or record.owner_generation != context.generation):
                        raise HTTPException(409, "任务执行段已失效")
                    self._sample_resources(session, record)
                    blocked = self._work_blocked(session, record, kind, action, arguments, finish_from_work_id)
                    waiting = False
                    if kind == "model" and not blocked:
                        model_count = len(list(session.scalars(select(AIAgentWork.id).where(
                            AIAgentWork.agent_task_id == record.id, AIAgentWork.kind == "model",
                            AIAgentWork.status.in_(("prepared", *AGENT_WORK_IN_FLIGHT))))))
                        capacity = 1 if record.resource_limits["max_total_tokens"] is not None else 2
                        waiting = model_count >= capacity
                    if not blocked and not waiting:
                        work = AIAgentWork(id=work_id, agent_task_id=record.id, run_id=context.run_id,
                                          kind=kind, action=action, input_digest=digest, status="prepared")
                        repository.prepare_work(session, record, work, context.generation, context.run_id, record.version)
                if blocked:
                    raise ResourcePaused()
                if not waiting:
                    break
                # Slot waiting releases the manager lock and never opens an active interval.
                self.work_changed.wait(timeout=1)
            with self._session(write=True) as session:
                self._ensure_accepting()
                record = repository.task(session, context.task_id)
                work = session.get(AIAgentWork, work_id)
                if work is None:
                    raise HTTPException(404, "任务工作项不存在")
                if (record.status != "running" or record.run_id != context.run_id
                        or record.owner_generation != context.generation):
                    raise HTTPException(409, "任务执行段已失效")
                self._sample_resources(session, record)
                blocked = self._work_blocked(session, record, kind, action, arguments, finish_from_work_id)
                if blocked:
                    work.status, work.finished_at = "not_executed", utc_now()
                    work.result_refs = {"resource_blocked": True}
                    repository.append_event(session, record, "work_state", AgentEventData(
                        work_status="not_executed", reason="settled"), work.id)
                else:
                    repository.dispatch(session, record, work, context.generation, context.run_id, record.version)
                    if kind in ("model", "tool"):
                        self._sample_resources(session, record, start=work_id)
                    if kind == "model":
                        usage = AgentTaskUsage.model_validate(record.usage)
                        usage.model_requests += 1
                        record.usage = usage.model_dump(mode="json")
                    if finish_from_work_id is not None and kind == "analysis" and action == "finish_task":
                        source = session.get(AIAgentWork, finish_from_work_id)
                        if (source is None or source.agent_task_id != record.id or source.run_id != record.run_id
                                or source.kind != "model" or source.action != "model_request" or source.status != "completed"):
                            raise HTTPException(409, "结束工作项来源已失效")
                        work.parent_work_id = finish_from_work_id
            if blocked:
                raise ResourcePaused()
        return work_id

    def finish_model_work(self, context, work_id: str, reply) -> None:
        with self.guard, self._session(write=True) as session:
            record, work = self._settlement_work(session, context, work_id)
            if work.kind != "model":
                raise HTTPException(409, "模型工作项状态已变更")
            if work.status == "not_executed":
                raise HTTPException(409, "模型工作项尚未执行")
            if work.status in AGENT_WORK_IN_FLIGHT:
                work.status, work.finished_at = "completed", utc_now()
                work.result_refs = {"tool_names": [call["name"] for call in reply.calls]}
                repository.append_event(session, record, "work_state", AgentEventData(work_status="completed"), work.id)
            self._settle_usage(record, work, reply.usage)
            self._sample_resources(session, record, end=work_id)
        with self.work_changed:
            self.work_changed.notify_all()

    def finish_tool_work(self, context, work_id: str | None, call: dict, result: dict,
                         proposal: dict | None, call_index: int) -> None:
        with self.guard, self._session(write=True) as session:
            if work_id is None:
                # 校验拒绝和同批跳过只登记原始输入，不解析命令、派发或开启计时区间。
                if proposal is not None or not undispatched(call["name"], result):
                    raise HTTPException(409, "工具工作项状态已变更")
                record = repository.task(session, context.task_id)
                work = AIAgentWork(id=str(uuid4()), agent_task_id=record.id, run_id=context.run_id,
                                   kind="tool", action=call["name"], input_digest=_input_digest(call["arguments"]),
                                   status="prepared")
                repository.prepare_work(session, record, work, context.generation, context.run_id, record.version)
            else:
                record, work = self._owned_work(session, context, work_id, settling=True)
            if work.kind != "tool" or work.action != call["name"]:
                raise HTTPException(409, "工具工作项状态已变更")
            if (call["name"] in ASSET_TOOLS and len(record.inputs) != context.input_count
                    and result.get("status") == "interrupted"):
                result["superseded"] = True
            repository.stage_tool_result(
                session, record, work, context.generation,
                {"id": call["id"], "name": call["name"], "arguments": call["arguments"],
                 "round_index": context.round_index, "call_index": call_index},
                result, proposal=proposal)
            work.result_refs = {**work.result_refs, "call_id": call["id"]}
            if "sample" in result and "record_id" in result:
                context.observations = [*context.observations, {**result["sample"], "record_id": result.get("record_id")}]
                record.checkpoint = {**record.checkpoint, "observations": context.observations}
            if call["name"] == "set_investigation" and len(record.inputs) == context.input_count:
                if "scope" in result:
                    context.scope = result["scope"]
                    record.version += 1
                    repository.append_event(session, record, "coverage", AgentEventData(version=record.version), work.id)
                    record.checkpoint = {**record.checkpoint, "investigation": context.scope,
                                         "constraints": context.scope["constraints"]}
                if "scope" in result or result.get("unrelated"):
                    status = "unrelated" if result.get("unrelated") else "applied"
                    record.inputs = [{**item, "status": status} if item.get("status") == "accepted" else item
                                     for item in record.inputs]
                    context.pending_input = False
            if proposal:
                index = next_plan(context)
                goals = context.scope["goals"]
                context.plans = [*context.plans, {"goal": index, "id": proposal["id"]}]
                record.checkpoint = {**record.checkpoint, "plans": context.plans}
                if record.status == "running" and requires_approval(goals, index):
                    record.checkpoint = {**record.checkpoint, "waiting_kind": "approval", "post_proposal": None}
                    repository.change_state(session, record, "waiting_approval", reason="settled")
            if call["name"] in ASSET_TOOLS and "record_id" in result:
                original = next((f for f in context.evidence if f["record_id"] == result["record_id"]), None)
                execution = session.get(AIToolHistory, result["record_id"])
                hosts = execution.result.get("execution", {}).get("hosts", [])
                checked = [host["id"] for host in hosts if host["status"] not in ("queued", "skipped")]
                results = {str(h["id"]): command_evidence(call["arguments"]["commands"], h["steps"])
                           for h in hosts if h["status"] == "succeeded"}
                fact = {"call_id": call["id"], "host_ids": call["arguments"]["host_ids"], "checked": checked,
                        "subjects": [g["subject"] for g in context.scope["goals"]],
                        "after_plan": record.proposal_id if context.post_proposal else None,
                        "results": results, "status": result["status"],
                        "time": work.started_at.isoformat(), "version": result["version"], "record_id": result["record_id"]}
                if original:
                    fact = {**original, "call_id": call["id"]}
                context.evidence = [*context.evidence, fact]
                record.checkpoint = {**record.checkpoint, "evidence": context.evidence}
            if all(type(result.get(key)) is int for key in ("offset", "end_offset", "remaining")):
                source = result.get("scope")
                status = result.get("status")
                if call["name"] == "read_inspection":
                    source = {"task_id": call["arguments"]["task_id"], "scope": result["scope"]}
                    state_key = "analysis" if call["arguments"].get("source", "raw") == "ai" else "task"
                    status = result[state_key]["status"]
                elif source is None:
                    source = {key: value for key, value in call["arguments"].items()
                              if key not in ("offset", "limit", "version")}
                    if "record_id" in result:
                        source = {"record_id": result["record_id"]}
                coverage = list(record.checkpoint["coverage"])
                entry = next((item for item in coverage if item["source"] == source), None)
                version = result.get("version")
                if entry is None:
                    entry = {"source": source, "version": version, "intervals": []}
                    coverage.append(entry)
                else:
                    entry = dict(entry)
                    coverage = [entry if item["source"] == source else item for item in coverage]
                    if entry["version"] != version:
                        if result["offset"] != 0:
                            raise HTTPException(409, "读取版本已变更")
                        entry.update(version=version, intervals=[])
                intervals = []
                for start, stop in sorted([*entry["intervals"], [result["offset"], result["end_offset"]]]):
                    if intervals and start <= intervals[-1][1]:
                        intervals[-1][1] = max(intervals[-1][1], stop)
                    else:
                        intervals.append([start, stop])
                complete = intervals[0][0] == 0 and intervals[0][1] >= result["end_offset"] + result["remaining"]
                entry.update(intervals=intervals, complete=complete, status=status)
                if result.get("superseded"):
                    entry["superseded"] = True
                record.checkpoint = {**record.checkpoint, "coverage": coverage}
                context.coverage = coverage
                repository.append_event(session, record, "coverage", AgentEventData(), work.id)
            self._sample_resources(session, record, end=work_id)

    def can_dispatch(self, context: AgentRunContext) -> bool:
        with self.guard, self._session() as session:
            record = repository.task(session, context.task_id)
            return (record.status == "running" and record.run_id == context.run_id
                    and record.owner_generation == context.generation and len(record.inputs) == context.input_count)

    def link_readonly(self, session: Session, context: AgentRunContext, work_id: str, record_id: int) -> None:
        record, work = self._owned_work(session, context, work_id)
        work.result_refs = {"record_id": record_id}

    def previous_tool_result(self, context: AgentRunContext, work_id: str, name: str, args: dict) -> dict | None:
        if name not in ASSET_TOOLS:
            return None
        digest = _work_digest("tool", name, args)
        with self._session() as session:
            history = conversations.history(session, context.session_id, agent_task_id=context.task_id)
            if name in ("execute_readonly", "prepare_operation"):
                # 两个入口都会按命令性质进入同一查看执行链，模型工具名和显示名称不是执行身份。
                identity = _readonly_identity(args)
                if identity is not None:
                    # 核实阶段只复用本次批准后的观察。前序同命令仍保留为对照依据。
                    before_plan = set()
                    if context.plans and context.post_proposal:
                        before_plan = {fact["record_id"] for fact in context.evidence
                                       if fact["after_plan"] != context.plans[-1]["id"]}
                    original = next((entry for entry in history if entry.name == "readonly_execution" and entry.id not in before_plan
                                     and _readonly_identity(entry.arguments) == identity), None)
                    if original is not None:
                        return readonly_summary(original.result, original.id, session_id=context.session_id)
            previous = next((entry.result for entry in history if entry.name == name and entry.arguments == args
                             and "record_id" not in entry.result
                             and not undispatched(entry.name, entry.result)), None)
            if previous is not None:
                return previous
            previous_work = session.scalar(select(AIAgentWork).where(
                AIAgentWork.agent_task_id == context.task_id, AIAgentWork.id != work_id,
                AIAgentWork.kind == "tool",
                AIAgentWork.action.in_(("execute_readonly", "prepare_operation")
                                       if name in ("execute_readonly", "prepare_operation") else (name,)),
                AIAgentWork.input_digest == digest,
                AIAgentWork.status.in_(("dispatched", "running", "unknown"))).order_by(AIAgentWork.created_at.desc()))
            if previous_work is None:
                return None
            record_id = previous_work.result_refs.get("record_id")
            entry = next((item for item in history if item.id == record_id and item.name == "readonly_execution"), None)
            if entry is None:
                raise HTTPException(409, "原工作结果尚未核实，不能重复派发")
            return readonly_summary(entry.result, entry.id, session_id=context.session_id)

    def fail_work(self, context, work_id: str, status: str, usage: TokenUsage | None = None) -> None:
        if status not in ("failed", "cancelled", "unknown", "not_executed"):
            raise ValueError("Invalid failed work status")
        with self.guard, self._session(write=True) as session:
            record, work = self._settlement_work(session, context, work_id)
            if work.status in AGENT_WORK_IN_FLIGHT:
                work.status, work.finished_at = status, utc_now()
                repository.append_event(session, record, "work_state", AgentEventData(work_status=status), work.id)
            if work.kind == "model" and work.status != "not_executed":
                self._settle_usage(record, work, usage)
            self._sample_resources(session, record, end=work_id)
        with self.work_changed:
            self.work_changed.notify_all()

    def save_checkpoint(self, context) -> None:
        with self._session(write=True) as session:
            record = session.get(AIAgentTask, context.task_id)
            if (record is None or record.status != "running" or record.run_id != context.run_id
                    or record.owner_generation != context.generation):
                raise HTTPException(409, "任务执行段已失效")
            AgentCheckpoint.model_validate(record.checkpoint)
            if context.finish_only and len(record.inputs) == context.input_count:
                record.checkpoint = {**record.checkpoint, "finish_only": True}

    def save_summary(self, context: AgentRunContext, summary: str) -> None:
        with self._session(write=True) as session:
            record = repository.task(session, context.task_id)
            if (record.status != "running" or record.run_id != context.run_id
                    or record.owner_generation != context.generation):
                raise HTTPException(409, "任务执行段已失效")
            if len(record.inputs) == context.input_count:
                record.checkpoint = {**record.checkpoint, "work_summary": summary}

    @staticmethod
    def _superseded(session, record, work, context) -> bool:
        if len(record.inputs) == context.input_count:
            return False
        work.status, work.finished_at = "not_executed", utc_now()
        repository.append_event(session, record, "work_state", AgentEventData(work_status=work.status), work.id)
        return True

    def finish_agent_task(self, context, work_id: str, data: AgentFinishTask, answer: str) -> None:
        if data.outcome in ("partial", "undetermined", "not_achieved") and not data.unresolved:
            raise HTTPException(422, "未完成目标必须说明缺口")
        if data.outcome == "achieved" and data.unresolved:
            raise HTTPException(422, "目标仍有未完成范围，不能标记为已达成")
        if not answer.strip():
            raise HTTPException(422, "最终答复不能为空")
        with self.guard, self._session(write=True) as session:
            self._ensure_accepting()
            record, work = self._owned_work(session, context, work_id)
            if self._superseded(session, record, work, context):
                return
            if work.kind != "analysis" or work.action != "finish_task":
                raise HTTPException(409, "结束工作项状态已变更")
            self._sample_resources(session, record)
            if self._work_blocked(session, record, "analysis", "finish_task", data.model_dump(), work.parent_work_id):
                work.status, work.finished_at = "not_executed", utc_now()
                work.result_refs = {"resource_blocked": True}
                repository.append_event(session, record, "work_state", AgentEventData(
                    work_status="not_executed", reason="settled"), work.id)
                # The block must commit before ResourcePaused leaves this method.
                paused = True
            else:
                paused = False
        if paused:
            raise ResourcePaused()
        with self.guard, self._session(write=True) as session:
            self._ensure_accepting()
            record, work = self._owned_work(session, context, work_id)
            if self._superseded(session, record, work, context):
                return
            history = self._answer_history(session, record)
            evidence = [entry for entry in history if not undispatched(entry.name, entry.result)
                        and entry.name != "set_investigation" and not (entry.result.get("error")
                        and (entry.name == "query_assets" or "version" in entry.result))]
            if data.evidence_refs:
                known_refs = {entry.call_id for entry in evidence}
                if not set(data.evidence_refs) <= known_refs:
                    raise HTTPException(422, "结束结果引用了未登记的证据")
            other_work = list(session.scalars(select(AIAgentWork).where(
                AIAgentWork.agent_task_id == record.id, AIAgentWork.id != work.id,
                AIAgentWork.status.in_(("prepared", *AGENT_WORK_IN_FLIGHT)))))
            if other_work:
                raise HTTPException(409, "任务仍有未收束工作")
            proposal = session.get(AIProposal, record.proposal_id) if record.proposal_id else None
            if proposal is not None and proposal.session_id != record.session_id:
                raise HTTPException(409, "计划不属于当前任务会话")
            if data.outcome == "pending":
                if proposal is None or proposal.status != "pending":
                    raise HTTPException(409, "等待批准需要本任务当前待确认计划")
                work.status, work.finished_at = "completed", utc_now()
                work.result_refs = {"proposal_id": proposal.id}
                repository.append_event(session, record, "work_state", AgentEventData(work_status="completed"), work.id)
                record.checkpoint = {**record.checkpoint, "waiting_kind": "approval", "finish_only": False}
                repository.change_state(session, record, "waiting_approval", reason="settled")
                return
            if proposal is not None and self._proposal_running(session, proposal):
                raise HTTPException(409, "计划执行尚未收束")
            if data.outcome == "achieved":
                if context.finish_only:
                    raise HTTPException(422, "存在失败或被拒绝的范围")
                # 历史按写入顺序返回。只有拒绝之后的查看成功或计划才能逐台消除缺口。
                rejected: dict[str, set[int]] = {}
                for entry in history:
                    if entry.name not in ASSET_TOOLS:
                        continue
                    if undispatched(entry.name, entry.result):
                        if entry.result["error_code"] != "batch_stopped":
                            targets = rejected.setdefault(entry.name, set())
                            ids = entry.arguments.get("host_ids")
                            if isinstance(ids, list):
                                targets.update(item for item in ids if type(item) is int and item > 0)
                        continue
                    if "record_id" in entry.result and entry.result.get("status") == "succeeded":
                        actions = ("execute_readonly", "prepare_operation")
                    elif "proposal" in entry.result:
                        actions = (entry.name,)
                    else:
                        continue
                    for action in actions:
                        if action in rejected:
                            rejected[action].difference_update(entry.arguments["host_ids"])
                            if not rejected[action]:
                                del rejected[action]
                failed_work = session.scalar(select(AIAgentWork.id).where(
                    AIAgentWork.agent_task_id == record.id,
                    AIAgentWork.kind != "model",
                    (AIAgentWork.status.in_(("failed", "unknown", "cancelled"))
                     | ((AIAgentWork.status == "not_executed") & AIAgentWork.started_at.is_not(None)
                        & (AIAgentWork.kind != "analysis")))).limit(1))
                incomplete = any(not item.get("complete", False)
                                 or item.get("status") in ("queued", "running", "failed", "unknown", "interrupted",
                                                           "partial", "cancelled", "skipped", "not_generated", "unavailable")
                                 for item in record.checkpoint["coverage"] if not item.get("superseded"))
                failed_result = any(entry.result.get("error") or any(
                    state.get("status") in ("failed", "unknown", "interrupted", "partial", "cancelled", "skipped")
                    or state.get("failed_hosts", 0) > 0
                    for state in (entry.result, entry.result.get("task"), entry.result.get("execution"),
                                  entry.result.get("analysis") if entry.arguments.get("source") == "ai" else None)
                    if isinstance(state, dict)) for entry in evidence if not entry.result.get("superseded"))
                proposal_failed = proposal is not None and (proposal.status == "cancelled" or (
                    proposal.execution is not None and proposal.execution["status"] != "succeeded"))
                inspection = session.get(InspectionTask, proposal.task_id) if proposal is not None and proposal.task_id else None
                if (rejected or failed_work is not None or incomplete or failed_result or proposal_failed
                        or record.checkpoint["unresolved_work_ids"]
                        or (inspection is not None and (inspection.status != "completed" or inspection.failed_hosts))):
                    raise HTTPException(422, "仍有失败、未知或未完成范围，不能标记为已达成")
            self._save_answer(session, record, history, answer)
            work.status, work.finished_at = "completed", utc_now()
            record.outcome = data.outcome
            record.checkpoint = {**record.checkpoint, "gaps": data.unresolved}
            work.result_refs = {"outcome": data.outcome, "evidence_refs": data.evidence_refs,
                                "unresolved": data.unresolved}
            repository.append_event(session, record, "work_state", AgentEventData(work_status="completed"), work.id)
            self._complete_answer(session, record)

    @staticmethod
    def _answer_history(session: Session, record: AIAgentTask) -> list[AIToolHistory]:
        return [entry for entry in conversations.history(session, record.session_id, agent_task_id=record.id)
                if entry.name != "readonly_execution"]

    def _save_answer(self, session: Session, record: AIAgentTask, history: list[AIToolHistory], answer: str) -> None:
        conversation = conversations.require_session(session, record.session_id, writable=True)
        connection = conversations.connection(session, record.connection_id)
        if (connection is None or connection.config_version != record.connection_version
                or conversation.connection_id != record.connection_id
                or conversation.connection_version != record.connection_version):
            raise HTTPException(409, "会话模型配置已变更")
        calls = [{"call_id": entry.call_id, "round_index": entry.round_index,
                  "call_index": entry.call_index, "assistant_text": "", "name": entry.name,
                  "arguments": entry.arguments, "result": entry.result} for entry in history]
        if record.mode == "regenerate":
            conversation, user, current = self.chat.regeneration_source(
                session, record.session_id, record.trigger_message_id, record.history_updated_at)
            if current.config_version != record.connection_version:
                raise HTTPException(409, "会话模型配置已变更")
            conversations.replace_turn(session, conversation, user, record.goal, answer, calls, [])
            assistant = session.scalar(select(AIMessage).where(
                AIMessage.session_id == record.session_id, AIMessage.role == "assistant"
            ).order_by(AIMessage.id.desc()).limit(1))
        else:
            trigger = session.get(AIMessage, record.trigger_message_id) if record.trigger_message_id is not None else None
            if trigger is None or trigger.session_id != record.session_id or trigger.role != "user":
                raise HTTPException(409, "任务起点消息不存在")
            assistant = conversations.complete(session, record.trigger_message_id, conversation,
                                               answer, calls, [], commit=False)
        session.flush()
        record.answer_message_id = assistant.id

    @staticmethod
    def _complete_answer(session: Session, record: AIAgentTask) -> None:
        record.owner_generation = None
        record.active_interval_open = False
        repository.append_event(session, record, "answer_committed", AgentEventData(outcome=record.outcome))
        repository.change_state(session, record, "completed", reason="settled")

    def wait_for_input(self, context, work_id: str, data: AgentAskUser) -> None:
        input_id = str(uuid4())
        with self.guard, self._session(write=True) as session:
            self._ensure_accepting()
            record, work = self._owned_work(session, context, work_id)
            if self._superseded(session, record, work, context):
                return
            if work.kind != "analysis" or work.action != "ask_user":
                raise HTTPException(409, "澄清工作项状态已变更")
            work.status, work.finished_at = "completed", utc_now()
            work.result_refs = {"input_id": input_id}
            record.input_id = input_id
            record.checkpoint = {**record.checkpoint, "waiting_kind": "input",
                                 "waiting_question": data.question, "waiting_missing": data.missing}
            repository.append_event(session, record, "work_state", AgentEventData(work_status="completed"), work.id)
            repository.append_event(session, record, "input_required", AgentEventData(
                question=data.question, missing=data.missing))
            repository.change_state(session, record, "waiting_input", reason="settled")

    @staticmethod
    def _settle_work(session: Session, record: AIAgentTask, *, in_flight: bool = True) -> None:
        for work in session.scalars(select(AIAgentWork).where(
                AIAgentWork.agent_task_id == record.id, AIAgentWork.status == "prepared")):
            work.status, work.finished_at = "not_executed", utc_now()
            repository.append_event(session, record, "work_state", AgentEventData(work_status="not_executed"), work.id)
        if not in_flight:
            return
        for work in session.scalars(select(AIAgentWork).where(
                AIAgentWork.agent_task_id == record.id, AIAgentWork.status.in_(AGENT_WORK_IN_FLIGHT))):
            work.status, work.finished_at = "unknown", utc_now()
            if work.kind == "model":
                AgentTaskManager._settle_usage(record, work, None)
            repository.append_event(session, record, "work_state", AgentEventData(work_status="unknown"), work.id)
        record.active_interval_open = False

    def _fail_record(self, session: Session, record: AIAgentTask) -> None:
        self._settle_work(session, record)
        self._refresh_resources(session, record)
        record.outcome, record.owner_generation = "undetermined", None
        repository.finish_pending_message(session, record)
        if record.mode == "send" and record.trigger_message_id is not None:
            message = session.get(AIMessage, record.trigger_message_id)
            if message is not None:
                message.status = "failed"
        repository.change_state(session, record, "failed", reason="settled")

    def submit_input(self, task_id: str, data: AgentSupplement) -> AgentTaskSnapshot:
        digest = _control_digest(data)
        with self.chat.guard, self.guard, self._session(write=True) as session:
            record = repository.task(session, task_id)
            conversations.require_session(session, record.session_id, writable=True)
            previous = repository.control_submitted(session, task_id, "inputs", str(data.request_id), digest)
            if previous is not None:
                return snapshot(session, record, control_action="inputs", control_request_id=str(data.request_id),
                                worker_active=task_id in self.active)
            self._ensure_accepting()
            if record.version != data.expected_version:
                raise HTTPException(409, "任务版本已变更")
            if not isinstance(data, AgentInputRequest):
                if not can_supplement(record):
                    raise HTTPException(409, "当前阶段无法补充")
                work = repository.append_control(session, record, "inputs", str(data.request_id), digest, record.run_id)
                record.inputs = [*record.inputs, {"request_id": str(data.request_id), "content": data.content,
                                                  "status": "accepted", "order": len(record.inputs) + 1}]
                repository.change_state(session, record, record.status, reason="accepted")
                repository.persist_control_result(session, record, work, record.status)
                return snapshot(session, record, control_action="inputs", control_request_id=str(data.request_id))
            if record.status != "waiting_input" or record.input_id != str(data.input_id):
                raise HTTPException(409, "任务澄清状态已变更")
            self._ensure_capacity(session, record.session_id)
            if repository.in_flight_count(session, record.id):
                raise HTTPException(409, "任务仍有未收束工作")
            work = repository.append_control(session, record, "inputs", str(data.request_id), digest, record.run_id)
            record.inputs = [*record.inputs, {"input_id": record.input_id,
                                             "question": record.checkpoint["waiting_question"],
                                             "missing": record.checkpoint["waiting_missing"],
                                             "content": data.content}]
            record.input_id = None
            record.checkpoint = {**record.checkpoint, "waiting_kind": None,
                                 "waiting_question": None, "waiting_missing": []}
            record.run_id = str(uuid4())
            record.owner_generation = None
            repository.change_state(session, record, "queued", reason="settled")
            repository.persist_control_result(session, record, work, "queued")
            result = snapshot(session, record, control_action="inputs", control_request_id=str(data.request_id),
                              worker_active=task_id in self.active)
        self._enqueue(task_id)
        return result

    def resume(self, task_id: str, data: AgentResumeRequest) -> AgentTaskSnapshot:
        digest = _control_digest(data)
        with self.chat.guard, self.guard, self._session(write=True) as session:
            record = repository.task(session, task_id)
            conversation = conversations.require_session(session, record.session_id, writable=True)
            previous = repository.control_submitted(session, task_id, "resume", str(data.request_id), digest)
            if previous is not None:
                return snapshot(session, record, control_action="resume", control_request_id=str(data.request_id),
                                worker_active=task_id in self.active)
            self._ensure_accepting()
            if record.version != data.expected_version or record.status not in ("interrupted", "paused"):
                raise HTTPException(409, "任务不能从当前状态继续")
            if (task_id in self.active or record.owner_generation is not None
                    or repository.in_flight_count(session, record.id)):
                raise HTTPException(409, "任务仍有未收束工作")
            checkpoint = AgentCheckpoint.model_validate(record.checkpoint)
            connection = conversations.connection(session, record.connection_id)
            if (connection is None or connection.config_version != record.connection_version
                    or conversation.connection_id != record.connection_id
                    or conversation.connection_version != record.connection_version):
                raise HTTPException(409, "会话模型配置已变更")
            trigger = session.get(AIMessage, record.trigger_message_id) if record.trigger_message_id is not None else None
            if trigger is None or trigger.session_id != record.session_id:
                raise HTTPException(409, "任务起点消息不存在")
            if record.mode == "regenerate":
                self.chat.regeneration_source(session, record.session_id, trigger.id, record.history_updated_at)
            limits = record.resource_limits
            if data.resource_limits is not None:
                limits = data.resource_limits.model_dump(mode="json")
            changed = limits != record.resource_limits
            record.resource_limits = limits
            self._refresh_resources(session, record, changed=changed)
            if record.blocking_reasons:
                raise HTTPException(409, "任务资源条件尚未满足")
            self._ensure_capacity(session, record.session_id)
            status = "queued"
            if checkpoint.waiting_kind == "input":
                if record.input_id is None or not checkpoint.waiting_question:
                    raise HTTPException(409, "任务澄清记录不完整")
                status = "waiting_input"
            elif (checkpoint.waiting_kind in ("approval", "tasks")
                  or checkpoint.post_proposal == "inspection"
                  or (record.proposal_id is not None and checkpoint.post_proposal is None and not checkpoint.finish_only)):
                proposal = session.get(AIProposal, record.proposal_id) if record.proposal_id else None
                if proposal is None or proposal.session_id != record.session_id:
                    raise HTTPException(409, "任务依赖记录不存在")
                if proposal.status == "pending":
                    checkpoint.waiting_kind, status = "approval", "waiting_approval"
                elif proposal.status == "cancelled":
                    checkpoint.waiting_kind = None
                    checkpoint.finish_only, checkpoint.post_proposal = True, None
                elif proposal.kind == "inspection" or self._proposal_running(session, proposal):
                    checkpoint.waiting_kind, status = "tasks", "waiting_tasks"
                    checkpoint.post_proposal = proposal.kind
                else:
                    checkpoint.waiting_kind = None
                    checkpoint.post_proposal = proposal.kind
            work = repository.append_control(session, record, "resume", str(data.request_id), digest, record.run_id)
            record.run_id = str(uuid4())
            record.owner_generation = None
            record.checkpoint = checkpoint.model_dump(mode="json")
            repository.change_state(session, record, status, reason="settled")
            repository.persist_control_result(session, record, work, status)
            result = snapshot(session, record, control_action="resume", control_request_id=str(data.request_id),
                              worker_active=task_id in self.active)
            proposal_id = record.proposal_id
        if status == "queued":
            self._enqueue(task_id)
        elif status == "waiting_tasks":
            self._wake_proposal(proposal_id)
        return result

    def _ensure_capacity(self, session: Session, session_id: str) -> None:
        self.chat.ensure_not_busy(session_id)
        occupied = self.chat.busy.keys() | repository.occupied_sessions(session, include_interrupted=False)
        if session_id not in occupied and len(occupied) >= MAX_CHAT_OPERATIONS:
            raise HTTPException(503, "会话执行器容量已满")

    @staticmethod
    def _proposal_running(session: Session, proposal: AIProposal) -> bool:
        if proposal.status != "confirmed":
            return False
        if proposal.kind == "operation":
            if proposal.execution is None:
                raise HTTPException(409, "计划执行记录不存在")
            return proposal.execution["status"] in ("queued", "running")
        task = session.get(InspectionTask, proposal.task_id) if proposal.task_id else None
        if task is None:
            raise HTTPException(409, "巡检任务记录不存在")
        if task.status in ("queued", "running"):
            return True
        status = session.scalar(select(InspectionAIReport.status).where(
            InspectionAIReport.task_id == task.id))
        return status in ("queued", "running")

    def waiting_proposal(self, session, proposal_id: str) -> AIAgentTask | None:
        self._ensure_accepting()
        record = repository.task_for_proposal(session, proposal_id)
        if record is None or record.status == "completed":
            return None
        proposal = session.get(AIProposal, proposal_id)
        if (record.status not in ("waiting_approval", "paused") or proposal is None
                or proposal.session_id != record.session_id or proposal.status != "pending"):
            raise HTTPException(409, "任务当前不能批准该计划")
        return record

    def approval_started(self, session, task_id: str, proposal: AIProposal) -> None:
        self._ensure_accepting()
        record = session.get(AIAgentTask, task_id)
        if (record is None or record.status not in ("waiting_approval", "paused") or record.proposal_id != proposal.id
                or proposal.session_id != record.session_id):
            raise HTTPException(409, "计划不再属于等待中的任务")
        record.checkpoint = {**record.checkpoint, "waiting_kind": "tasks",
                             "post_proposal": proposal.kind}
        status = "paused" if record.status == "paused" else "waiting_tasks"
        repository.change_state(session, record, status, reason="settled")

    def reject_proposal(self, session: Session, task_id: str) -> None:
        self._ensure_accepting()
        record = session.get(AIAgentTask, task_id)
        if record is None or record.status not in ("waiting_approval", "paused"):
            raise HTTPException(409, "计划不再属于等待中的任务")
        paused = record.status == "paused"
        if not paused:
            record.run_id = str(uuid4())
            record.owner_generation = None
        record.checkpoint = {**record.checkpoint, "waiting_kind": None,
                             "finish_only": True, "post_proposal": None}
        proposal = session.get(AIProposal, record.proposal_id) if record.proposal_id else None
        if proposal is None or proposal.session_id != record.session_id or proposal.status != "cancelled":
            raise HTTPException(409, "计划拒绝尚未登记")
        repository.change_state(session, record, "paused" if paused else "queued", reason="settled")

    def notify_ready(self, task_id: str) -> None:
        with self.guard, self._session() as session:
            record = repository.task(session, task_id)
            if record.status != "queued":
                return
        self._enqueue(task_id)

    def proposal_completed(self, proposal_id: str) -> None:
        self._wake_proposal(proposal_id)

    def inspection_completed(self, inspection_task_id: str) -> None:
        self._wake(inspection_task_id)

    def report_completed(self, inspection_task_id: str, generation_id: str) -> None:
        self._wake(inspection_task_id, generation_id)

    def _wake(self, inspection_task_id: str, generation_id: str | None = None) -> None:
        if self.closed.is_set():
            return
        with self._session() as session:
            proposal_ids = list(session.scalars(select(AIAgentTask.proposal_id).join(
                AIProposal, AIProposal.id == AIAgentTask.proposal_id).where(
                    AIProposal.task_id == inspection_task_id, AIProposal.kind == "inspection",
                    AIAgentTask.status == "waiting_tasks")))
        for proposal_id in proposal_ids:
            self._wake_proposal(proposal_id, generation_id)

    def _finish_inspection(self, session: Session, record: AIAgentTask, complete: bool) -> None:
        history = self._answer_history(session, record)
        answer = "巡检已完成，AI 报告已生成。" if complete else "AI 报告已生成，部分主机未完成全部检查。"
        try:
            self._save_answer(session, record, history, answer)
        except HTTPException as exc:
            if exc.status_code not in (404, 409):
                raise
            logger.warning("Inspection answer conflict task=%s status=%s", record.id, exc.status_code)
            self._fail_record(session, record)
            return
        record.outcome = "achieved" if complete else "partial"
        record.checkpoint = {**record.checkpoint, "waiting_kind": None, "post_proposal": None,
                             "gaps": [] if complete else ["部分主机未完成全部检查。"]}
        self._complete_answer(session, record)

    def _wake_proposal(self, proposal_id: str, generation_id: str | None = None) -> None:
        if self.closed.is_set():
            return
        task_id = None
        with self._session(write=True) as session:
            record = repository.task_for_proposal(session, proposal_id)
            proposal = session.get(AIProposal, proposal_id)
            if (record is None or proposal is None or record.status != "waiting_tasks"
                    or record.proposal_id != proposal_id or proposal.session_id != record.session_id
                    or proposal.status != "confirmed" or record.blocking_reasons):
                return
            if proposal.kind == "inspection":
                inspection = session.execute(select(InspectionTask.status, InspectionTask.failed_hosts).where(
                    InspectionTask.id == proposal.task_id)).one_or_none()
                if inspection is None:
                    raise HTTPException(409, "巡检任务记录不存在")
                if inspection.status in ("queued", "running"):
                    return
                report = session.execute(select(InspectionAIReport.generation_id, InspectionAIReport.status).where(
                    InspectionAIReport.task_id == proposal.task_id)).one_or_none()
                expected = record.checkpoint.get("report_generation_id")
                if expected is None and report is not None:
                    # A completion may arrive before inspection_completed binds the report.
                    if generation_id is not None and generation_id != report.generation_id:
                        return
                    expected = report.generation_id
                    record.checkpoint = {**record.checkpoint, "report_generation_id": expected}
                if generation_id is not None and generation_id != expected:
                    return
                # 读取接口只提供当前报告代次；替换代次仍活动时同步等待身份，不能按旧完成通知提前读取。
                if report is not None and report.status in ("queued", "running"):
                    record.checkpoint = {**record.checkpoint, "report_generation_id": report.generation_id}
                    return
                # 已生成的报告直接交付，只有独立的后续目标需要继续调度。
                scope = record.checkpoint.get("investigation")
                planned = {plan["goal"]: plan["id"] for plan in record.checkpoint.get("plans", [])}
                follow_up = scope and any(
                    goal["condition"] != "unmet" and (
                        index not in planned or goal["verify"] and planned[index] == proposal_id)
                    for index, goal in enumerate(scope["goals"]))
                if report is not None and report.status == "completed" and not follow_up:
                    complete = inspection.status == "completed" and not inspection.failed_hosts
                    self._finish_inspection(session, record, complete)
                    return
            elif generation_id is not None or self._proposal_running(session, proposal):
                return
            task_id = record.id
            record.run_id = str(uuid4())
            record.owner_generation = None
            record.checkpoint = {**record.checkpoint, "waiting_kind": None,
                                 "post_proposal": proposal.kind, "report_generation_id": None}
            repository.change_state(session, record, "queued", reason="settled")
        if task_id is not None:
            self._enqueue(task_id)
