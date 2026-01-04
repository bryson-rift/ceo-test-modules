from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from ceo_test_modules.claude.client import ClaudeMessagesClient, ClaudeSettings, run_turn
from ceo_test_modules.gcal.tools import ToolRuntime, gcal_tool_registry


ConfirmWrite = Callable[[str, dict[str, Any]], bool]
ConfirmWriteBatch = Callable[[list[dict[str, Any]]], bool]


@dataclass(frozen=True)
class GcalAgentRuntimeConfig:
    default_calendar_id: str
    default_time_zone: str
    people_store_path: Any | None = None
    profile: str = "default"


@dataclass(frozen=True)
class GcalAgentTurnResult:
    turn: dict[str, Any]
    google_api_calls: list[dict[str, Any]]


def run_gcal_agent_turn(
    *,
    api_key: str,
    credentials: Any,
    model: str,
    system_prompt: str,
    user_input: str,
    messages: list[dict[str, Any]] | None,
    runtime: GcalAgentRuntimeConfig,
    auto_approve_writes: bool,
    confirm_write: ConfirmWrite | None,
    confirm_write_batch: ConfirmWriteBatch | None,
    max_tokens: int = 1024,
    temperature: float = 0.0,
) -> GcalAgentTurnResult:
    """
    Single turn execution of the Calendar agent using Claude tool-use, returning:
    - the raw `turn` dict (assistant_text/messages/tool_calls/tool_results/etc.)
    - sanitized `google_api_calls` collected from tool runtime

    This is the integration seam for Pepper: pass in session `messages`, get back new `messages`.
    """
    claude = ClaudeMessagesClient(api_key=api_key)
    settings = ClaudeSettings(model=model, max_tokens=max_tokens, temperature=temperature)

    google_api_calls: list[dict[str, Any]] = []
    tool_rt = ToolRuntime(
        credentials=credentials,
        google_api_calls=google_api_calls,
        default_calendar_id=runtime.default_calendar_id,
        default_time_zone=runtime.default_time_zone,
        people_store_path=runtime.people_store_path,
        profile=runtime.profile,
    )

    turn = run_turn(
        claude=claude,
        settings=settings,
        system_prompt=system_prompt,
        user_input=user_input,
        messages=messages,
        tool_registry=gcal_tool_registry(),
        tool_runtime=tool_rt,
        auto_approve_writes=auto_approve_writes,
        confirm_write=confirm_write,
        confirm_write_batch=confirm_write_batch,
    )
    return GcalAgentTurnResult(turn=turn, google_api_calls=google_api_calls)
