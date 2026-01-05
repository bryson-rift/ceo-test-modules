from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ceo_test_modules.claude.client import ClaudeMessagesClient, ClaudeSettings


@dataclass(frozen=True)
class MeetingPreference:
    title: str | None = None
    duration_minutes: int | None = None
    in_minutes: int | None = None
    notes: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "duration_minutes": self.duration_minutes,
            "in_minutes": self.in_minutes,
            "notes": self.notes,
        }


def _load_prompt(path: Path) -> str | None:
    try:
        if path.exists():
            return path.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return None


def extract_meeting_preference(
    *,
    api_key: str,
    model: str,
    time_zone: str,
    email_context: str,
    prompt_path: Path | None = None,
    max_tokens: int = 512,
) -> MeetingPreference:
    """
    Lightweight Claude-assisted parsing of an email thread into meeting preferences.

    Output is best-effort and safe to ignore; deterministic defaults should be used when values are missing.
    """
    overlay = ""
    if prompt_path is not None:
        overlay = _load_prompt(prompt_path) or ""

    system = "\n".join(
        [
            "You extract meeting preferences from email context for a scheduling tool.",
            f"Time zone: {time_zone}",
            "Return ONLY valid JSON (no markdown) matching this schema:",
            '{"title": string|null, "duration_minutes": number|null, "in_minutes": number|null, "notes": string|null}',
            "Rules:",
            "- If information is missing, use null (do not guess).",
            "- duration_minutes should be an integer if present.",
            "- in_minutes is relative from now; only use if clearly stated.",
            overlay,
        ]
    ).strip()

    claude = ClaudeMessagesClient(api_key=api_key)
    settings = ClaudeSettings(model=model, max_tokens=max_tokens, temperature=0.0)
    payload = {
        "model": settings.model,
        "max_tokens": settings.max_tokens,
        "temperature": settings.temperature,
        "system": system,
        "messages": [{"role": "user", "content": [{"type": "text", "text": email_context}]}],
    }
    resp = claude.create_message(payload=payload)
    content = resp.get("content", [])
    text_parts: list[str] = []
    if isinstance(content, list):
        for b in content:
            if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str):
                text_parts.append(b["text"])
    raw = "".join(text_parts).strip()
    try:
        obj = json.loads(raw)
    except Exception:  # noqa: BLE001
        return MeetingPreference(notes="llm_parse_failed")
    if not isinstance(obj, dict):
        return MeetingPreference(notes="llm_parse_failed")

    title = obj.get("title") if isinstance(obj.get("title"), str) and obj.get("title").strip() else None
    dur = obj.get("duration_minutes")
    duration_minutes = int(dur) if isinstance(dur, (int, float)) and int(dur) > 0 else None
    inm = obj.get("in_minutes")
    in_minutes = int(inm) if isinstance(inm, (int, float)) and int(inm) >= 0 else None
    notes = obj.get("notes") if isinstance(obj.get("notes"), str) and obj.get("notes").strip() else None
    return MeetingPreference(title=title, duration_minutes=duration_minutes, in_minutes=in_minutes, notes=notes)

