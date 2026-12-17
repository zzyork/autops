from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, Index, JSON, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .models import Base, utc_now


class AIConnection(Base):
    __tablename__ = "ai_connections"
    __table_args__ = (
        CheckConstraint("NOT (is_default = 1 AND is_backup = 1)", name="ck_ai_connections_distinct_roles"),
        Index("uq_ai_connections_primary", "is_default", unique=True, sqlite_where=text("is_default = 1")),
        Index("uq_ai_connections_backup", "is_backup", unique=True, sqlite_where=text("is_backup = 1")),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    protocol: Mapped[str] = mapped_column(String(20))
    base_url: Mapped[str] = mapped_column(String(2048))
    model: Mapped[str] = mapped_column(String(200))
    include_stream_usage: Mapped[bool] = mapped_column(default=False)
    api_key_encrypted: Mapped[str | None]
    is_default: Mapped[bool] = mapped_column(default=False)
    is_backup: Mapped[bool] = mapped_column(default=False)
    chat_status: Mapped[str] = mapped_column(default="untested")
    tool_status: Mapped[str] = mapped_column(default="untested")
    config_version: Mapped[int] = mapped_column(default=1)
    version: Mapped[int] = mapped_column(default=1)
    __mapper_args__ = {"version_id_col": version}

    @property
    def has_api_key(self) -> bool:
        return self.api_key_encrypted is not None


class AISession(Base):
    __tablename__ = "ai_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    title: Mapped[str] = mapped_column(String(100))
    title_manual: Mapped[bool] = mapped_column(default=False, server_default=text("0"))
    pinned_at: Mapped[datetime | None]
    archived_at: Mapped[datetime | None]
    connection_id: Mapped[int] = mapped_column(ForeignKey("ai_connections.id", ondelete="RESTRICT"))
    connection_version: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(default=utc_now)
    messages: Mapped[list["AIMessage"]] = relationship(cascade="all, delete-orphan", order_by="AIMessage.id")
    proposals: Mapped[list["AIProposal"]] = relationship(cascade="all, delete-orphan", order_by="AIProposal.id")
    tool_history: Mapped[list["AIToolHistory"]] = relationship(cascade="all, delete-orphan", order_by="AIToolHistory.id")

    agent_sends: Mapped[list["AIAgentTask"]] = relationship(
        viewonly=True, primaryjoin="and_(AISession.id == AIAgentTask.session_id, AIAgentTask.mode == 'send')")

    unfinished_regenerations: Mapped[list["AIAgentTask"]] = relationship(
        viewonly=True, primaryjoin="and_(AISession.id == AIAgentTask.session_id, AIAgentTask.mode == 'regenerate', "
                                  "AIAgentTask.status.in_(('cancelled', 'failed')))", order_by="AIAgentTask.created_at")

    @property
    def inspection_tasks(self) -> list[dict[str, str]]:
        return [{"task_id": entry.result["task_id"], "name": entry.arguments["name"],
                 "message_id": str(entry.message_id)}
                for entry in self.tool_history if entry.name == "readonly_inspection"
                and isinstance(entry.result.get("task_id"), str)
                and isinstance(entry.arguments.get("name"), str)]

    @property
    def proposal_message_ids(self) -> dict[str, str]:
        """Locate plan cards in surviving turns while retaining confirmed task links."""
        proposal_ids = {proposal.id for proposal in self.proposals}
        message_ids: dict[str, str] = {}
        for entry in self.tool_history:
            if entry.agent_task_id is not None or entry.name not in ("prepare_inspection", "prepare_operation"):
                continue
            proposal = entry.result.get("proposal")
            if (isinstance(proposal, dict) and isinstance(proposal.get("id"), str)
                    and proposal["id"] in proposal_ids):
                message_ids[proposal["id"]] = str(entry.message_id)
        return message_ids


class AIMessage(Base):
    __tablename__ = "ai_messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("ai_sessions.id", ondelete="CASCADE"))
    role: Mapped[str] = mapped_column(String(12))
    content: Mapped[str]
    status: Mapped[str] = mapped_column(default="completed")
    in_flight: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
    attachments: Mapped[list["AIMessageAttachment"]] = relationship(
        cascade="all, delete-orphan", order_by="AIMessageAttachment.id", lazy="selectin")


class AIMessageAttachment(Base):
    __tablename__ = "ai_message_attachments"

    id: Mapped[int] = mapped_column(primary_key=True)
    message_id: Mapped[int] = mapped_column(ForeignKey("ai_messages.id", ondelete="CASCADE"), index=True)
    name: Mapped[str]
    size: Mapped[int]
    media_type: Mapped[str]
    encrypted: Mapped[bytes] = mapped_column(deferred=True)


class AIProposal(Base):
    __tablename__ = "ai_proposals"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("ai_sessions.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(20), default="inspection", server_default="inspection")
    name: Mapped[str] = mapped_column(String(100))
    hosts: Mapped[list] = mapped_column(JSON)
    checks: Mapped[list] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(default="pending")
    task_id: Mapped[str | None] = mapped_column(ForeignKey("inspection_tasks.id", ondelete="SET NULL"))
    commands: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")
    execution: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))


class AIToolHistory(Base):
    __tablename__ = "ai_tool_history"

    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("ai_sessions.id", ondelete="CASCADE"))
    message_id: Mapped[int] = mapped_column(ForeignKey("ai_messages.id", ondelete="CASCADE"))
    agent_task_id: Mapped[str | None] = mapped_column(ForeignKey("ai_agent_tasks.id", ondelete="CASCADE"))
    call_id: Mapped[str] = mapped_column(String(200))
    round_index: Mapped[int] = mapped_column(default=0)
    call_index: Mapped[int] = mapped_column(default=0)
    assistant_text: Mapped[str] = mapped_column(default="")
    name: Mapped[str] = mapped_column(String(80))
    arguments: Mapped[dict] = mapped_column(JSON)
    result: Mapped[dict] = mapped_column(JSON)


AGENT_TASK_TERMINAL = ("completed", "failed", "cancelled")
AGENT_TASK_ACTIVE = ("queued", "running", "waiting_tasks", "waiting_input", "waiting_approval", "paused", "cancelling")
AGENT_WORK_IN_FLIGHT = ("dispatched", "running")


class AIAgentTask(Base):
    __tablename__ = "ai_agent_tasks"
    __table_args__ = (
        UniqueConstraint("session_id", "request_id", name="uq_ai_agent_task_request"),
        Index("uq_ai_agent_task_session", "session_id", unique=True,
              sqlite_where=text("status NOT IN ('completed', 'failed', 'cancelled')")),
        Index("ix_ai_agent_tasks_created", "session_id", "created_at", "id"),
        CheckConstraint("version > 0 AND last_event_seq >= 0", name="ck_ai_agent_task_version"),
        CheckConstraint("status IN ('queued', 'running', 'waiting_tasks', 'waiting_input', 'waiting_approval', "
                        "'paused', 'cancelling', 'completed', 'failed', 'cancelled', 'interrupted')",
                        name="ck_ai_agent_task_status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("ai_sessions.id", ondelete="CASCADE"))
    request_id: Mapped[str] = mapped_column(String(36))
    request_digest: Mapped[str] = mapped_column(String(64))
    mode: Mapped[str] = mapped_column(String(12))
    goal: Mapped[str]
    trigger_message_id: Mapped[int | None] = mapped_column(ForeignKey("ai_messages.id", ondelete="SET NULL"))
    answer_message_id: Mapped[int | None] = mapped_column(ForeignKey("ai_messages.id", ondelete="SET NULL"))
    history_updated_at: Mapped[datetime]
    connection_id: Mapped[int] = mapped_column(ForeignKey("ai_connections.id", ondelete="RESTRICT"))
    connection_version: Mapped[int]
    max_output_tokens: Mapped[int]
    status: Mapped[str] = mapped_column(String(24))
    outcome: Mapped[str] = mapped_column(String(24), default="pending")
    version: Mapped[int] = mapped_column(default=1)
    run_id: Mapped[str] = mapped_column(String(36))
    owner_generation: Mapped[str | None] = mapped_column(String(36))
    resource_limits: Mapped[dict] = mapped_column(JSON)
    usage: Mapped[dict] = mapped_column(JSON)
    blocking_reasons: Mapped[list] = mapped_column(JSON, default=list)
    checkpoint: Mapped[dict] = mapped_column(JSON)
    inputs: Mapped[list] = mapped_column(JSON, default=list)
    input_id: Mapped[str | None] = mapped_column(String(36))
    proposal_id: Mapped[str | None] = mapped_column(ForeignKey("ai_proposals.id", ondelete="SET NULL"))
    active_interval_open: Mapped[bool] = mapped_column(default=False)
    last_sample_at: Mapped[datetime | None]
    last_event_seq: Mapped[int] = mapped_column(BigInteger, default=0)
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(default=utc_now)


class AIAgentWork(Base):
    __tablename__ = "ai_agent_work"
    __table_args__ = (
        UniqueConstraint("agent_task_id", "action", "request_id", name="uq_ai_agent_control_request"),
        Index("ix_ai_agent_work_task_state", "agent_task_id", "status"),
        CheckConstraint("kind IN ('model', 'tool', 'analysis', 'control')", name="ck_ai_agent_work_kind"),
        CheckConstraint("status IN ('prepared', 'dispatched', 'running', 'completed', 'failed', "
                        "'cancelled', 'unknown', 'not_executed')", name="ck_ai_agent_work_status"),
        CheckConstraint("(kind = 'control' AND request_id IS NOT NULL AND action IN ('inputs', 'resume')) OR "
                        "(kind != 'control' AND request_id IS NULL)", name="ck_ai_agent_work_request"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    agent_task_id: Mapped[str] = mapped_column(ForeignKey("ai_agent_tasks.id", ondelete="CASCADE"))
    run_id: Mapped[str] = mapped_column(String(36))
    parent_work_id: Mapped[str | None] = mapped_column(ForeignKey("ai_agent_work.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(12))
    action: Mapped[str] = mapped_column(String(80))
    request_id: Mapped[str | None] = mapped_column(String(36))
    input_digest: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(24))
    result_refs: Mapped[dict] = mapped_column(JSON, default=dict)
    usage: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]


class AIAgentEvent(Base):
    __tablename__ = "ai_agent_events"

    agent_task_id: Mapped[str] = mapped_column(ForeignKey("ai_agent_tasks.id", ondelete="CASCADE"), primary_key=True)
    seq: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    kind: Mapped[str] = mapped_column(String(24))
    work_id: Mapped[str | None] = mapped_column(ForeignKey("ai_agent_work.id", ondelete="SET NULL"))
    data: Mapped[dict] = mapped_column(JSON)
    occurred_at: Mapped[datetime] = mapped_column(default=utc_now)
