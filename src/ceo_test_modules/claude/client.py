from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from typing import Any

import httpx

from ceo_test_modules.agent_core.tool_registry import ToolRegistry
from ceo_test_modules.util.trace import now_epoch_ms


DEFAULT_ANTHROPIC_VERSION = "2023-06-01"
DEFAULT_BASE_URL = "https://api.anthropic.com"


class ClaudeApiError(RuntimeError):
    pass


@dataclass
class ClaudeSettings:
    model: str
    max_tokens: int = 1024
    temperature: float = 0.0


def new_conversation_id() -> str:
    return str(uuid.uuid4())


def _as_text(content: list[dict[str, Any]]) -> str:
    texts: list[str] = []
    for block in content:
        if block.get("type") == "text" and isinstance(block.get("text"), str):
            texts.append(block["text"])
    return "".join(texts).strip()


def _extract_tool_uses(content: list[dict[str, Any]]) -> list[dict[str, Any]]:
    tool_uses: list[dict[str, Any]] = []
    for block in content:
        if block.get("type") == "tool_use":
            tool_uses.append(block)
    return tool_uses


class ClaudeMessagesClient:
    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = DEFAULT_BASE_URL,
        anthropic_version: str = DEFAULT_ANTHROPIC_VERSION,
        timeout_s: float = 60.0,
    ) -> None:
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._anthropic_version = anthropic_version
        self._timeout_s = timeout_s

    def create_message(self, *, payload: dict[str, Any]) -> dict[str, Any]:
        url = f"{self._base_url}/v1/messages"
        headers = {
            "x-api-key": self._api_key,
            "anthropic-version": self._anthropic_version,
            "content-type": "application/json",
        }
        with httpx.Client(timeout=self._timeout_s) as client:
            resp = client.post(url, headers=headers, json=payload)
        if resp.status_code >= 400:
            raise ClaudeApiError(f"Claude API error {resp.status_code}: {resp.text}")
        return resp.json()


@dataclass
class ToolCall:
    name: str
    tool_use_id: str
    input: dict[str, Any]


@dataclass
class ToolResult:
    tool_use_id: str
    name: str
    output: dict[str, Any]
    is_error: bool = False


def run_turn(
    *,
    claude: ClaudeMessagesClient,
    settings: ClaudeSettings,
    system_prompt: str,
    user_input: str,
    messages: list[dict[str, Any]] | None,
    tool_registry: ToolRegistry,
    tool_runtime: Any,
    auto_approve_writes: bool,
    confirm_write: Any | None,
    confirm_write_batch: Any | None = None,
    max_tool_loops: int = 8,
) -> dict[str, Any]:
    msgs = list(messages or [])
    msgs.append({"role": "user", "content": [{"type": "text", "text": user_input}]})

    tools = tool_registry.tool_schemas()
    claude_request_base = {
        "model": settings.model,
        "max_tokens": settings.max_tokens,
        "temperature": settings.temperature,
        "system": system_prompt,
        "tools": tools,
        "messages": None,  # filled per loop
    }

    tool_calls: list[dict[str, Any]] = []
    tool_results: list[dict[str, Any]] = []
    claude_responses: list[dict[str, Any]] = []
    claude_requests_meta: list[dict[str, Any]] = []
    last_nonempty_assistant_text = ""
    loop_count = 0

    while True:
        loop_count += 1
        if loop_count > max_tool_loops:
            raise RuntimeError("Exceeded max_tool_loops")

        req = dict(claude_request_base)
        req["messages"] = msgs
        req_meta = {
            "model": settings.model,
            "max_tokens": settings.max_tokens,
            "temperature": settings.temperature,
            "system": system_prompt,
            "tools": [{"name": t.get("name"), "description": t.get("description")} for t in tools if isinstance(t, dict)],
            "tools_count": len(tools),
            "messages_count": len(msgs),
        }
        claude_requests_meta.append(req_meta)

        resp = claude.create_message(payload=req)
        claude_responses.append(resp)

        content = resp.get("content", [])
        if not isinstance(content, list):
            raise ClaudeApiError("Unexpected Claude response: missing content list")

        extracted_text = _as_text(content)
        if extracted_text:
            last_nonempty_assistant_text = extracted_text

        tool_uses = _extract_tool_uses(content)
        if not tool_uses:
            final_text = extracted_text or last_nonempty_assistant_text
            if content:
                msgs.append({"role": "assistant", "content": content})
            return {
                "assistant_text": final_text,
                "messages": msgs,
                "claude_request": claude_requests_meta[-1] if claude_requests_meta else req_meta,
                "claude_requests": claude_requests_meta,
                "claude_responses_raw": claude_responses,
                "tool_calls": tool_calls,
                "tool_results": tool_results,
                "turn_finished_at_ms": now_epoch_ms(),
            }

        msgs.append({"role": "assistant", "content": content})

        write_tool_uses: list[dict[str, Any]] = []
        if not auto_approve_writes and tool_uses:
            for tu in tool_uses:
                tool_name = tu.get("name")
                tool_input = tu.get("input")
                tool_use_id = tu.get("id")
                if not isinstance(tool_name, str) or not isinstance(tool_use_id, str) or not isinstance(tool_input, dict):
                    continue
                if tool_registry.is_write_tool(tool_name):
                    write_tool_uses.append(tu)

        batch_approved: bool | None = None
        if write_tool_uses and not auto_approve_writes and confirm_write_batch is not None:
            batch_approved = bool(confirm_write_batch(write_tool_uses))

        result_blocks: list[dict[str, Any]] = []
        for tool_use in tool_uses:
            tool_name = tool_use.get("name")
            tool_use_id = tool_use.get("id")
            tool_input = tool_use.get("input")
            if not isinstance(tool_name, str) or not isinstance(tool_use_id, str) or not isinstance(tool_input, dict):
                continue

            tool_calls.append({"name": tool_name, "tool_use_id": tool_use_id, "input": tool_input})

            if tool_registry.is_write_tool(tool_name) and not auto_approve_writes:
                approved = False
                if batch_approved is not None:
                    approved = batch_approved
                elif confirm_write is not None:
                    approved = bool(confirm_write(tool_name, tool_input))
                if not approved:
                    out = {"error": {"type": "CONFIRMATION_REQUIRED", "message": "Write tool call not approved"}}
                    tool_results.append({"name": tool_name, "tool_use_id": tool_use_id, "output": out, "is_error": True})
                    result_blocks.append(
                        {
                            "type": "tool_result",
                            "tool_use_id": tool_use_id,
                            "is_error": True,
                            "content": json.dumps(out, ensure_ascii=False),
                        }
                    )
                    continue

            try:
                out = tool_registry.run_tool(tool_runtime, name=tool_name, payload=tool_input)
                tool_results.append({"name": tool_name, "tool_use_id": tool_use_id, "output": out, "is_error": False})
                result_blocks.append(
                    {"type": "tool_result", "tool_use_id": tool_use_id, "content": json.dumps(out, ensure_ascii=False)}
                )
            except Exception as exc:  # noqa: BLE001
                out = {"error": {"type": exc.__class__.__name__, "message": str(exc)}}
                tool_results.append({"name": tool_name, "tool_use_id": tool_use_id, "output": out, "is_error": True})
                result_blocks.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": tool_use_id,
                        "is_error": True,
                        "content": json.dumps(out, ensure_ascii=False),
                    }
                )

        msgs.append({"role": "user", "content": result_blocks})
