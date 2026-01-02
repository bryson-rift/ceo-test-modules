from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass
class ConversationState:
    conversation_id: str
    turn_id: int
    messages: list[dict[str, Any]]


def load_conversation_state(path: Path) -> ConversationState | None:
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        return None
    conversation_id = data.get("conversation_id")
    turn_id = data.get("turn_id")
    messages = data.get("messages")
    if not isinstance(conversation_id, str):
        return None
    if not isinstance(turn_id, int):
        return None
    if not isinstance(messages, list):
        return None
    return ConversationState(conversation_id=conversation_id, turn_id=turn_id, messages=messages)


def save_conversation_state(path: Path, state: ConversationState) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"conversation_id": state.conversation_id, "turn_id": state.turn_id, "messages": state.messages}
    path.write_text(json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass

