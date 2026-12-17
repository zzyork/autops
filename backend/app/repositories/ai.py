from copy import deepcopy
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import delete, or_, select, update
from sqlalchemy.orm import Session

from ..ai_models import AIAgentTask, AIConnection, AIMessage, AIMessageAttachment, AIProposal, AISession, AIToolHistory
from ..inspection_models import InspectionAIReport, InspectionTask
from ..models import utc_now
from ..schemas.ai import ConnectionInput
from ..schemas.pagination import DEFAULT_PAGE_SIZE
from . import ai_tasks, inspection_analysis, inspections
from .pagination import fetch_rows


def connections(session: Session, page: int | None = None,
                 page_size: int = DEFAULT_PAGE_SIZE) -> list[AIConnection] | tuple[list[AIConnection], int]:
    return fetch_rows(session, select(AIConnection).order_by(AIConnection.id), page, page_size)


def connection(session: Session, connection_id: int) -> AIConnection | None:
    return session.get(AIConnection, connection_id)


def primary_connection(session: Session) -> AIConnection | None:
    return session.scalar(select(AIConnection).where(AIConnection.is_default.is_(True)))


def save_connection(session: Session, data: ConnectionInput, encrypted: str | None,
                    record: AIConnection | None = None) -> AIConnection:
    include_stream_usage = data.include_stream_usage
    if record is not None and "include_stream_usage" not in data.model_fields_set:
        include_stream_usage = record.include_stream_usage
    for field in ("is_default", "is_backup"):
        if getattr(data, field):
            previous = update(AIConnection).where(getattr(AIConnection, field).is_(True))
            if record is not None:
                previous = previous.where(AIConnection.id != record.id)
            session.execute(previous.values({field: False}))
    if record is None:
        record = AIConnection()
        session.add(record)
    else:
        changed = (any(getattr(record, field) != getattr(data, field)
                       for field in ("protocol", "base_url", "model")) or encrypted is not None
                   or record.include_stream_usage != include_stream_usage)
        if changed:
            record.config_version += 1
            record.chat_status = record.tool_status = "untested"
    for field in ("name", "protocol", "base_url", "model", "is_default", "is_backup"):
        setattr(record, field, getattr(data, field))
    record.include_stream_usage = include_stream_usage
    if encrypted is not None:
        record.api_key_encrypted = encrypted
    session.commit()
    session.refresh(record)
    return record


def sessions(session: Session, page: int | None = None, page_size: int = DEFAULT_PAGE_SIZE,
             *, legacy_limit: int | None = 100) -> list[AISession] | tuple[list[AISession], int]:
    query = select(AISession).order_by(AISession.updated_at.desc(), AISession.id.desc())
    return fetch_rows(session, query, page, page_size, legacy_limit=legacy_limit)


def create_session(session: Session, record: AIConnection) -> AISession:
    conversation = AISession(id=str(uuid4()), title="新会话", connection_id=record.id,
                             connection_version=record.config_version)
    session.add(conversation)
    session.commit()
    return conversation


def get_session(session: Session, session_id: str) -> AISession | None:
    return session.get(AISession, session_id)


def require_session(session: Session, session_id: str | UUID, *, writable: bool = False) -> AISession:
    conversation = get_session(session, str(session_id))
    if conversation is None:
        raise HTTPException(404, "会话不存在")
    if writable and conversation.archived_at is not None:
        raise HTTPException(409, "会话已归档，请先取消归档")
    return conversation


def ensure_messages_idle(session: Session, session_id: str) -> None:
    if session.scalar(select(AIMessage.id).where(
            AIMessage.session_id == session_id, AIMessage.in_flight.is_(True)).limit(1)) is not None:
        raise HTTPException(409, "会话存在尚未结束的消息")


def ensure_archivable(session: Session, session_id: str) -> None:
    ai_tasks.ensure_session_idle(session, session_id)
    ensure_messages_idle(session, session_id)
    # 在归档写事务中复核任务状态，覆盖执行器检查后刚被认领的关联报告。
    blocked = select(AIProposal.id).outerjoin(InspectionTask, AIProposal.task_id == InspectionTask.id).outerjoin(
        InspectionAIReport, AIProposal.task_id == InspectionAIReport.task_id).where(
        AIProposal.session_id == session_id, or_(
            AIProposal.status == "pending",
            AIProposal.execution["status"].as_string().in_(("queued", "running")),
            InspectionTask.status.in_(inspections.ACTIVE),
            InspectionAIReport.status.in_(inspection_analysis.ACTIVE)))
    if session.scalar(blocked.limit(1)) is not None:
        raise HTTPException(409, "会话存在执行中或待确认的计划")


def branch_session(session: Session, source: AISession, message_id: int, include_message: bool) -> AISession:
    """Stage the branch in the caller's transaction without copying executable plans."""
    cutoff = AIMessage.id <= message_id if include_message else AIMessage.id < message_id
    prior = list(session.scalars(select(AIMessage).where(AIMessage.session_id == source.id, cutoff)
                                 .order_by(AIMessage.id)))
    suffix = "（分支）"
    branch = AISession(id=str(uuid4()), title=source.title[:100 - len(suffix)] + suffix,
                       connection_id=source.connection_id, connection_version=source.connection_version,
                       messages=[AIMessage(role=item.role, content=item.content, status=item.status,
                                           in_flight=False, created_at=item.created_at) for item in prior],
                       proposals=[])
    session.add(branch)
    for original, copied in zip(prior, branch.messages):
        copied.attachments = [AIMessageAttachment(name=file.name, size=file.size, media_type=file.media_type,
                                                  encrypted=file.encrypted) for file in original.attachments]
    session.flush()
    message_ids = {original.id: copied.id for original, copied in zip(prior, branch.messages)}
    # Tool calls belong to the user message, but occur after it and before its assistant reply.
    complete_turns = {user.id for user, assistant in zip(prior, prior[1:])
                      if user.role == "user" and assistant.role == "assistant"
                      and user.status == assistant.status == "completed"}
    for entry in history(session, source.id):
        if entry.message_id in complete_turns and entry.name != "readonly_execution":
            session.add(AIToolHistory(session_id=branch.id, message_id=message_ids[entry.message_id],
                                      call_id=entry.call_id, round_index=entry.round_index,
                                      call_index=entry.call_index, assistant_text=entry.assistant_text,
                                      name=entry.name, arguments=deepcopy(entry.arguments), result=deepcopy(entry.result)))
    return branch


def history(session: Session, session_id: str, *, before_message_id: int | None = None,
            agent_task_id: str | None = None) -> list[AIToolHistory]:
    query = select(AIToolHistory).where(AIToolHistory.session_id == session_id,
        (AIToolHistory.agent_task_id == agent_task_id if agent_task_id is not None else or_(
            AIToolHistory.agent_task_id.is_(None), AIToolHistory.name == "readonly_execution")))
    if before_message_id is not None:
        query = query.where(AIToolHistory.message_id < before_message_id)
    return list(session.scalars(query.order_by(AIToolHistory.id)))


def failed_topics(session: Session, session_id: str, before_message_id: int) -> list[AIToolHistory]:
    """仅恢复原发送消息上已定位的主题，排除重答及替换后迁移的记录。"""
    query = (select(AIToolHistory).join(AIAgentTask, AIToolHistory.agent_task_id == AIAgentTask.id)
             .join(AIMessage, AIAgentTask.trigger_message_id == AIMessage.id).where(
                 AIToolHistory.session_id == session_id, AIAgentTask.session_id == session_id,
                 AIMessage.session_id == session_id, AIToolHistory.message_id == AIMessage.id,
                 AIMessage.id < before_message_id, AIMessage.role == "user", AIMessage.status == "failed",
                 AIAgentTask.mode == "send", AIAgentTask.status == "failed", AIAgentTask.goal == AIMessage.content,
                 AIToolHistory.name == "set_investigation"))
    return list(session.scalars(query))


def messages(session: Session, session_id: str, *, before_message_id: int | None = None) -> list[AIMessage]:
    query = select(AIMessage).where(AIMessage.session_id == session_id)
    if before_message_id is not None:
        query = query.where(AIMessage.id < before_message_id)
    return list(session.scalars(query.order_by(AIMessage.id)))


def proposals(session: Session, session_id: str) -> list[AIProposal]:
    return list(session.scalars(select(AIProposal).where(AIProposal.session_id == session_id)
                                .order_by(AIProposal.id)))


def proposal_states(session: Session, session_id: str) -> list[dict]:
    """Read current confirmation and execution states without loading command output or check payloads."""
    query = select(
        AIProposal.id, AIProposal.kind, AIProposal.name, AIProposal.status, AIProposal.task_id,
        AIProposal.execution["status"].as_string().label("execution_status"),
        AIProposal.execution["error_code"].as_string().label("execution_error_code"),
        InspectionTask.status.label("task_status"), InspectionTask.host_count,
        InspectionTask.completed_hosts, InspectionTask.failed_hosts,
        InspectionAIReport.status.label("analysis_status"), InspectionAIReport.generation_id,
        InspectionAIReport.started_at.label("analysis_started_at"),
        InspectionAIReport.finished_at.label("analysis_finished_at"),
        InspectionAIReport.report["generated_at"].as_string().label("report_generated_at"),
    ).outerjoin(InspectionTask, AIProposal.task_id == InspectionTask.id).outerjoin(
        InspectionAIReport, AIProposal.task_id == InspectionAIReport.task_id).where(
        AIProposal.session_id == session_id).order_by(AIProposal.id)
    result = []
    for row in session.execute(query):
        state = {"id": row.id, "kind": row.kind, "name": row.name, "status": row.status,
                 "task_id": row.task_id}
        if row.kind == "inspection":
            state["task"] = None
            if row.task_status is not None:
                state["task"] = {"id": row.task_id, "status": row.task_status, "host_count": row.host_count,
                                 "completed_hosts": row.completed_hosts, "failed_hosts": row.failed_hosts}
                state["task"]["analysis"] = {
                    "status": row.analysis_status if row.analysis_status is not None else "not_generated",
                    "generation_id": row.generation_id,
                    "started_at": row.analysis_started_at.isoformat() if row.analysis_started_at is not None else None,
                    "finished_at": row.analysis_finished_at.isoformat() if row.analysis_finished_at is not None else None,
                    "report_generated_at": row.report_generated_at}
        else:
            state["execution"] = None
            if row.execution_status is not None:
                state["execution"] = {"status": row.execution_status, "error_code": row.execution_error_code}
        result.append(state)
    return result


def linked_task_ids(session: Session, session_id: str) -> list[str]:
    return list(session.scalars(select(AIProposal.task_id).where(
        AIProposal.session_id == session_id, AIProposal.task_id.is_not(None)).distinct()))


def add_user(session: Session, conversation: AISession, content: str, *, commit: bool = True) -> AIMessage:
    if conversation.title == "新会话" and not conversation.title_manual:
        # 首问也可能是“新会话”；写入时复核手动命名，避免覆盖并发重命名。
        session.execute(update(AISession).where(
            AISession.id == conversation.id, AISession.title_manual.is_(False),
            ~AISession.messages.any()).values(title=content[:100]))
    message = AIMessage(session_id=conversation.id, role="user", content=content, status="failed", in_flight=True)
    session.add(message)
    conversation.updated_at = utc_now()
    if commit:
        session.commit()
    return message


def finish_failure(session: Session, user_id: int, status: str) -> None:
    message = session.get(AIMessage, user_id)
    if message is not None and message.in_flight:
        message.status = status
        message.in_flight = False
        session.commit()


def complete(session: Session, user_id: int, conversation: AISession, content: str,
             calls: list[dict], pending: list[dict], *, commit: bool = True) -> AIMessage:
    user = session.get(AIMessage, user_id)
    user.status = "completed"
    user.in_flight = False
    assistant = AIMessage(session_id=conversation.id, role="assistant", content=content)
    session.add(assistant)
    for call in calls:
        session.add(AIToolHistory(session_id=conversation.id, message_id=user_id, **call))
    for proposal in pending:
        session.add(AIProposal(session_id=conversation.id, **proposal))
    conversation.updated_at = utc_now()
    if commit:
        session.commit()
    return assistant


def replace_turn(session: Session, conversation: AISession, user: AIMessage, content: str,
                 reply: str, calls: list[dict], pending: list[dict]) -> None:
    """Stage the replacement in the caller's locked transaction; preserve confirmed tasks."""
    replaced_history = list(session.scalars(select(AIToolHistory).where(
        AIToolHistory.session_id == conversation.id, AIToolHistory.message_id >= user.id,
        AIToolHistory.agent_task_id.is_(None))))
    proposal_ids = {entry.result["proposal"]["id"] for entry in replaced_history
                    if entry.name in ("prepare_inspection", "prepare_operation") and isinstance(entry.result.get("proposal"), dict)
                    and isinstance(entry.result["proposal"].get("id"), str)}
    session.execute(delete(AIToolHistory).where(
        AIToolHistory.session_id == conversation.id, AIToolHistory.message_id >= user.id,
        AIToolHistory.agent_task_id.is_(None),
        AIToolHistory.name != "readonly_execution"))
    session.execute(update(AIToolHistory).where(
        AIToolHistory.session_id == conversation.id, AIToolHistory.message_id > user.id,
        or_(AIToolHistory.agent_task_id.is_not(None), AIToolHistory.name == "readonly_execution")
    ).values(message_id=user.id))
    if proposal_ids:
        session.execute(delete(AIProposal).where(
            AIProposal.session_id == conversation.id, AIProposal.id.in_(proposal_ids),
            AIProposal.status.in_(("pending", "cancelled")), AIProposal.task_id.is_(None)))
    user.content = content
    assistant = complete(session, user.id, conversation, reply, calls, pending, commit=False)
    # Allocate the new message ID while the old tail still exists, avoiding SQLite ID reuse.
    session.flush()
    session.execute(delete(AIMessage).where(
        AIMessage.session_id == conversation.id, AIMessage.id > user.id, AIMessage.id != assistant.id))
    session.expire(conversation, ["messages", "proposals", "tool_history"])


def interrupt_unfinished(session: Session) -> None:
    session.execute(update(AIMessage).where(AIMessage.role == "user", AIMessage.in_flight.is_(True))
                    .values(status="interrupted", in_flight=False))
    session.commit()


def save_operation_execution(session: Session, proposal_id: str, execution: dict) -> None:
    proposal = session.get(AIProposal, proposal_id)
    if proposal is None or proposal.kind != "operation" or proposal.status != "confirmed":
        raise ValueError("运维执行记录不存在")
    # JSON 列通过整体替换记录深层变化，避免原地更新未落库。
    proposal.execution = deepcopy(execution)
    session.commit()


def interrupted_execution(value: dict) -> dict:
    execution = deepcopy(value)
    uncertain = False
    for host in execution["hosts"]:
        for step in host["steps"]:
            if step["status"] == "running":
                step["status"], step["error_code"] = "unknown", "server_restarted"
            elif step["status"] == "queued":
                step["status"], step["error_code"] = "skipped", "not_executed"
        if any(step["status"] == "unknown" for step in host["steps"]):
            host["status"], host["error_code"] = "unknown", "server_restarted"
            uncertain = True
        elif host["steps"] and all(step["status"] == "succeeded" for step in host["steps"]):
            host["status"], host["error_code"] = "succeeded", None
        elif host["status"] in ("queued", "running"):
            # 已完成步骤的事实不能被整机“未执行”汇总覆盖。
            host["status"] = "failed" if any(step["status"] != "skipped" for step in host["steps"]) else "skipped"
            host["error_code"] = "server_restarted"
    if execution["hosts"] and all(host["status"] == "succeeded" for host in execution["hosts"]):
        execution["status"], execution["error_code"] = "succeeded", None
    else:
        execution["status"] = "unknown" if uncertain else "interrupted"
        execution["error_code"] = "server_restarted"
    return execution


def interrupt_operations(session: Session) -> None:
    for proposal in session.scalars(select(AIProposal).where(
            AIProposal.kind == "operation", AIProposal.status == "confirmed")):
        if proposal.execution and proposal.execution["status"] in ("queued", "running"):
            proposal.execution = interrupted_execution(proposal.execution)
    for entry in session.scalars(select(AIToolHistory).where(AIToolHistory.name == "readonly_execution")):
        execution = entry.result.get("execution")
        if execution and execution["status"] in ("queued", "running"):
            entry.result = {**entry.result, "execution": interrupted_execution(execution)}
    session.commit()
