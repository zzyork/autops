"""Agent 任务持久化；写方法仅暂存，调用方持有 BEGIN IMMEDIATE 并统一提交。"""

from datetime import datetime
from hashlib import sha256
import json
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from ..ai_models import (AGENT_TASK_ACTIVE, AGENT_TASK_TERMINAL, AGENT_WORK_IN_FLIGHT,
                         AIAgentEvent, AIAgentTask, AIAgentWork, AIMessage, AIProposal, AISession, AIToolHistory)
from ..models import utc_now
from ..schemas.ai import (AgentCheckpoint, AgentEventData, AgentEventKind, AgentTaskInput,
                          AgentTaskUsage)
from .pagination import fetch_rows


def submission_digest(data: AgentTaskInput) -> str:
    payload = data.model_dump(mode="json", exclude={"request_id"})
    if not data.attachments:
        payload.pop("attachments")  # 兼容已有纯文本请求的幂等摘要。
    return sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":")).encode("utf-8")).hexdigest()


def task(session: Session, task_id: str) -> AIAgentTask:
    record = session.scalar(select(AIAgentTask).join(AISession).where(AIAgentTask.id == task_id))
    if record is None:
        raise HTTPException(404, "任务不存在")
    return record


def submitted(session: Session, session_id: str, request_id: str, digest: str) -> AIAgentTask | None:
    record = session.scalar(select(AIAgentTask).where(
        AIAgentTask.session_id == session_id, AIAgentTask.request_id == request_id))
    if record is not None and record.request_digest != digest:
        raise HTTPException(409, "同一次提交的内容已变更")
    return record


def session_tasks(session: Session, session_id: str, page: int, page_size: int,
                  request_id: str | None = None) -> tuple[list[AIAgentTask], int]:
    query = select(AIAgentTask).where(AIAgentTask.session_id == session_id)
    if request_id is not None:
        query = query.where(AIAgentTask.request_id == request_id)
    return fetch_rows(session, query.order_by(AIAgentTask.created_at.desc(), AIAgentTask.id.desc()), page, page_size)


def occupied_sessions(session: Session, *, include_interrupted: bool = True) -> set[str]:
    states = (*AGENT_TASK_ACTIVE, "interrupted") if include_interrupted else AGENT_TASK_ACTIVE
    return set(session.scalars(select(AIAgentTask.session_id).where(AIAgentTask.status.in_(states))))


def ensure_session_idle(session: Session, session_id: str) -> None:
    if session.scalar(select(AIAgentTask.id).where(
            AIAgentTask.session_id == session_id, AIAgentTask.status.not_in(AGENT_TASK_TERMINAL)).limit(1)) is not None:
        raise HTTPException(409, "会话存在尚未结束的任务")


def in_flight_count(session: Session, task_id: str) -> int:
    return session.scalar(select(func.count()).select_from(AIAgentWork).where(
        AIAgentWork.agent_task_id == task_id, AIAgentWork.status.in_(AGENT_WORK_IN_FLIGHT)))


def append_event(session: Session, record: AIAgentTask, kind: AgentEventKind,
                 data: AgentEventData, work_id: str | None = None) -> None:
    record.last_event_seq += 1
    record.updated_at = utc_now()
    session.add(AIAgentEvent(agent_task_id=record.id, seq=record.last_event_seq, kind=kind,
                             work_id=work_id, data=data.model_dump(mode="json", exclude_none=True)))


def change_state(session: Session, record: AIAgentTask, status: str, *, reason: str) -> None:
    if record.status in AGENT_TASK_TERMINAL:
        raise HTTPException(409, "任务已结束")
    record.status = status
    record.version += 1
    append_event(session, record, "task_state", AgentEventData(
        status=status, outcome=record.outcome, version=record.version, reason=reason))


def stage_task(session: Session, conversation: AISession, data: AgentTaskInput,
               message: AIMessage, history_updated_at: datetime, max_output_tokens: int) -> AIAgentTask:
    record = AIAgentTask(
        id=str(uuid4()), session_id=conversation.id, request_id=str(data.request_id),
        request_digest=submission_digest(data), mode=data.mode, goal=data.content,
        trigger_message_id=message.id, history_updated_at=history_updated_at,
        connection_id=conversation.connection_id, connection_version=conversation.connection_version,
        max_output_tokens=max_output_tokens, status="queued", outcome="pending", version=1,
        run_id=str(uuid4()), resource_limits=data.resource_limits.model_dump(mode="json"),
        usage=AgentTaskUsage().model_dump(mode="json"), blocking_reasons=[],
        checkpoint=AgentCheckpoint(goal=data.content).model_dump(mode="json"), inputs=[], last_event_seq=0)
    session.add(record)
    session.flush([record])
    append_event(session, record, "task_state", AgentEventData(
        status="queued", outcome="pending", version=1, reason="accepted"))
    session.flush()
    return record


def claim(session: Session, record: AIAgentTask, generation: str, expected_version: int) -> None:
    result = session.execute(update(AIAgentTask).where(
        AIAgentTask.id == record.id, AIAgentTask.status == "queued",
        AIAgentTask.version == expected_version, AIAgentTask.owner_generation.is_(None)
    ).values(status="running", owner_generation=generation, version=expected_version + 1))
    if result.rowcount != 1:
        raise HTTPException(409, "任务状态已变更")
    session.refresh(record)
    append_event(session, record, "task_state", AgentEventData(
        status="running", outcome=record.outcome, version=record.version))


def dispatch(session: Session, record: AIAgentTask, work: AIAgentWork,
             generation: str, run_id: str, expected_version: int) -> None:
    """核对持久派发资格；调用方还须核对资源、权限及执行器名额，提交后才可发出请求。"""
    result = session.execute(update(AIAgentTask).where(
        AIAgentTask.id == record.id, AIAgentTask.status == "running",
        AIAgentTask.version == expected_version, AIAgentTask.run_id == run_id,
        AIAgentTask.owner_generation == generation
    ).values(updated_at=utc_now()))
    if result.rowcount != 1:
        raise HTTPException(409, "任务状态已变更")
    result = session.execute(update(AIAgentWork).where(
        AIAgentWork.id == work.id, AIAgentWork.agent_task_id == record.id,
        AIAgentWork.run_id == run_id, AIAgentWork.status == "prepared"
    ).values(status="dispatched", started_at=utc_now()))
    if result.rowcount != 1:
        raise HTTPException(409, "工作项已派发或失效")
    append_event(session, record, "work_state", AgentEventData(
        work_status="dispatched", reason="dispatch_committed"), work.id)


def prepare_work(session: Session, record: AIAgentTask, work: AIAgentWork,
                 generation: str, run_id: str, expected_version: int) -> None:
    if (record.status != "running" or record.owner_generation != generation
            or record.run_id != run_id or record.version != expected_version):
        raise HTTPException(409, "任务状态已变更")
    session.add(work)
    session.flush([work])
    append_event(session, record, "work_state", AgentEventData(work_status="prepared"), work.id)


def finish_pending_message(session: Session, record: AIAgentTask) -> None:
    # 重新生成失败不改写原消息；首次发送只结束该任务自己的未完成起点。
    if record.mode == "send" and record.trigger_message_id is not None:
        session.execute(update(AIMessage).where(
            AIMessage.id == record.trigger_message_id, AIMessage.session_id == record.session_id,
            AIMessage.in_flight.is_(True)).values(status="interrupted", in_flight=False))


def cancel_session(session: Session, session_id: str) -> None:
    record = session.scalar(select(AIAgentTask).where(
        AIAgentTask.session_id == session_id, AIAgentTask.status.not_in(AGENT_TASK_TERMINAL)))
    if record is None or record.status == "cancelling":
        return
    for work in session.scalars(select(AIAgentWork).where(
            AIAgentWork.agent_task_id == record.id, AIAgentWork.status == "prepared")):
        work.status, work.finished_at = "not_executed", utc_now()
        append_event(session, record, "work_state", AgentEventData(work_status="not_executed"), work.id)
    status = "cancelling" if in_flight_count(session, record.id) else "cancelled"
    change_state(session, record, status, reason="stop_requested")
    if status == "cancelled":
        record.owner_generation = None
        finish_pending_message(session, record)


def finish_cancelled(session: Session, record: AIAgentTask, generation: str) -> None:
    if record.status not in ("cancelling", "running") or record.owner_generation != generation:
        return
    if in_flight_count(session, record.id):
        return
    for work in session.scalars(select(AIAgentWork).where(
            AIAgentWork.agent_task_id == record.id, AIAgentWork.status == "prepared")):
        work.status, work.finished_at = "not_executed", utc_now()
        append_event(session, record, "work_state", AgentEventData(work_status="not_executed"), work.id)
    record.owner_generation = None
    change_state(session, record, "cancelled", reason="stop_requested")
    finish_pending_message(session, record)


def task_for_proposal(session: Session, proposal_id: str) -> AIAgentTask | None:
    return session.scalar(select(AIAgentTask).where(AIAgentTask.proposal_id == proposal_id))


def append_control(session: Session, record: AIAgentTask, action: str, request_id: str,
                    digest: str, run_id: str, status: str = "completed") -> AIAgentWork:
    work = AIAgentWork(id=str(uuid4()), agent_task_id=record.id, run_id=run_id,
                       kind="control", action=action, request_id=request_id, input_digest=digest,
                       status=status, result_refs={})
    session.add(work)
    session.flush([work])
    return work


def control_submitted(session: Session, task_id: str, action: str, request_id: str,
                      digest: str) -> AIAgentWork | None:
    work = control_result(session, task_id, action, request_id)
    if work is not None and work.input_digest != digest:
        raise HTTPException(409, "同一次控制提交的内容已变更")
    return work


def persist_control_result(session: Session, record: AIAgentTask, work: AIAgentWork,
                           status: str, *, reason: str = "settled") -> None:
    work.status, work.finished_at = "completed", utc_now()
    work.result_refs = {**work.result_refs, "accepted_version": record.version, "status": status}
    append_event(session, record, "work_state", AgentEventData(work_status="completed", reason=reason), work.id)


def stage_tool_result(session: Session, record: AIAgentTask, work: AIAgentWork, generation: str,
                      call: dict, result: dict, *, proposal: dict | None = None) -> str | None:
    current = session.scalar(select(AIAgentTask).where(AIAgentTask.id == record.id))
    if (current is None or current.run_id != work.run_id or current.owner_generation != generation
            or current.status not in ("running", "cancelling")):
        raise HTTPException(409, "任务执行段已失效")
    if proposal is not None:
        previous = session.get(AIProposal, current.proposal_id) if current.proposal_id else None
        if previous is not None and previous.status != "confirmed":
            raise HTTPException(409, "任务已有待处理计划")
        session.add(AIProposal(session_id=current.session_id, **proposal))
        session.flush()
        current.proposal_id = proposal["id"]
    session.add(AIToolHistory(
        session_id=current.session_id, message_id=current.trigger_message_id,
        agent_task_id=current.id, call_id=call["id"], round_index=call["round_index"],
        call_index=call["call_index"], assistant_text="", name=call["name"],
        arguments=call["arguments"], result=result))
    work.status = "not_executed" if work.status == "prepared" else "completed"
    work.finished_at = utc_now()
    work.result_refs = result_refs(call["name"], result)
    append_event(session, current, "work_state", AgentEventData(work_status=work.status), work.id)
    if proposal is not None:
        append_event(session, current, "proposal_ready", AgentEventData(proposal_id=proposal["id"]))
    return proposal["id"] if proposal is not None else None


def result_refs(name: str, result: dict) -> dict:
    if name in ("prepare_inspection", "prepare_operation"):
        proposal = result.get("proposal")
        return {"proposal_id": proposal["id"]} if isinstance(proposal, dict) else {}
    if name == "execute_readonly":
        return {key: result[key] for key in ("record_id", "status", "remaining") if key in result}
    if name == "read_readonly":
        return {key: result[key] for key in ("record_id", "offset", "end_offset", "remaining") if key in result}
    if name == "read_inspection":
        return {key: result[key] for key in ("task", "scope", "version", "offset", "end_offset", "remaining") if key in result}
    if name == "read_operation":
        return {key: result[key] for key in ("proposal_id", "offset", "end_offset", "remaining") if key in result}
    return {}


def interrupt_unfinished(session: Session) -> None:
    for record in session.scalars(select(AIAgentTask).where(AIAgentTask.status.in_(AGENT_TASK_ACTIVE))):
        usage = AgentTaskUsage.model_validate(record.usage)
        if record.active_interval_open:
            usage.active_time_complete = False
            usage.unknown_active_tail = True
        for work in session.scalars(select(AIAgentWork).where(
                AIAgentWork.agent_task_id == record.id,
                AIAgentWork.status.in_(("prepared", *AGENT_WORK_IN_FLIGHT)))):
            dispatched = work.status in AGENT_WORK_IN_FLIGHT
            work.status = "unknown" if dispatched else "not_executed"
            work.finished_at = utc_now()
            if dispatched and work.kind == "model":
                usage.token_usage_complete = False
                usage.unknown_usage_work_ids.append(UUID(work.id))
            append_event(session, record, "work_state", AgentEventData(
                work_status=work.status, reason="server_restarted"), work.id)
        record.usage = usage.model_dump(mode="json")
        record.active_interval_open = False
        record.owner_generation = None
        change_state(session, record, "interrupted", reason="server_restarted")
        finish_pending_message(session, record)


def events(session: Session, task_id: str, after_seq: int, *, limit: int = 100) -> list[AIAgentEvent]:
    return list(session.scalars(select(AIAgentEvent).where(
        AIAgentEvent.agent_task_id == task_id, AIAgentEvent.seq > after_seq
    ).order_by(AIAgentEvent.seq).limit(limit)))


def control_result(session: Session, task_id: str, action: str, request_id: str) -> AIAgentWork | None:
    return session.scalar(select(AIAgentWork).where(
        AIAgentWork.agent_task_id == task_id, AIAgentWork.kind == "control",
        AIAgentWork.action == action, AIAgentWork.request_id == request_id))
