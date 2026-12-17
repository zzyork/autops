import json
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, replace
from typing import Literal

import httpx

from ..schemas.ai import DEFAULT_CHAT_MAX_TOKENS, MAX_OUTPUT_TOKENS, MIN_OUTPUT_TOKENS


MAX_RESPONSE = 256_000
MAX_TEXT = 16_000
MAX_RESPONSE_BUDGET = 16 * 1024 * 1024
MAX_TEXT_BUDGET = 262_144
MAX_CALLS = 4
MAX_CONTEXT = 128_000
MAX_CONTEXT_BUDGET = 1_000_000
MAX_TOTAL_SECONDS = 300
DEFAULT_READ_TIMEOUT_SECONDS = 20
MAX_READ_TIMEOUT_SECONDS = 60


@dataclass(frozen=True)
class TokenUsage:
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    uncached_input_tokens: int | None = None
    cache_creation_input_tokens: int | None = None
    cache_read_input_tokens: int | None = None
    reasoning_output_tokens: int | None = None
    status: Literal["complete", "partial", "unknown"] = "unknown"

    def to_dict(self) -> dict:
        return asdict(self)


class ProviderError(Exception):
    def __init__(self, message: str, *, usage: TokenUsage | None = None) -> None:
        super().__init__(message)
        self.usage = usage if usage is not None else TokenUsage()


@dataclass
class Reply:
    text: str
    calls: list[dict]
    continuation: dict | None = None
    usage: TokenUsage = field(default_factory=TokenUsage)
    finish_reason: str | None = None


def _token_count(value: object, *, nullable: bool = False) -> int | None:
    if value is None and nullable:
        return None
    if type(value) is not int or value < 0:
        raise ProviderError("模型用量统计格式无效")
    return value


def _validate_usage(candidate: TokenUsage, previous: TokenUsage) -> TokenUsage:
    for key, value in candidate.to_dict().items():
        if key == "status":
            continue
        if value is not None and value < 0:
            raise ProviderError("模型用量统计格式无效", usage=previous)
        old = getattr(previous, key)
        if old is not None and (value is None or value < old
                                or previous.status == "complete" and value != old):
            raise ProviderError("模型用量统计格式无效", usage=previous)
    input_tokens, output_tokens, total_tokens = candidate.input_tokens, candidate.output_tokens, candidate.total_tokens
    inputs = (candidate.uncached_input_tokens, candidate.cache_creation_input_tokens,
              candidate.cache_read_input_tokens)
    known_inputs = sum(value for value in inputs if value is not None)
    if input_tokens is not None and known_inputs > input_tokens:
        raise ProviderError("模型用量统计格式无效", usage=previous)
    if (candidate.reasoning_output_tokens is not None and output_tokens is not None
            and candidate.reasoning_output_tokens > output_tokens):
        raise ProviderError("模型用量统计格式无效", usage=previous)
    if total_tokens is not None:
        known_inputs = input_tokens if input_tokens is not None else known_inputs
        known_outputs = output_tokens if output_tokens is not None else candidate.reasoning_output_tokens
        if (total_tokens < known_inputs + (known_outputs if known_outputs is not None else 0)
                or input_tokens is not None and output_tokens is not None
                and total_tokens != input_tokens + output_tokens):
            raise ProviderError("模型用量统计格式无效", usage=previous)
    return candidate


def _openai_usage(raw: object, previous: TokenUsage, *, final: bool) -> TokenUsage:
    try:
        if not isinstance(raw, dict):
            raise ProviderError("模型用量统计格式无效")
        counts = {target: _token_count(raw.get(source), nullable=True)
                  for source, target in (("prompt_tokens", "input_tokens"),
                                         ("completion_tokens", "output_tokens"),
                                         ("total_tokens", "total_tokens"))}
        complete = final and all(value is not None for value in counts.values())
        for source, key, target in (("prompt_tokens_details", "cached_tokens", "cache_read_input_tokens"),
                                    ("completion_tokens_details", "reasoning_tokens", "reasoning_output_tokens")):
            details = raw.get(source)
            if details is not None and not isinstance(details, dict):
                raise ProviderError("模型用量统计格式无效")
            counts[target] = _token_count(details.get(key), nullable=True) if details is not None else None
        updates = {key: value for key, value in counts.items() if value is not None}
        candidate = replace(previous, **updates)
        if candidate.input_tokens is not None and candidate.cache_read_input_tokens is not None:
            candidate = replace(candidate, uncached_input_tokens=candidate.input_tokens - candidate.cache_read_input_tokens)
        status = previous.status
        if complete:
            status = "complete"
        elif updates and status != "complete":
            status = "partial"
        return _validate_usage(replace(candidate, status=status), previous)
    except ProviderError as exc:
        exc.usage = previous
        raise


def _anthropic_usage(raw: object, previous: TokenUsage, *, delta: bool) -> TokenUsage:
    try:
        if not isinstance(raw, dict):
            raise ProviderError("模型用量统计格式无效")
        updates = {}
        for source, target in (("input_tokens", "uncached_input_tokens"),
                                ("cache_creation_input_tokens", "cache_creation_input_tokens"),
                                ("cache_read_input_tokens", "cache_read_input_tokens"),
                                ("output_tokens", "output_tokens")):
            if source in raw:
                nullable = source != "output_tokens" and (delta or source != "input_tokens")
                value = _token_count(raw[source], nullable=nullable)
                if value is not None:
                    updates[target] = value
        details = raw.get("output_tokens_details")
        if details is not None:
            if not isinstance(details, dict):
                raise ProviderError("模型用量统计格式无效")
            thinking = _token_count(details.get("thinking_tokens"), nullable=True)
            if thinking is not None:
                updates["reasoning_output_tokens"] = thinking
        candidate = replace(previous, **updates)
        inputs = (candidate.uncached_input_tokens, candidate.cache_creation_input_tokens,
                  candidate.cache_read_input_tokens)
        input_tokens = sum(inputs) if all(value is not None for value in inputs) else candidate.input_tokens
        output_tokens = candidate.output_tokens
        total_tokens = (input_tokens + output_tokens if input_tokens is not None and output_tokens is not None
                        else candidate.total_tokens)
        status = previous.status
        if updates and status != "complete":
            status = "partial"
        return _validate_usage(replace(candidate, input_tokens=input_tokens, total_tokens=total_tokens,
                                       status=status), previous)
    except ProviderError as exc:
        exc.usage = previous
        raise


def context_length(body: dict) -> int:
    # 图片二进制传输量由附件入口独立校验，文本容量仍包含文件正文和所有协议字段。
    length = len(json.dumps(body, ensure_ascii=False))
    for message in body["messages"]:
        if message["role"] != "user" or not isinstance(message["content"], list):
            continue
        for block in message["content"]:
            if block["type"] == "image":
                length -= len(block["source"]["data"])
            elif block["type"] == "image_url":
                length -= len(block["image_url"]["url"].partition(",")[2])
    return length


def request_body(protocol: str, model: str, messages: list[dict], tools: list[dict],
                 max_tokens: int, *, allow_tool_calls: bool = True,
                 include_stream_usage: bool = False) -> dict:
    if type(include_stream_usage) is not bool:
        raise ProviderError("模型用量统计配置无效")
    if protocol == "openai_compatible":
        body = {"model": model,
                "messages": [{key: value for key, value in message.items() if key != "anthropic_content"}
                             for message in messages],
                "max_tokens": max_tokens, "stream": True}
        if include_stream_usage:
            body["stream_options"] = {"include_usage": True}
        if tools:
            body["tools"] = [{"type": "function", "function": item} for item in tools]
    else:
        converted = []
        for message in messages:
            role = message["role"]
            if role == "system":
                continue
            if role == "tool":
                block = {"type": "tool_result", "tool_use_id": message["tool_call_id"], "content": message["content"]}
                if converted and converted[-1]["role"] == "user" and isinstance(converted[-1]["content"], list):
                    converted[-1]["content"].append(block)
                else:
                    converted.append({"role": "user", "content": [block]})
            elif role == "assistant" and "anthropic_content" in message:
                converted.append({"role": "assistant", "content": message["anthropic_content"]})
            elif role == "assistant" and message.get("tool_calls"):
                content = ([{"type": "text", "text": message["content"]}] if message.get("content") else [])
                content.extend({"type": "tool_use", "id": call["id"], "name": call["function"]["name"],
                                "input": json.loads(call["function"]["arguments"])} for call in message["tool_calls"])
                converted.append({"role": "assistant", "content": content})
            else:
                converted.append({"role": role, "content": message["content"]})
        body = {"model": model, "max_tokens": max_tokens, "system": messages[0]["content"],
                "messages": converted, "stream": True}
        if tools:
            body["tools"] = [{"name": item["name"], "description": item["description"],
                               "input_schema": item["parameters"]} for item in tools]
    if tools and not allow_tool_calls:
        # 历史工具消息仍需要定义；只禁止本次响应发起新的调用。
        body["tool_choice"] = "none" if protocol == "openai_compatible" else {"type": "none"}
    return body


def request(client: httpx.Client, protocol: str, base_url: str, model: str,
            api_key: str | None, messages: list[dict], tools: list[dict],
            on_token: Callable[[str], None] | None = None, cancel: threading.Event | None = None,
             deadline: float | None = None, max_tokens: int = DEFAULT_CHAT_MAX_TOKENS,
               max_text: int = MAX_TEXT, max_response: int = MAX_RESPONSE,
                read_timeout_seconds: int = DEFAULT_READ_TIMEOUT_SECONDS,
                max_context: int = MAX_CONTEXT, *, allow_tool_calls: bool = True,
                on_reasoning: Callable[[str], None] | None = None,
                include_stream_usage: bool = False) -> Reply:
    if type(max_tokens) is not int or not MIN_OUTPUT_TOKENS <= max_tokens <= MAX_OUTPUT_TOKENS:
        raise ProviderError("模型输出限额无效")
    if (type(max_text) is not int or not 1 <= max_text <= MAX_TEXT_BUDGET
            or type(max_response) is not int or not 1 <= max_response <= MAX_RESPONSE_BUDGET):
        raise ProviderError("模型响应限额无效")
    if type(read_timeout_seconds) is not int or not 1 <= read_timeout_seconds <= MAX_READ_TIMEOUT_SECONDS:
        raise ProviderError("模型读取时限无效")
    if type(max_context) is not int or not 1 <= max_context <= MAX_CONTEXT_BUDGET:
        raise ProviderError("模型输入限额无效")
    if protocol == "openai_compatible":
        url = base_url + "/chat/completions"
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    else:
        url = base_url + ("/messages" if base_url.endswith("/v1") else "/v1/messages")
        headers = {"anthropic-version": "2023-06-01"}
        if api_key:
            headers["x-api-key"] = api_key
    body = request_body(protocol, model, messages, tools, max_tokens, allow_tool_calls=allow_tool_calls,
                        include_stream_usage=include_stream_usage)
    context_size = context_length(body)
    if context_size > max_context:
        raise ProviderError(f"会话内容超出限制（{context_size}/{max_context} 字符）")
    deadline = deadline if deadline is not None else time.monotonic() + MAX_TOTAL_SECONDS
    text_parts: list[str] = []
    text_length = 0
    reasoning_length = 0
    continuation_reasoning: dict[str, str] = {}
    calls: dict[int, dict] = {}
    anthropic_blocks: dict[int, dict] = {}
    finish: str | None = None
    stopped = False
    usage = TokenUsage()
    anthropic_output_delta = False

    def append_text(fragment: str) -> None:
        nonlocal text_length
        if not isinstance(fragment, str):
            raise ProviderError("模型响应格式无效")
        text_length += len(fragment)
        if text_length > max_text:
            raise ProviderError(f"模型响应文本超出限制（{text_length}/{max_text} 字符）")
        text_parts.append(fragment)
        if fragment and on_token is not None:
            on_token(fragment)

    def append_reasoning(fragment: str) -> None:
        nonlocal reasoning_length
        if not isinstance(fragment, str):
            raise ProviderError("模型思考内容格式无效")
        reasoning_length += len(fragment)
        if reasoning_length > max_text:
            raise ProviderError(f"模型思考内容超出限制（{reasoning_length}/{max_text} 字符）")
        if fragment and on_reasoning is not None:
            on_reasoning(fragment)

    def check() -> None:
        if cancel is not None and cancel.is_set():
            raise ProviderError("请求已取消")
        if time.monotonic() >= deadline:
            raise ProviderError("模型请求超时")

    def consume(event: str, data: str) -> None:
        nonlocal finish, stopped, usage, anthropic_output_delta
        if event == "error":
            raise ProviderError("模型请求失败")
        if protocol == "openai_compatible" and data == "[DONE]":
            stopped = True
            return
        if not data:
            return
        payload = json.loads(data)
        if not isinstance(payload, dict):
            raise ProviderError("模型响应格式无效")
        if protocol == "openai_compatible":
            if payload.get("usage") is not None:
                # A full snapshot on a content chunk is still not the final usage frame.
                usage = _openai_usage(payload["usage"], usage,
                                      final=payload.get("choices") == [] and finish is not None)
            if not payload.get("choices"):
                return
            choice = payload["choices"][0]
            delta = choice.get("delta") or {}
            if delta.get("content") is not None:
                append_text(delta["content"])
            for key in ("reasoning_content", "reasoning"):
                if key in delta and delta[key] is not None:
                    if not isinstance(delta[key], str):
                        if key == "reasoning_content":
                            raise ProviderError("模型思考内容格式无效")
                    else:
                        continuation_reasoning[key] = continuation_reasoning.get(key, "") + delta[key]
                        append_reasoning(delta[key])
            for call in delta.get("tool_calls") or []:
                index = call["index"]
                if type(index) is not int or index < 0 or index >= MAX_CALLS:
                    raise ProviderError("模型工具调用超出限制")
                item = calls.setdefault(index, {"id": "", "name": "", "arguments": ""})
                item["id"] += call.get("id") or ""
                function = call.get("function") or {}
                item["name"] += function.get("name") or ""
                item["arguments"] += function.get("arguments") or ""
                if len(item["arguments"]) > 8192:
                    raise ProviderError("模型工具参数超出限制")
            if choice.get("finish_reason") is not None:
                finish = choice["finish_reason"]
        elif event == "message_start":
            message = payload["message"]
            if "usage" in message:
                usage = _anthropic_usage(message["usage"], usage, delta=False)
        elif event == "content_block_start":
            index = payload["index"]
            block = payload["content_block"]
            if type(index) is not int or index < 0 or index > MAX_CALLS + 8:
                raise ProviderError("模型响应格式无效")
            anthropic_blocks[index] = dict(block)
            if block["type"] == "tool_use":
                if len(calls) >= MAX_CALLS:
                    raise ProviderError("模型工具调用超出限制")
                calls[index] = {"id": block["id"], "name": block["name"],
                                "arguments": "", "initial": block.get("input", {})}
            elif block["type"] == "text":
                fragment = block.get("text", "")
                anthropic_blocks[index]["text"] = fragment
                append_text(fragment)
            elif block["type"] == "thinking":
                fragment = block.get("thinking", "")
                anthropic_blocks[index]["thinking"] = fragment
                append_reasoning(fragment)
        elif event == "content_block_delta":
            delta = payload["delta"]
            if delta["type"] == "text_delta":
                append_text(delta["text"])
                anthropic_blocks[payload["index"]]["text"] += delta["text"]
            elif delta["type"] == "thinking_delta":
                append_reasoning(delta["thinking"])
                anthropic_blocks[payload["index"]]["thinking"] += delta["thinking"]
            elif delta["type"] == "signature_delta":
                block = anthropic_blocks[payload["index"]]
                block["signature"] = block.get("signature", "") + delta["signature"]
            elif delta["type"] == "input_json_delta":
                item = calls[payload["index"]]
                item["arguments"] += delta["partial_json"]
                if len(item["arguments"]) > 8192:
                    raise ProviderError("模型工具参数超出限制")
        elif event == "message_delta":
            if "usage" in payload:
                raw_usage = payload["usage"]
                usage = _anthropic_usage(raw_usage, usage, delta=True)
                if "output_tokens" in raw_usage:
                    anthropic_output_delta = True
            if payload["delta"].get("stop_reason") is not None:
                finish = payload["delta"]["stop_reason"]
        elif event == "message_stop":
            stopped = True
            if anthropic_output_delta and usage.input_tokens is not None and usage.output_tokens is not None:
                usage = replace(usage, status="complete")

    try:
        check()
        remaining = deadline - time.monotonic()
        timeout = httpx.Timeout(min(DEFAULT_READ_TIMEOUT_SECONDS, remaining), connect=min(5, remaining),
                                read=min(read_timeout_seconds, remaining))
        with client.stream("POST", url, headers=headers, json=body, follow_redirects=False,
                           timeout=timeout) as response:
            if response.status_code != 200:
                raise ProviderError(f"模型请求失败（HTTP {response.status_code}）")
            event_name = ""
            data_lines: list[str] = []
            total_bytes = 0
            buffer = bytearray()

            def read_line(line: str) -> None:
                nonlocal event_name, data_lines
                if not line:
                    if data_lines:
                        consume(event_name, "\n".join(data_lines))
                    event_name, data_lines = "", []
                elif line.startswith("event:"):
                    event_name = line[6:].strip()
                elif line.startswith("data:"):
                    data_lines.append(line[5:].lstrip(" "))
                elif not line.startswith((":", "id:", "retry:")):
                    raise ProviderError("模型响应格式无效")

            for chunk in response.iter_bytes():
                check()
                total_bytes += len(chunk)
                if total_bytes > max_response:
                    raise ProviderError(f"模型流式响应超出限制（{total_bytes}/{max_response} 字节；"
                                        f"已解析正文 {text_length}/{max_text} 字符）")
                buffer.extend(chunk)
                while b"\n" in buffer:
                    raw, _, buffer = buffer.partition(b"\n")
                    read_line(raw.removesuffix(b"\r").decode("utf-8"))
                    if stopped:
                        break
                if stopped:
                    break
            if buffer:
                read_line(bytes(buffer).removesuffix(b"\r").decode("utf-8"))
            if data_lines and not stopped:
                consume(event_name, "\n".join(data_lines))
        check()
        valid_finishes = ("stop", "tool_calls") if protocol == "openai_compatible" else ("end_turn", "tool_use")
        if not stopped or finish not in valid_finishes:
            if finish in ("length", "max_tokens"):
                raise ProviderError("模型响应未完成（达到输出 token 限额）")
            if finish == "content_filter":
                raise ProviderError("模型响应未完成（内容过滤）")
            if not stopped:
                raise ProviderError("模型响应未完成（缺少流结束标记）")
            raise ProviderError("模型响应未完成")
        parsed = []
        for item in (calls[index] for index in sorted(calls)):
            arguments = json.loads(item["arguments"]) if item["arguments"] else item.get("initial", {})
            if not isinstance(arguments, dict) or not item["id"] or len(item["id"]) > 200 or not item["name"] or len(item["name"]) > 80:
                raise ProviderError("模型工具参数无效")
            parsed.append({"id": item["id"], "name": item["name"], "arguments": arguments})
        text = "".join(text_parts)
        continuation = None
        if parsed:
            if protocol == "openai_compatible":
                native_calls = [{"id": item["id"], "type": "function", "function": {
                    "name": calls[index]["name"], "arguments": calls[index]["arguments"]}}
                    for index, item in zip(sorted(calls), parsed)]
                continuation = {"role": "assistant", "content": text or None, "tool_calls": native_calls,
                                **continuation_reasoning}
            else:
                for index, call in zip(sorted(calls), parsed):
                    anthropic_blocks[index]["input"] = call["arguments"]
                continuation = {"role": "assistant", "content": text, "tool_calls": [
                    {"id": call["id"], "type": "function", "function": {
                        "name": call["name"], "arguments": json.dumps(call["arguments"], ensure_ascii=False)}}
                    for call in parsed],
                    "anthropic_content": [anthropic_blocks[index] for index in sorted(anthropic_blocks)]}
        result = Reply(text, parsed, continuation, usage, finish)
        if (not result.text and not result.calls) or len({call["id"] for call in parsed}) != len(parsed):
            raise ProviderError("模型响应格式无效")
        return result
    except ProviderError as exc:
        exc.usage = usage
        raise
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError, UnicodeError, AttributeError) as exc:
        # 异常原文可能带有 URL 或响应内容，只保留类型供服务端诊断。
        raise ProviderError(f"模型请求或响应无效（{type(exc).__name__}）", usage=usage) from exc
