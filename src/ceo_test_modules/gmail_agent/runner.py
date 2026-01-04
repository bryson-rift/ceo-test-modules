from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from ceo_test_modules.claude.client import ClaudeMessagesClient, ClaudeSettings, run_turn
from ceo_test_modules.gmail.tools import ToolRuntime, gmail_tool_registry


ConfirmWrite = Callable[[str, dict[str, Any]], bool]
ConfirmWriteBatch = Callable[[list[dict[str, Any]]], bool]


@dataclass(frozen=True)
class GmailAgentRuntimeConfig:
    time_zone: str
    user_id: str = "me"
    people_store_path: Any | None = None
    profile: str = "default"


@dataclass(frozen=True)
class GmailAgentTurnResult:
    turn: dict[str, Any]
    google_api_calls: list[dict[str, Any]]


def run_gmail_agent_turn(
    *,
    api_key: str,
    credentials: Any,
    model: str,
    system_prompt: str,
    user_input: str,
    messages: list[dict[str, Any]] | None,
    runtime: GmailAgentRuntimeConfig,
    auto_approve_writes: bool,
    confirm_write: ConfirmWrite | None,
    confirm_write_batch: ConfirmWriteBatch | None,
    max_tokens: int = 1024,
    temperature: float = 0.0,
) -> GmailAgentTurnResult:
    claude = ClaudeMessagesClient(api_key=api_key)
    settings = ClaudeSettings(model=model, max_tokens=max_tokens, temperature=temperature)

    google_api_calls: list[dict[str, Any]] = []
    tool_rt = ToolRuntime(
        credentials=credentials,
        google_api_calls=google_api_calls,
        user_id=runtime.user_id,
        people_store_path=runtime.people_store_path,
        profile=runtime.profile,
        time_zone=runtime.time_zone,
    )

    turn = run_turn(
        claude=claude,
        settings=settings,
        system_prompt=system_prompt,
        user_input=user_input,
        messages=messages,
        tool_registry=gmail_tool_registry(),
        tool_runtime=tool_rt,
        auto_approve_writes=auto_approve_writes,
        confirm_write=confirm_write,
        confirm_write_batch=confirm_write_batch,
    )
    return GmailAgentTurnResult(turn=turn, google_api_calls=google_api_calls)
