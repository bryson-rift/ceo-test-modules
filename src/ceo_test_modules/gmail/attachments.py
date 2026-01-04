from __future__ import annotations

import base64
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any


_BAD_FILENAME_CHARS = re.compile(r"[^A-Za-z0-9._ -]+")


def _b64url_decode(data: str) -> bytes:
    s = data.strip()
    if not s:
        return b""
    pad = "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode((s + pad).encode("ascii"))


def sanitize_filename(name: str) -> str:
    s = name.strip().replace("\x00", "")
    s = s.replace("/", "_").replace("\\", "_")
    s = _BAD_FILENAME_CHARS.sub("_", s)
    s = re.sub(r"\s+", " ", s).strip()
    if not s:
        return "attachment"
    return s[:180]


@dataclass(frozen=True)
class AttachmentInfo:
    filename: str
    attachment_id: str
    mime_type: str | None
    size: int | None
    part_id: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "filename": self.filename,
            "attachment_id": self.attachment_id,
            "mime_type": self.mime_type,
            "size": self.size,
            "part_id": self.part_id,
        }


def list_attachments_from_normalized_message(message: dict[str, Any]) -> list[AttachmentInfo]:
    attachments = message.get("attachments")
    if not isinstance(attachments, list):
        return []
    out: list[AttachmentInfo] = []
    for a in attachments:
        if not isinstance(a, dict):
            continue
        filename = a.get("filename")
        attachment_id = a.get("attachment_id")
        if not isinstance(filename, str) or not filename.strip():
            continue
        if not isinstance(attachment_id, str) or not attachment_id.strip():
            continue
        out.append(
            AttachmentInfo(
                filename=filename,
                attachment_id=attachment_id,
                mime_type=a.get("mime_type") if isinstance(a.get("mime_type"), str) else None,
                size=a.get("size") if isinstance(a.get("size"), int) else None,
                part_id=a.get("part_id") if isinstance(a.get("part_id"), str) else None,
            )
        )
    return out


def write_attachment_bytes(path: Path, data_b64url: str) -> int:
    raw = _b64url_decode(data_b64url)
    return write_attachment_raw_bytes(path, raw)


def write_attachment_raw_bytes(path: Path, raw: bytes) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return len(raw)
