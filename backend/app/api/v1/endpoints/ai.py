import asyncio
import json
import logging
import queue
import threading
import time
from collections.abc import Callable
from contextlib import nullcontext
from functools import partial
from typing import Annotated, Literal

import anyio
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Path, Query, Request, Response
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from starlette.concurrency import run_in_threadpool
from starlette.background import BackgroundTask

from ...dependencies import Database, commit
from ....ai_models import AGENT_TASK_ACTIVE, AIAgentTask, AIConnection, AIMessage, AIProposal, AISession
from ....models import utc_now
from ....repositories import ai as repository
from ....repositories.ai import require_session
from ....schemas.ai import (AgentInputRequest, AgentResumeRequest, AgentSupplement, AgentTaskInput, AgentTaskSnapshot,
                             ArchiveSession, BranchInput, ConnectionInput, ConnectionResponse, DecisionInput, Detail,
                             FeatureModels, LegacySessionSummary, MessageInput, OperationRegistration, PinSession, RegenerateInput,
                             RenameSession, SessionActivity, Summary)
from ....schemas.pagination import DEFAULT_PAGE_SIZE, PageNumber, PageResponse, PageSize
from ....services.ai_feature_models import (config_guard, feature_connection, load_feature_models,
                                           save_feature_models)
from ....schemas.inspections import InspectionInput
from ....services.inspection_rules import load_rules
from ....services.ai_provider import MAX_TOTAL_SECONDS, ProviderError
from ....services.ssh_assets import asset_snapshot

router = APIRouter(prefix="/ai", tags=["AI 运维"])
logger = logging.getLogger(__name__)


def require_connection(session: Database, connection_id: int) -> AIConnection:
    record = repository.connection(session, connection_id)
    if record is None:
        raise HTTPException(404, "模型连接不存在")
    return record


def ensure_session_work_idle(session_id: str, request: Request, session: Database) -> None:
    task_ids = repository.linked_task_ids(session, session_id)
    # 报告提交持管理器锁后写数据库；检查活动前释放读取事务，禁止反向等待。
    session.rollback()
    request.app.state.ai_operations.ensure_idle(session_id)
    request.app.state.inspections.ensure_available()
    request.app.state.inspection_analysis.ensure_available()
    inspection_running, _ = request.app.state.inspections.activity(task_ids)
    report_running, _ = request.app.state.inspection_analysis.activity(task_ids)
    if inspection_running or report_running:
        raise HTTPException(409, "会话关联的巡检或分析仍在运行")


@router.get("/connections", response_model=list[ConnectionResponse] | PageResponse[ConnectionResponse])
def list_connections(session: Database, page: PageNumber = None,
                     page_size: PageSize = DEFAULT_PAGE_SIZE) -> list[AIConnection] | PageResponse[ConnectionResponse]:
    result = repository.connections(session, page, page_size)
    if page is None:
        return result
    items, total = result
    return PageResponse[ConnectionResponse](items=[ConnectionResponse.model_validate(item) for item in items], total=total)


@router.get("/feature-models", response_model=FeatureModels)
def read_feature_models(request: Request) -> FeatureModels:
    return load_feature_models(request.app.state.data_dir)


@router.put("/feature-models", response_model=FeatureModels)
def update_feature_models(data: FeatureModels, request: Request, session: Database) -> FeatureModels:
    return save_feature_models(request.app.state.data_dir, data, session)


@router.post("/connections", response_model=ConnectionResponse, status_code=201)
def create_connection(data: ConnectionInput, request: Request, session: Database) -> AIConnection:
    encrypted = request.app.state.cipher.encrypt(data.api_key.encode()).decode() if data.api_key else None
    try:
        return repository.save_connection(session, data, encrypted)
    except IntegrityError:
        session.rollback()
        raise HTTPException(409, "连接名称重复") from None


@router.put("/connections/{connection_id}", response_model=ConnectionResponse)
def update_connection(connection_id: int, data: ConnectionInput, request: Request, session: Database) -> AIConnection:
    record = require_connection(session, connection_id)
    encrypted = request.app.state.cipher.encrypt(data.api_key.encode()).decode() if data.api_key else None
    if data.api_key and record.api_key_encrypted and request.app.state.cipher.decrypt(record.api_key_encrypted.encode()).decode() == data.api_key:
        encrypted = None
    try:
        return repository.save_connection(session, data, encrypted, record)
    except IntegrityError:
        session.rollback()
        raise HTTPException(409, "连接名称重复") from None


@router.delete("/connections/{connection_id}", status_code=204)
def delete_connection(connection_id: int, request: Request, session: Database) -> Response:
    with config_guard:
        record = require_connection(session, connection_id)
        config = load_feature_models(request.app.state.data_dir)
        if connection_id in (config.chat_connection_id, config.inspection_report_connection_id):
            raise HTTPException(409, "连接已被 AI 功能模型配置引用")
        if session.scalar(select(func.count()).select_from(AISession).where(AISession.connection_id == record.id)):
            raise HTTPException(409, "连接已关联会话")
        session.delete(record)
        commit(session)
    return Response(status_code=204)


@router.post("/connections/{connection_id}/test", response_model=ConnectionResponse)
def test_connection(connection_id: int, request: Request, session: Database) -> AIConnection:
    record = require_connection(session, connection_id)
    original_version = record.version
    session.expunge(record)
    session.rollback()
    chat, tool = request.app.state.ai.test(record)
    record = require_connection(session, connection_id)
    if record.version != original_version:
        raise HTTPException(409, "连接已修改，请重新测试")
    record.chat_status, record.tool_status = chat, tool
    commit(session)
    return record


@router.get("/sessions/management", response_model=list[Summary])
def management_sessions(session: Database) -> list[AISession]:
    return repository.sessions(session, legacy_limit=None)


@router.get("/sessions", response_model=list[LegacySessionSummary] | PageResponse[LegacySessionSummary])
def list_sessions(session: Database, page: PageNumber = None,
                   page_size: PageSize = DEFAULT_PAGE_SIZE) -> list[AISession] | PageResponse[LegacySessionSummary]:
    result = repository.sessions(session, page, page_size)
    if page is None:
        return result
    items, total = result
    return PageResponse[LegacySessionSummary](items=[LegacySessionSummary.model_validate(item) for item in items], total=total)


@router.post("/sessions", response_model=Summary, status_code=201)
def create_session(request: Request, session: Database) -> AISession:
    with config_guard:
        record = feature_connection(session, request.app.state.data_dir, "chat")
        if record is None:
            raise HTTPException(409, "请先配置可用的 AI 对话模型")
        return repository.create_session(session, record)


@router.get("/sessions/{session_id}", response_model=Detail)
def read_session(session_id: UUID, request: Request, session: Database) -> AISession:
    request.app.state.ai_operations.ensure_available()
    return require_session(session, session_id)


@router.patch("/sessions/{session_id}", response_model=Summary)
def update_session(session_id: UUID, data: RenameSession | PinSession | ArchiveSession,
                   request: Request, session: Database) -> Summary:
    ai = request.app.state.ai
    archiving = isinstance(data, ArchiveSession) and data.archived
    # 归档与登记、任务接受共用锁；先检查执行器，再取得数据库写锁。
    with ai.guard if archiving else nullcontext():
        if archiving:
            ai.ensure_not_busy(str(session_id))
            ensure_session_work_idle(str(session_id), request, session)
        with session.begin():
            session.execute(text("BEGIN IMMEDIATE"))
            conversation = require_session(session, session_id, writable=not isinstance(data, ArchiveSession))
            if isinstance(data, RenameSession):
                conversation.title = data.title
                conversation.title_manual = True
            elif isinstance(data, PinSession):
                if data.pinned != (conversation.pinned_at is not None):
                    conversation.pinned_at = utc_now() if data.pinned else None
            elif data.archived != (conversation.archived_at is not None):
                if data.archived:
                    repository.ensure_archivable(session, conversation.id)
                    conversation.pinned_at = None
                conversation.archived_at = utc_now() if data.archived else None
            return Summary.model_validate(conversation)


@router.post("/sessions/{session_id}/messages/{message_id}/branches", response_model=Detail, status_code=201)
def branch_session(session_id: UUID, message_id: Annotated[int, Path(gt=0, le=2**63 - 1)],
                   data: BranchInput, request: Request, session: Database) -> Detail:
    ai = request.app.state.ai
    cancelled = ai.acquire(str(session_id))
    try:
        session.rollback()
        ensure_session_work_idle(str(session_id), request, session)
        session.execute(text("BEGIN IMMEDIATE"))
        source = require_session(session, session_id, writable=True)
        target = session.get(AIMessage, message_id)
        if target is None or target.session_id != source.id:
            raise HTTPException(404, "消息不存在")
        if target.role not in ("user", "assistant") or (not data.include_message and target.role != "user"):
            raise HTTPException(409, "该消息角色不支持此分支操作")
        repository.ensure_messages_idle(session, source.id)
        record = require_connection(session, source.connection_id)
        if source.connection_version != record.config_version:
            raise HTTPException(409, "模型连接已修改，请新建会话")
        if cancelled.is_set():
            raise HTTPException(409, "请求已取消")
        branch = repository.branch_session(session, source, message_id, data.include_message)
        detail = Detail.model_validate(branch)
        if cancelled.is_set():
            raise HTTPException(409, "请求已取消")
        commit(session)
        return detail
    except Exception:
        session.rollback()
        raise
    finally:
        ai.release(str(session_id))


def session_activity(session_id: UUID, request: Request, session: Database) -> SessionActivity:
    session.rollback()
    # 先观察决策执行器，再读取关联，避免决策刚提交任务并释放锁时漏报活动。
    chat_running, chat_stopping = request.app.state.ai.activity(str(session_id))
    operation_running, operation_stopping = request.app.state.ai_operations.activity(str(session_id))
    task_ids = repository.linked_task_ids(session, str(session_id))
    agent_status = session.scalar(select(AIAgentTask.status).where(
        AIAgentTask.session_id == str(session_id), AIAgentTask.status.in_(AGENT_TASK_ACTIVE)))
    session.rollback()
    inspection_running, inspection_stopping = request.app.state.inspections.activity(task_ids)
    report_running, report_stopping = request.app.state.inspection_analysis.activity(task_ids)
    return SessionActivity(running=chat_running or operation_running or inspection_running or report_running or agent_status is not None,
                           stopping=chat_stopping or operation_stopping or inspection_stopping or report_stopping or agent_status == "cancelling")


@router.get("/sessions/{session_id}/activity", response_model=SessionActivity)
def read_session_activity(session_id: UUID, request: Request, session: Database) -> SessionActivity:
    require_session(session, session_id)
    return session_activity(session_id, request, session)


@router.post("/sessions/{session_id}/stop", response_model=SessionActivity)
def stop_session(session_id: UUID, request: Request, session: Database) -> SessionActivity:
    request.app.state.agent_tasks.cancel_session(str(session_id))
    request.app.state.ai.cancel(str(session_id))
    request.app.state.ai_operations.cancel(str(session_id))
    task_ids = repository.linked_task_ids(session, str(session_id))
    session.rollback()
    for task_id in task_ids:
        request.app.state.inspections.cancel(task_id)
    for task_id in task_ids:
        request.app.state.inspection_analysis.cancel(task_id)
    return session_activity(session_id, request, session)


@router.get("/sessions/{session_id}/agent-tasks", response_model=PageResponse[AgentTaskSnapshot])
def list_agent_tasks(session_id: UUID, request: Request, page: PageNumber = 1,
                     page_size: PageSize = DEFAULT_PAGE_SIZE, request_id: UUID | None = None) -> PageResponse[AgentTaskSnapshot]:
    return request.app.state.agent_tasks.list_tasks(
        str(session_id), page, page_size, str(request_id) if request_id is not None else None)


@router.post("/sessions/{session_id}/agent-tasks", response_model=AgentTaskSnapshot, status_code=202)
def create_agent_task(session_id: UUID, data: AgentTaskInput, request: Request, response: Response) -> AgentTaskSnapshot:
    result = request.app.state.agent_tasks.accept(str(session_id), data)
    response.headers["Location"] = f"/api/v1/ai/agent-tasks/{result.agent_task_id}"
    return result


@router.post("/agent-tasks/{agent_task_id}/inputs", response_model=AgentTaskSnapshot, status_code=202)
def input_agent_task(agent_task_id: UUID, data: AgentInputRequest, request: Request) -> AgentTaskSnapshot:
    return request.app.state.agent_tasks.submit_input(str(agent_task_id), data)


@router.post("/agent-tasks/{agent_task_id}/supplements", response_model=AgentTaskSnapshot, status_code=202)
def supplement_agent_task(agent_task_id: UUID, data: AgentSupplement, request: Request) -> AgentTaskSnapshot:
    return request.app.state.agent_tasks.submit_input(str(agent_task_id), data)


@router.post("/agent-tasks/{agent_task_id}/resume", response_model=AgentTaskSnapshot, status_code=202)
def resume_agent_task(agent_task_id: UUID, data: AgentResumeRequest, request: Request) -> AgentTaskSnapshot:
    return request.app.state.agent_tasks.resume(str(agent_task_id), data)


@router.get("/agent-tasks/{agent_task_id}", response_model=AgentTaskSnapshot)
def read_agent_task(agent_task_id: UUID, request: Request,
                    control_action: Literal["inputs", "resume"] | None = None,
                    control_request_id: UUID | None = None) -> AgentTaskSnapshot:
    if (control_action is None) != (control_request_id is None):
        raise HTTPException(422, "参数格式不正确，请检查该字段")
    return request.app.state.agent_tasks.read(
        str(agent_task_id), control_action, str(control_request_id) if control_request_id is not None else None)


@router.get("/agent-tasks/{agent_task_id}/events", response_class=StreamingResponse)
def agent_task_events(agent_task_id: UUID, request: Request,
                      after_seq: Annotated[int, Query(ge=0, le=9_007_199_254_740_991)],
                      last_event_id: Annotated[str | None, Header(max_length=16)] = None) -> StreamingResponse:
    if last_event_id is not None:
        if not last_event_id.isascii() or not last_event_id.isdecimal():
            raise HTTPException(422, "参数格式不正确，请检查该字段")
        if int(last_event_id) != after_seq:
            raise HTTPException(409, "事件位置不一致")
    manager = request.app.state.agent_tasks
    first_batch = manager.event_batch(str(agent_task_id), after_seq)

    async def stream():
        with manager.subscribe(str(agent_task_id)) as channel:
            async for chunk in observe(channel):
                yield chunk

    async def observe(channel):
        cursor = after_seq
        rows, ended = first_batch
        last_heartbeat = time.monotonic()
        while not manager.closed.is_set():
            for _ in range(channel.qsize()):
                item = channel.get_nowait()
                if item is None:
                    return
                kind, fragment = item
                yield event(kind, {"agent_task_id": str(agent_task_id), "text": fragment})
            for row in rows:
                yield f"id: {row.seq}\n" + event(row.kind, row.model_dump(mode="json"))
                cursor = row.seq
            if ended:
                return
            if time.monotonic() - last_heartbeat >= 15:
                yield ": keepalive\n\n"
                last_heartbeat = time.monotonic()
            if not rows:
                await asyncio.sleep(0.5)
            rows, ended = await run_in_threadpool(manager.event_batch, str(agent_task_id), cursor)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/sessions/{session_id}/operations", response_model=OperationRegistration, status_code=201)
def register_operation(session_id: UUID, request: Request) -> OperationRegistration:
    return OperationRegistration(operation_id=request.app.state.ai.reserve(str(session_id)))


@router.delete("/sessions/{session_id}/operations/{operation_id}", status_code=204)
def release_operation(session_id: UUID, operation_id: UUID, request: Request, session: Database) -> Response:
    require_session(session, session_id, writable=True)
    request.app.state.ai.release_reservation(str(session_id), operation_id.hex)
    return Response(status_code=204)


@router.delete("/sessions/{session_id}", status_code=204)
def delete_session(session_id: UUID, request: Request, session: Database) -> Response:
    ai = request.app.state.ai
    ai.acquire(str(session_id))
    try:
        request.app.state.ai_operations.ensure_idle(str(session_id))
        conversation = require_session(session, session_id)
        session.delete(conversation)
        commit(session)
        return Response(status_code=204)
    finally:
        ai.release(str(session_id))


def event(name: str, data: dict) -> str:
    return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@router.post("/sessions/{session_id}/messages", response_class=StreamingResponse)
def send_message(session_id: UUID, data: MessageInput, request: Request, session: Database) -> StreamingResponse:
    ai = request.app.state.ai
    cancelled = ai.acquire(str(session_id), data.operation_id.hex if data.operation_id is not None else None)
    try:
        ensure_session_work_idle(str(session_id), request, session)
        conversation = require_session(session, session_id, writable=True)
        record = require_connection(session, conversation.connection_id)
        if conversation.connection_version != record.config_version:
            raise HTTPException(409, "模型连接已修改，请新建会话")
        session.rollback()
        return stream_chat(session_id, request, cancelled, partial(ai.send, str(session_id), data.content))
    except Exception:
        ai.release(str(session_id))
        raise


@router.post("/sessions/{session_id}/messages/{message_id}/regenerate", response_class=StreamingResponse)
def regenerate_message(session_id: UUID, message_id: Annotated[int, Path(gt=0, le=2**63 - 1)],
                       data: RegenerateInput, request: Request, session: Database) -> StreamingResponse:
    ai = request.app.state.ai
    cancelled = ai.acquire(str(session_id), data.operation_id.hex if data.operation_id is not None else None)
    try:
        session.rollback()
        ai.regeneration_source(session, str(session_id), message_id, data.expected_updated_at)
        ensure_session_work_idle(str(session_id), request, session)
        if cancelled.is_set():
            raise HTTPException(409, "请求已取消")
        return stream_chat(session_id, request, cancelled, partial(
            ai.regenerate, str(session_id), message_id, data.content, data.expected_updated_at))
    except Exception:
        ai.release(str(session_id))
        raise


def stream_chat(session_id: UUID, request: Request, cancelled: threading.Event,
                generate: Callable[..., Detail]) -> StreamingResponse:
    ai = request.app.state.ai
    deadline = time.monotonic() + MAX_TOTAL_SECONDS
    release_guard = threading.Lock()
    released = False
    output: queue.Queue[tuple[str, object]] = queue.Queue(maxsize=16)
    stream_started = threading.Event()

    def release_once() -> None:
        nonlocal released
        with release_guard:
            if not released:
                released = True
                ai.release(str(session_id))

    def enqueue(kind: str, payload: object) -> None:
        while not cancelled.is_set() and time.monotonic() < deadline:
            try:
                output.put((kind, payload), timeout=0.2)
                return
            except queue.Full:
                continue
        raise RuntimeError("客户端已断开或请求超时")

    def work() -> None:
        try:
            detail = generate(on_token=lambda text_value: enqueue("token", text_value),
                              on_reasoning=lambda text_value: enqueue("reasoning", text_value),
                              on_progress=lambda stage: enqueue("progress", stage),
                              cancel=cancelled, deadline=deadline)
            enqueue("done", detail)
        except Exception as exc:
            # 复用巡检分析的受控原因日志；其他异常仅记录类型，避免泄露底层请求或凭据。
            reason = str(exc) if isinstance(exc, ProviderError) else type(exc).__name__
            logger.error("AI session %s failed after %.1fs: %s: %s", session_id,
                         MAX_TOTAL_SECONDS - (deadline - time.monotonic()), type(exc).__name__, reason)
            try:
                enqueue("error", None)
            except RuntimeError:
                pass
        finally:
            release_once()

    async def stream():
        producer = asyncio.create_task(run_in_threadpool(work))
        stream_started.set()
        try:
            while True:
                try:
                    kind, payload = await run_in_threadpool(output.get, True, 0.2)
                except queue.Empty:
                    if producer.done() and output.empty():
                        yield event("error", {})
                        break
                    continue
                if kind == "token":
                    yield event("token", {"text": payload})
                elif kind == "reasoning":
                    yield event("reasoning", {"text": payload})
                elif kind == "progress":
                    yield event("progress", {"stage": payload})
                elif kind == "done":
                    yield event("done", {"session": payload.model_dump(mode="json")})
                    break
                else:
                    yield event("error", {})
                    break
        finally:
            cancelled.set()
            with anyio.CancelScope(shield=True):
                await producer
            release_once()

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
                             background=BackgroundTask(lambda: release_once() if not stream_started.is_set() else None))


@router.post("/sessions/{session_id}/proposals/{proposal_id}/decision", response_model=Detail)
def decide(session_id: UUID, proposal_id: UUID, data: DecisionInput, request: Request, session: Database) -> AISession:
    request.app.state.ai_operations.ensure_available()
    ai = request.app.state.ai
    cancelled = ai.acquire(str(session_id), data.operation_id.hex if data.operation_id is not None else None,
                           proposal_id=str(proposal_id))
    try:
        session.rollback()
        if data.approve:
            proposal = session.get(AIProposal, str(proposal_id))
            if proposal is not None and proposal.session_id == str(session_id) and proposal.status == "pending":
                ensure_session_work_idle(str(session_id), request, session)
        session.rollback()
        session.execute(text("BEGIN IMMEDIATE"))
        conversation = require_session(session, session_id, writable=True)
        proposal = session.get(AIProposal, str(proposal_id))
        if proposal is None or proposal.session_id != conversation.id:
            raise HTTPException(404, "计划不存在")
        failed_ids = set(data.ssh_failed_host_ids)
        if failed_ids and (not data.approve or proposal.kind != "inspection"
                           or len(failed_ids) != len(data.ssh_failed_host_ids)
                           or not failed_ids.issubset(host["id"] for host in proposal.hosts)):
            raise HTTPException(422, "连接失败的主机必须属于本次确认的巡检计划")
        agent_tasks = request.app.state.agent_tasks
        if proposal.status == ("confirmed" if data.approve else "cancelled"):
            return conversation
        if proposal.status != "pending":
            raise HTTPException(409, "计划已处理")
        waiting_task = agent_tasks.waiting_proposal(session, proposal.id)
        waiting_task_id = waiting_task.id if waiting_task is not None else None
        if cancelled.is_set():
            raise HTTPException(409, "请求已取消")
        if not data.approve:
            proposal.status = "cancelled"
            if waiting_task_id is not None:
                agent_tasks.reject_proposal(session, waiting_task_id)
            commit(session)
            if waiting_task_id is not None:
                agent_tasks.notify_ready(waiting_task_id)
            return conversation
        record = require_connection(session, conversation.connection_id)
        if conversation.connection_version != record.config_version:
            raise HTTPException(409, "模型连接已修改，请新建会话")
        if record.chat_status != "passed" or record.tool_status != "passed":
            raise HTTPException(409, "模型测试未通过，不能执行 AI 运维计划")
        if proposal.kind == "operation":
            if waiting_task_id is not None:
                agent_tasks.approval_started(session, waiting_task_id, proposal)
            request.app.state.ai_operations.start(session, proposal, cancelled)
            if cancelled.is_set():
                request.app.state.ai_operations.cancel(str(session_id))
                raise HTTPException(409, "请求已取消，已提交命令的结果请在会话中核对")
            session.expire_all()
            return conversation
        for host in proposal.hosts:
            if not host.get("asset_snapshot") or asset_snapshot(session, "host", host["id"]) != host["asset_snapshot"]:
                raise HTTPException(409, "主机已变更，请重新准备运维计划")
        selected = InspectionInput(name=proposal.name,
                                   hosts=[{"id": item["id"], "version": item["version"]} for item in proposal.hosts],
                                   checks=proposal.checks)
        config = load_rules(request.app.state.data_dir)
        if cancelled.is_set():
            raise HTTPException(409, "请求已取消")

        def link(task):
            if cancelled.is_set():
                raise HTTPException(409, "请求已取消")
            if failed_ids:
                request.app.state.inspections.record_preflight_failures(task, failed_ids)
            proposal.status = "confirmed"
            proposal.task_id = task.id
            if waiting_task_id is not None:
                agent_tasks.approval_started(session, waiting_task_id, proposal)

        task = request.app.state.inspections.start(session, selected, config, before_commit=link)
        if cancelled.is_set():
            request.app.state.inspections.cancel(task.id)
            request.app.state.inspection_analysis.cancel(task.id)
            raise HTTPException(409, "请求已取消")
        return conversation
    except Exception:
        session.rollback()
        raise
    finally:
        ai.release(str(session_id))
