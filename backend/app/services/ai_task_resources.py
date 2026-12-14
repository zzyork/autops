"""Root-task resource arithmetic and process-local active interval clocks."""

from dataclasses import dataclass

from ..schemas.ai import AgentTaskUsage
from .ai_provider import TokenUsage


class ResourcePaused(Exception):
    """The resource decision was persisted; no new work may be dispatched."""


@dataclass(frozen=True)
class ActiveClock:
    sampled_ns: int
    work_ids: frozenset[str] = frozenset()
    remainder_ns: int = 0

    def sample(self, now_ns: int, *, start: str | None = None,
               end: str | None = None, close: bool = False) -> tuple["ActiveClock", int]:
        elapsed = self.remainder_ns
        if self.work_ids:
            elapsed += now_ns - self.sampled_ns
        milliseconds, remainder = divmod(elapsed, 1_000_000)
        work_ids = set(self.work_ids)
        if start is not None:
            work_ids.add(start)
        if end is not None:
            work_ids.discard(end)
        if close:
            work_ids.clear()
        return ActiveClock(now_ns, frozenset(work_ids), remainder), milliseconds


def blocking_reasons(limits: dict, usage: AgentTaskUsage) -> list[str]:
    reasons = []
    seconds = limits["max_active_seconds"]
    if seconds is not None:
        if usage.known_active_milliseconds >= seconds * 1000:
            reasons.append("active_time_limit")
        if not usage.active_time_complete or usage.unknown_active_tail:
            reasons.append("active_time_unknown")
    tokens = limits["max_total_tokens"]
    if tokens is not None:
        if usage.known_total_tokens >= tokens:
            reasons.append("token_limit")
        if not usage.token_usage_complete or usage.unknown_usage_work_ids:
            reasons.append("token_usage_unknown")
    return reasons


def known_tokens(usage: dict) -> tuple[int, int, int]:
    """Return only known lower bounds; inclusive subcategories are never added twice."""
    inputs = usage.get("input_tokens")
    if inputs is None:
        inputs = sum(usage[key] for key in (
            "uncached_input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
            if usage.get(key) is not None)
    outputs = usage.get("output_tokens")
    if outputs is None:
        outputs = usage.get("reasoning_output_tokens")
    known_outputs = outputs if outputs is not None else 0
    total = usage.get("total_tokens")
    return inputs, known_outputs, total if total is not None else inputs + known_outputs


def merge_usage(previous: dict | None, incoming: TokenUsage | None) -> dict:
    """Merge cumulative usage; callers add only the change in known lower bounds."""
    result = TokenUsage().to_dict()
    if previous is not None:
        # Earlier persisted work rows only carried {"complete": false}.
        result.update({key: previous[key] for key in result if key in previous})
    if incoming is None:
        return result
    for key, value in incoming.to_dict().items():
        if key == "status" or value is None:
            continue
        if result[key] is not None:
            if value < result[key] or (result["status"] == "complete" and value != result[key]):
                raise ValueError("Conflicting model usage settlement")
        result[key] = value
    if result["status"] != "complete":
        if incoming.status == "complete":
            result["status"] = "complete"
        elif any(value is not None for key, value in result.items() if key != "status"):
            result["status"] = "partial"
    return result
