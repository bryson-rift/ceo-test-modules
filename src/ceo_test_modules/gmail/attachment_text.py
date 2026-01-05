from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping


@dataclass(frozen=True)
class AttachmentTextExtraction:
    ok: bool
    extractor: str | None
    text: str | None
    truncated: bool
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "extractor": self.extractor,
            "truncated": self.truncated,
            "error": self.error,
        }


def _safe_read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    out: list[dict[str, Any]] = []
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except Exception:  # noqa: BLE001
            continue
        if isinstance(obj, dict):
            out.append(obj)
    return out


def load_gmail_message_metadata(*, messages_path: Path, message_id: str) -> dict[str, Any] | None:
    """
    Return the normalized `message` object from `gmail_message_metadata_v1` records for a message id.
    Deterministic best-effort scan (no index).
    """
    for rec in _safe_read_jsonl(messages_path):
        if rec.get("schema_version") != "gmail_message_metadata_v1":
            continue
        msg = rec.get("message")
        if not isinstance(msg, Mapping):
            continue
        mid = msg.get("id")
        if isinstance(mid, str) and mid == message_id:
            out: dict[str, Any] = dict(msg)
            # Carry query for provenance (useful later for evaluations).
            if isinstance(rec.get("query"), str):
                out["query"] = rec.get("query")
            return out
    return None


def iter_attachment_manifest_records(*, manifest_path: Path, message_id: str) -> list[dict[str, Any]]:
    """
    Return `gmail_attachment_v1` manifest records for a message_id.
    """
    out: list[dict[str, Any]] = []
    for rec in _safe_read_jsonl(manifest_path):
        if rec.get("schema_version") != "gmail_attachment_v1":
            continue
        if rec.get("message_id") != message_id:
            continue
        out.append(rec)
    out.sort(key=lambda r: int(r.get("fetched_at_ms") or 0), reverse=True)
    return out


def _truncate_text(text: str, *, max_chars: int) -> tuple[str, bool]:
    max_chars = max(0, int(max_chars))
    if max_chars and len(text) > max_chars:
        return text[:max_chars], True
    return text, False


def extract_text_from_file(*, path: Path, mime_type: str | None, max_chars: int) -> AttachmentTextExtraction:
    """
    Deterministic local attachment text extraction.

    Backends (in order):
    - text/* and application/json via UTF-8 decode (errors=replace)
    - PDFs via pypdf if installed
    - PDFs via `pdftotext` if available
    """
    if not path.exists():
        return AttachmentTextExtraction(ok=False, extractor=None, text=None, truncated=False, error="file_not_found")

    mt = (mime_type or "").strip().lower()
    suffix = path.suffix.lower()

    is_pdf = (mt == "application/pdf") or (suffix == ".pdf")
    is_text = mt.startswith("text/") or (mt in {"application/json", "application/xml"}) or (suffix in {".txt", ".csv", ".md", ".json", ".log"})

    if is_text and not is_pdf:
        raw = path.read_bytes()
        text = raw.decode("utf-8", errors="replace")
        text, truncated = _truncate_text(text, max_chars=max_chars)
        return AttachmentTextExtraction(ok=True, extractor="utf8", text=text, truncated=truncated)

    if is_pdf:
        try:
            from pypdf import PdfReader  # type: ignore

            reader = PdfReader(str(path))
            pages: list[str] = []
            for page in reader.pages:
                t = page.extract_text() or ""
                if t.strip():
                    pages.append(t)
            text = "\n\n".join(pages).strip()
            text, truncated = _truncate_text(text, max_chars=max_chars)
            return AttachmentTextExtraction(ok=True, extractor="pypdf", text=text, truncated=truncated)
        except ModuleNotFoundError:
            pass
        except Exception:  # noqa: BLE001
            return AttachmentTextExtraction(ok=False, extractor="pypdf", text=None, truncated=False, error="pdf_parse_failed")

        pdftotext = shutil.which("pdftotext")
        if not pdftotext:
            return AttachmentTextExtraction(ok=False, extractor=None, text=None, truncated=False, error="pdf_extractor_missing")
        try:
            proc = subprocess.run(
                [pdftotext, "-layout", str(path), "-"],
                check=False,
                capture_output=True,
                text=True,
            )
            if proc.returncode != 0:
                return AttachmentTextExtraction(ok=False, extractor="pdftotext", text=None, truncated=False, error="pdftotext_failed")
            text = (proc.stdout or "").strip()
            text, truncated = _truncate_text(text, max_chars=max_chars)
            return AttachmentTextExtraction(ok=True, extractor="pdftotext", text=text, truncated=truncated)
        except Exception:  # noqa: BLE001
            return AttachmentTextExtraction(ok=False, extractor="pdftotext", text=None, truncated=False, error="pdftotext_failed")

    return AttachmentTextExtraction(ok=False, extractor=None, text=None, truncated=False, error="unsupported_mime")

