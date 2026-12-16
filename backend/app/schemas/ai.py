from datetime import datetime, timezone
from itertools import pairwise
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import (AwareDatetime, BaseModel, ConfigDict, Field, ModelWrapValidatorHandler,
                      StringConstraints, field_validator, model_validator)

from ..ai_models import AISession
from .inspections import CheckId


MIN_OUTPUT_TOKENS = 1024
MAX_OUTPUT_TOKENS = 65_535
DEFAULT_CHAT_MAX_TOKENS = 1024
DEFAULT_INSPECTION_REPORT_MAX_TOKENS = 32_768


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FeatureModels(Input):
    chat_connection_id: int | None = Field(gt=0, strict=True)
    inspection_report_connection_id: int | None = Field(gt=0, strict=True)
    chat_max_tokens: int = Field(default=DEFAULT_CHAT_MAX_TOKENS, ge=MIN_OUTPUT_TOKENS, le=MAX_OUTPUT_TOKENS, strict=True)
    inspection_report_max_tokens: int = Field(default=DEFAULT_INSPECTION_REPORT_MAX_TOKENS,
                                            ge=MIN_OUTPUT_TOKENS, le=MAX_OUTPUT_TOKENS, strict=True)


class ConnectionInput(Input):
    name: str = Field(min_length=1, max_length=100)
    protocol: Literal["openai_compatible", "anthropic"]
    base_url: str = Field(max_length=2048)
    model: str = Field(min_length=1, max_length=200)
    include_stream_usage: bool = Field(default=False, strict=True)
    api_key: str | None = Field(default=None, max_length=4096)
    is_default: bool = False
    is_backup: bool = False

    @model_validator(mode="after")
    def distinct_roles(self) -> "ConnectionInput":
        if self.is_default and self.is_backup:
            raise ValueError("同一连接不能同时作为主模型和备用模型")
        return self

    @field_validator("name", "model")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("不能为空")
        return value.strip()

    @field_validator("base_url")
    @classmethod
    def valid_url(cls, value: str) -> str:
        try:
            if any(ord(char) <= 32 or ord(char) == 127 for char in value):
                raise ValueError("服务地址无效")
            url = urlsplit(value)
            valid = (url.scheme in ("http", "https") and bool(url.hostname) and url.username is None
                     and url.password is None and not url.query and not url.fragment
                     and (url.port is None or 1 <= url.port <= 65535))
        except ValueError:
            valid = False
        if not valid:
            raise ValueError("服务地址无效")
        return value.rstrip("/")


class ConnectionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    protocol: Literal["openai_compatible", "anthropic"]
    base_url: str
    model: str
    include_stream_usage: bool
    has_api_key: bool
    is_default: bool
    is_backup: bool
    chat_status: Literal["untested", "passed", "failed"]
    tool_status: Literal["untested", "passed", "failed"]


class MessageInput(Input):
    content: str = Field(min_length=1, max_length=8000)
    operation_id: UUID | None = None

    @field_validator("content")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("消息不能为空")
        return value.strip()


class RegenerateInput(MessageInput):
    expected_updated_at: AwareDatetime


class BranchInput(Input):
    include_message: bool = Field(default=True, strict=True)


class DecisionInput(Input):
    approve: bool
    operation_id: UUID | None = None
    ssh_failed_host_ids: list[Annotated[int, Field(strict=True, gt=0)]] = Field(default_factory=list, max_length=32)


class OperationRegistration(BaseModel):
    operation_id: UUID


class SessionActivity(BaseModel):
    running: bool
    stopping: bool


class RenameSession(Input):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class PinSession(Input):
    pinned: bool = Field(strict=True)


class ArchiveSession(Input):
    archived: bool = Field(strict=True)


class LegacySessionSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    title: str
    connection_id: int
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at")
    @classmethod
    def utc(cls, value: datetime | None) -> datetime | None:
        return value.replace(tzinfo=timezone.utc) if value is not None and value.tzinfo is None else value


class Summary(LegacySessionSummary):
    pinned_at: datetime | None
    archived_at: datetime | None

    @field_validator("pinned_at", "archived_at")
    @classmethod
    def management_utc(cls, value: datetime | None) -> datetime | None:
        return cls.utc(value)


class Message(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    role: Literal["user", "assistant"]
    content: str
    created_at: datetime
    status: Literal["completed", "failed", "interrupted"]
    inspection_download_task_id: str | None = None

    @field_validator("id", mode="before")
    @classmethod
    def stringify_id(cls, value: int) -> str:
        return str(value)


class HostSnapshot(BaseModel):
    id: int
    version: int
    name: str
    address: str
    asset_snapshot: str | None = Field(default=None, exclude=True)


class OperationCommand(Input):
    name: str = Field(min_length=1, max_length=100)
    command: str = Field(min_length=1, max_length=8192)
    timeout_seconds: int = Field(default=30, gt=0, le=600, strict=True)

    @field_validator("name", "command")
    @classmethod
    def valid_text(cls, value: str) -> str:
        if not value.strip() or any(not char.isprintable() and char not in "\n\t" for char in value):
            raise ValueError("名称和命令须填写且不能含控制字符")
        return value


class OperationInput(Input):
    name: str = Field(min_length=1, max_length=100)
    host_ids: list[Annotated[int, Field(gt=0, strict=True)]] = Field(min_length=1, max_length=8)
    commands: list[OperationCommand] = Field(min_length=1, max_length=10)

    @model_validator(mode="after")
    def valid_plan(self) -> "OperationInput":
        if not self.name.strip() or len(set(self.host_ids)) != len(self.host_ids):
            raise ValueError("计划名称须填写且主机不能重复")
        return self


OperationResultStatus = Literal["queued", "running", "succeeded", "failed", "unknown", "skipped"]


class OperationStepResult(BaseModel):
    name: str
    status: OperationResultStatus = "queued"
    exit_status: int | None = None
    error_code: str | None = None
    stdout: str = ""
    stderr: str = ""


class OperationHostResult(BaseModel):
    id: int
    name: str
    address: str
    status: OperationResultStatus = "queued"
    error_code: str | None = None
    steps: list[OperationStepResult]


class OperationExecution(BaseModel):
    status: Literal["queued", "running", "succeeded", "failed", "unknown", "interrupted"] = "queued"
    error_code: str | None = None
    hosts: list[OperationHostResult]


class InspectionTaskLink(BaseModel):
    task_id: str
    name: str
    message_id: str


class Proposal(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    kind: Literal["inspection", "operation"]
    name: str
    hosts: list[HostSnapshot]
    checks: list[CheckId]
    status: Literal["pending", "confirmed", "cancelled"]
    task_id: str | None
    commands: list[OperationCommand]
    execution: OperationExecution | None


class Detail(Summary):
    messages: list[Message]
    proposals: list[Proposal]
    proposal_message_ids: dict[str, str]
    inspection_tasks: list[InspectionTaskLink] = Field(default_factory=list)

    @model_validator(mode="wrap")
    @classmethod
    def attach_inspection_downloads(cls, value: object, handler: ModelWrapValidatorHandler["Detail"]) -> "Detail":
        detail = handler(value)
        if not isinstance(value, AISession):
            return detail
        downloads: dict[str, set[str]] = {}
        for entry in value.tool_history:
            # Agent 完成时才将本次工具结果转入对话历史，未提交的工作记录不属于回复。
            if entry.agent_task_id is not None or entry.name != "download_inspection" or "error" in entry.result:
                continue
            task_id = entry.result.get("task_id")
            if isinstance(task_id, str) and task_id:
                downloads.setdefault(str(entry.message_id), set()).add(task_id)
        if not downloads:
            return detail
        # 分支不继承计划，任务删除后关联失效；不能据此替原本有歧义的回复选定任务。
        linked = {plan.task_id for plan in detail.proposals
                  if plan.kind == "inspection" and plan.status == "confirmed" and plan.task_id is not None}
        for user, reply in pairwise(detail.messages):
            ids = downloads.get(user.id)
            if (ids and len(ids) == 1 and ids <= linked and user.role == "user" and reply.role == "assistant"
                    and user.status == reply.status == "completed"):
                reply.inspection_download_task_id, = ids
        return detail


AgentTaskStatus = Literal["queued", "running", "waiting_tasks", "waiting_input", "waiting_approval", "paused",
                          "cancelling", "completed", "failed", "cancelled", "interrupted"]
AgentTaskOutcome = Literal["pending", "achieved", "partial", "not_achieved", "undetermined", "rejected"]
AgentBlockingReason = Literal["active_time_limit", "token_limit", "token_usage_unknown", "active_time_unknown"]
AgentWorkStatus = Literal["prepared", "dispatched", "running", "completed", "failed", "cancelled", "unknown", "not_executed"]
AgentEventKind = Literal["task_state", "work_state", "coverage", "proposal_ready", "input_required",
                         "resource_change", "answer_committed"]


class AgentResourceLimits(Input):
    max_active_seconds: int | None = Field(gt=0, le=2_147_483_647, strict=True)
    max_total_tokens: int | None = Field(gt=0, le=9_007_199_254_740_991, strict=True)


class AgentTaskInput(Input):
    request_id: UUID
    mode: Literal["send", "regenerate"]
    content: str = Field(min_length=1, max_length=8000)
    message_id: int | None = Field(default=None, gt=0, le=2**63 - 1, strict=True)
    expected_updated_at: AwareDatetime | None = None
    resource_limits: AgentResourceLimits = Field(default_factory=lambda: AgentResourceLimits(
        max_active_seconds=None, max_total_tokens=None))

    @field_validator("content")
    @classmethod
    def nonblank(cls, value: str) -> str:
        return MessageInput.nonblank(value)

    @model_validator(mode="after")
    def history_boundary(self) -> "AgentTaskInput":
        if self.mode == "regenerate":
            if self.message_id is None or self.expected_updated_at is None:
                raise ValueError("重新生成须指定原消息和会话时间")
        elif self.message_id is not None or self.expected_updated_at is not None:
            raise ValueError("发送新消息不能指定替换历史")
        return self

    @field_validator("expected_updated_at")
    @classmethod
    def utc_boundary(cls, value: datetime | None) -> datetime | None:
        return value.astimezone(timezone.utc) if value is not None else None


class AgentTaskUsage(Input):
    model_requests: int = Field(default=0, ge=0, strict=True)
    known_input_tokens: int = Field(default=0, ge=0, strict=True)
    known_output_tokens: int = Field(default=0, ge=0, strict=True)
    known_total_tokens: int = Field(default=0, ge=0, strict=True)
    token_usage_complete: bool = True
    unknown_usage_work_ids: list[UUID] = Field(default_factory=list)
    known_active_milliseconds: int = Field(default=0, ge=0, strict=True)
    active_time_complete: bool = True
    unknown_active_tail: bool = False


class AgentCheckpoint(Input):
    schema_version: Literal[1] = 1
    goal: str
    constraints: list[str] = Field(default_factory=list)
    work_summary: str = ""
    coverage: list[dict] = Field(default_factory=list)
    unresolved_work_ids: list[UUID] = Field(default_factory=list)
    waiting_kind: Literal["tasks", "input", "approval"] | None = None
    waiting_question: str | None = None
    waiting_missing: list[str] = Field(default_factory=list)
    finish_only: bool = False
    post_proposal: Literal["operation", "inspection"] | None = None
    report_generation_id: str | None = None


class AgentEventData(Input):
    status: AgentTaskStatus | None = None
    outcome: AgentTaskOutcome | None = None
    version: int | None = None
    work_status: AgentWorkStatus | None = None
    question: str | None = Field(default=None, max_length=2000)
    missing: list[str] = Field(default_factory=list)
    proposal_id: UUID | None = None
    reason: Literal["accepted", "stop_requested", "server_restarted", "dispatch_committed", "settled"] | None = None


class AgentTaskEvent(Input):
    agent_task_id: UUID
    seq: int
    kind: AgentEventKind
    work_id: UUID | None
    data: AgentEventData
    occurred_at: datetime


class AgentControlResult(Input):
    request_id: UUID
    action: Literal["inputs", "resume"]
    accepted_version: int


class AgentTaskSnapshot(Input):
    agent_task_id: UUID
    session_id: UUID
    request_id: UUID
    status: AgentTaskStatus
    outcome: AgentTaskOutcome
    version: int
    last_event_seq: int
    resource_limits: AgentResourceLimits
    usage: AgentTaskUsage
    blocking_reasons: list[AgentBlockingReason]
    in_flight_count: int
    allowed_actions: list[Literal["stop", "inputs", "resume", "decision"]]
    input_id: UUID | None
    input_question: str | None = None
    proposal_id: UUID | None
    answer_message_id: str | None
    control_result: AgentControlResult | None = None
    created_at: datetime
    updated_at: datetime


class AgentInputRequest(Input):
    request_id: UUID
    expected_version: int = Field(ge=1, strict=True)
    input_id: UUID
    content: str = Field(min_length=1, max_length=8000)

    @field_validator("content")
    @classmethod
    def nonblank(cls, value: str) -> str:
        return MessageInput.nonblank(value)


class AgentResumeRequest(Input):
    request_id: UUID
    expected_version: int = Field(ge=1, strict=True)
    resource_limits: AgentResourceLimits | None = None


class AgentFinishTask(Input):
    outcome: Literal["pending", "achieved", "partial", "not_achieved", "undetermined", "rejected"]
    evidence_refs: list[str] = Field(default_factory=list, max_length=100)
    unresolved: list[str] = Field(default_factory=list, max_length=100)


class AgentWorkSummary(Input):
    goal: str
    constraints: list[str]
    decisions: list[str]
    facts: list[dict]
    hypotheses: list[str]
    evidence_refs: list[str]
    coverage: list[dict]
    unresolved: list[str]
    next_actions: list[str]


class AgentAskUser(Input):
    question: str = Field(min_length=1, max_length=2000)
    missing: list[str] = Field(min_length=1, max_length=20)

    @field_validator("question")
    @classmethod
    def nonblank_question(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("问题不能为空")
        return value.strip()

    @field_validator("missing")
    @classmethod
    def nonblank_missing(cls, values: list[str]) -> list[str]:
        if any(not value.strip() for value in values):
            raise ValueError("缺失条件不能为空")
        return [value.strip() for value in values]
