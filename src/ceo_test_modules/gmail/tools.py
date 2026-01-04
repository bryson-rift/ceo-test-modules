from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ceo_test_modules.agent_core.tool_registry import SimpleToolRegistry, ToolRegistry
from ceo_test_modules.gmail.api import GmailClient
from ceo_test_modules.gmail.warehouse import search_chunks as warehouse_search_chunks
from ceo_test_modules.gmail.warehouse import thread_brief as warehouse_thread_brief
from ceo_test_modules.people.api import PeopleClient
from ceo_test_modules.people.store import PeopleStore


READ_TOOL_NAMES = {
    "gmail_list_labels",
    "gmail_search_threads",
    "gmail_search_thread_summaries",
    "gmail_get_thread",
    "gmail_get_message",
    "gmail_warehouse_search_chunks",
    "gmail_warehouse_thread_brief",
    "gmail_turn_control",
    # People helpers (optional)
    "people_search",
    "people_search_other_contacts",
    "people_status",
}

WRITE_TOOL_NAMES = {
    "gmail_create_draft",
    "gmail_send_draft",
    "gmail_send_message",
    "gmail_modify_thread_labels",
    "gmail_trash_thread",
}


def is_write_tool(name: str) -> bool:
    return name in WRITE_TOOL_NAMES


def tool_schemas() -> list[dict[str, Any]]:
    return [
        {
            "name": "gmail_list_labels",
            "description": "List Gmail labels.",
            "input_schema": {"type": "object", "properties": {}, "required": []},
        },
        {
            "name": "gmail_search_threads",
            "description": "Search Gmail threads using Gmail query syntax (e.g., 'newer_than:7d is:unread').",
            "input_schema": {
                "type": "object",
                "properties": {"query": {"type": "string"}, "max_results": {"type": "integer"}},
                "required": ["query"],
            },
        },
        {
            "name": "gmail_search_thread_summaries",
            "description": (
                "Search Gmail threads and return normalized metadata summaries (from/to/subject/date/snippet) "
                "for each matched thread. Use this for inbox triage and 'summarize unread' requests."
            ),
            "input_schema": {
                "type": "object",
                "properties": {"query": {"type": "string"}, "max_results": {"type": "integer"}},
                "required": ["query"],
            },
        },
        {
            "name": "gmail_get_thread",
            "description": "Fetch a Gmail thread by thread_id (normalized messages).",
            "input_schema": {"type": "object", "properties": {"thread_id": {"type": "string"}}, "required": ["thread_id"]},
        },
        {
            "name": "gmail_get_message",
            "description": "Fetch a Gmail message by message_id (normalized).",
            "input_schema": {"type": "object", "properties": {"message_id": {"type": "string"}}, "required": ["message_id"]},
        },
        {
            "name": "gmail_warehouse_search_chunks",
            "description": (
                "Search the local Gmail chunks warehouse (no network). "
                "Use this for historical questions spanning months/years without hitting the Gmail API."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "query_text": {"type": "string"},
                    "limit": {"type": "integer"},
                    "after": {"type": "string"},
                    "before": {"type": "string"},
                    "from_email": {"type": "string"},
                    "from_domain": {"type": "string"},
                    "to_email": {"type": "string"},
                    "to_domain": {"type": "string"},
                    "subject_contains": {"type": "string"},
                    "has_attachments": {"type": "boolean"},
                    "chunks_path": {"type": "string"},
                },
                "required": [],
            },
        },
        {
            "name": "gmail_warehouse_thread_brief",
            "description": "Build a compact deterministic view of a thread from local warehouse metadata (no network).",
            "input_schema": {
                "type": "object",
                "properties": {"thread_id": {"type": "string"}, "messages_path": {"type": "string"}},
                "required": ["thread_id"],
            },
        },
        {
            "name": "gmail_create_draft",
            "description": "Create a Gmail draft (does not send).",
            "input_schema": {
                "type": "object",
                "properties": {
                    "to": {"type": "array", "items": {"type": "string"}},
                    "cc": {"type": "array", "items": {"type": "string"}},
                    "bcc": {"type": "array", "items": {"type": "string"}},
                    "subject": {"type": "string"},
                    "body_text": {"type": "string"},
                    "body_html": {"type": "string"},
                    "thread_id": {"type": "string"},
                    "in_reply_to": {"type": "string"},
                    "references": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["to", "subject"],
            },
        },
        {
            "name": "gmail_send_draft",
            "description": "Send an existing Gmail draft by draft_id.",
            "input_schema": {"type": "object", "properties": {"draft_id": {"type": "string"}}, "required": ["draft_id"]},
        },
        {
            "name": "gmail_send_message",
            "description": "Send an email immediately (no draft). Requires explicit confirmation.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "to": {"type": "array", "items": {"type": "string"}},
                    "cc": {"type": "array", "items": {"type": "string"}},
                    "bcc": {"type": "array", "items": {"type": "string"}},
                    "subject": {"type": "string"},
                    "body_text": {"type": "string"},
                    "body_html": {"type": "string"},
                    "thread_id": {"type": "string"},
                    "in_reply_to": {"type": "string"},
                    "references": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["to", "subject"],
            },
        },
        {
            "name": "gmail_modify_thread_labels",
            "description": "Add/remove labels on a thread (e.g., remove INBOX to archive; remove UNREAD to mark read).",
            "input_schema": {
                "type": "object",
                "properties": {
                    "thread_id": {"type": "string"},
                    "add_label_ids": {"type": "array", "items": {"type": "string"}},
                    "remove_label_ids": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["thread_id"],
            },
        },
        {
            "name": "gmail_trash_thread",
            "description": "Move a thread to trash.",
            "input_schema": {"type": "object", "properties": {"thread_id": {"type": "string"}}, "required": ["thread_id"]},
        },
        {
            "name": "people_search",
            "description": "Resolve a person by name/email using local cache + Google People contacts (not org directory).",
            "input_schema": {
                "type": "object",
                "properties": {
                    "query_text": {"type": "string"},
                    "max_results": {"type": "integer"},
                    "domain_hint": {"type": "string"},
                },
                "required": ["query_text"],
            },
        },
        {
            "name": "people_search_other_contacts",
            "description": "Resolve a person by name/email using local cache + Google People 'Other contacts' (auto-saved recipients).",
            "input_schema": {
                "type": "object",
                "properties": {
                    "query_text": {"type": "string"},
                    "max_results": {"type": "integer"},
                    "domain_hint": {"type": "string"},
                },
                "required": ["query_text"],
            },
        },
        {
            "name": "people_status",
            "description": "Local People store stats (no network).",
            "input_schema": {"type": "object", "properties": {}, "required": []},
        },
        {
            "name": "gmail_turn_control",
            "description": "Structured turn-control metadata for the CLI (follow-ups, whether to end the session).",
            "input_schema": {
                "type": "object",
                "properties": {
                    "intent": {
                        "type": "string",
                        "enum": [
                            "search",
                            "read_thread",
                            "summarize",
                            "draft_email",
                            "send_email",
                            "label",
                            "unknown",
                        ],
                    },
                    "state": {"type": "string", "enum": ["needs_input", "ready", "done"]},
                    "follow_up_question": {"type": "string"},
                    "suggested_quick_replies": {"type": "array", "items": {"type": "string"}},
                    "end_session": {"type": "boolean"},
                },
                "required": ["state", "end_session"],
            },
        },
    ]


@dataclass
class ToolRuntime:
    credentials: Any
    google_api_calls: list[dict[str, Any]] | None = None
    user_id: str = "me"
    people_store_path: Any | None = None
    profile: str = "default"
    time_zone: str = "UTC"
    gmail: GmailClient = field(init=False)
    people: PeopleClient = field(init=False)
    people_store: PeopleStore | None = field(init=False, default=None)

    def __post_init__(self) -> None:
        self.gmail = GmailClient(credentials=self.credentials, google_api_calls=self.google_api_calls, user_id=self.user_id)
        self.people = PeopleClient(credentials=self.credentials, google_api_calls=self.google_api_calls)
        if self.people_store_path is not None:
            try:
                from pathlib import Path

                self.people_store = PeopleStore(path=Path(self.people_store_path))
            except Exception:  # noqa: BLE001
                self.people_store = None


def gmail_tool_registry() -> ToolRegistry:
    def _run(rt: ToolRuntime, name: str, payload: dict[str, Any]) -> dict[str, Any]:
        return run_tool(rt, name=name, payload=payload)

    return SimpleToolRegistry(tool_schemas_fn=tool_schemas, is_write_tool_fn=is_write_tool, run_tool_fn=_run)


def _default_chunks_path(profile: str):
    from pathlib import Path

    v2 = Path(".secrets") / profile / "warehouse" / "gmail" / "chunks_v2.jsonl"
    if v2.exists():
        return v2
    return Path(".secrets") / profile / "warehouse" / "gmail" / "chunks_v1.jsonl"


def _default_messages_path(profile: str):
    from pathlib import Path

    return Path(".secrets") / profile / "warehouse" / "gmail" / "messages_metadata_v1.jsonl"


def _tool_people_status(rt: ToolRuntime) -> dict[str, Any]:
    if rt.people_store is None:
        return {"ok": False, "error": {"type": "NO_STORE", "message": "people_store_path not configured"}}
    return rt.people_store.stats()


def _tool_people_search(rt: ToolRuntime, payload: dict[str, Any], *, other_contacts: bool) -> dict[str, Any]:
    query_text = str(payload["query_text"])
    max_results = int(payload.get("max_results", 10) or 10)
    max_results = max(1, min(max_results, 20))
    domain_hint = payload.get("domain_hint") if isinstance(payload.get("domain_hint"), str) else None

    local_matches: list[dict[str, Any]] = []
    if rt.people_store is not None:
        local = rt.people_store.search(query_text=query_text, max_results=max_results, domain_hint=domain_hint)
        if isinstance(local, dict) and isinstance(local.get("matches"), list):
            local_matches = [m for m in local["matches"] if isinstance(m, dict)]

    try:
        if other_contacts:
            remote = rt.people.search_other_contacts(query_text=query_text, page_size=max_results)
        else:
            remote = rt.people.search_contacts(query_text=query_text, page_size=max_results)
        remote_matches = remote.get("matches", [])
        if not isinstance(remote_matches, list):
            remote_matches = []
    except Exception as exc:  # noqa: BLE001
        note_type = "people_other_contacts_error" if other_contacts else "people_api_error"
        return {
            "matches": local_matches,
            "match_count": len(local_matches),
            "notes": [{"type": note_type, "message": str(exc)}],
        }

    merged_by_email: dict[str, dict[str, Any]] = {}
    for src in (local_matches, remote_matches):
        for p in src:
            if not isinstance(p, dict):
                continue
            email = p.get("email")
            if isinstance(email, str) and email:
                merged_by_email[email.lower()] = p

    merged = list(merged_by_email.values())[:max_results]
    if rt.people_store is not None and remote_matches:
        rt.people_store.upsert_many([p for p in remote_matches if isinstance(p, dict)])
    return {"matches": merged, "match_count": len(merged)}


def _tool_gmail_warehouse_search_chunks(rt: ToolRuntime, payload: dict[str, Any]) -> dict[str, Any]:
    from pathlib import Path

    chunks_path = payload.get("chunks_path")
    cp = Path(chunks_path) if isinstance(chunks_path, str) and chunks_path.strip() else _default_chunks_path(rt.profile)
    return warehouse_search_chunks(
        cp,
        query_text=payload.get("query_text") if isinstance(payload.get("query_text"), str) else None,
        from_email=payload.get("from_email") if isinstance(payload.get("from_email"), str) else None,
        from_domain=payload.get("from_domain") if isinstance(payload.get("from_domain"), str) else None,
        to_email=payload.get("to_email") if isinstance(payload.get("to_email"), str) else None,
        to_domain=payload.get("to_domain") if isinstance(payload.get("to_domain"), str) else None,
        subject_contains=payload.get("subject_contains") if isinstance(payload.get("subject_contains"), str) else None,
        has_attachments=payload.get("has_attachments") if isinstance(payload.get("has_attachments"), bool) else None,
        after=payload.get("after") if isinstance(payload.get("after"), str) else None,
        before=payload.get("before") if isinstance(payload.get("before"), str) else None,
        time_zone=rt.time_zone,
        limit=int(payload.get("limit", 50) or 50),
    )


def _tool_gmail_warehouse_thread_brief(rt: ToolRuntime, payload: dict[str, Any]) -> dict[str, Any]:
    from pathlib import Path

    thread_id = str(payload["thread_id"])
    messages_path = payload.get("messages_path")
    mp = Path(messages_path) if isinstance(messages_path, str) and messages_path.strip() else _default_messages_path(rt.profile)
    return warehouse_thread_brief(mp, thread_id=thread_id)


def run_tool(rt: ToolRuntime, *, name: str, payload: dict[str, Any]) -> dict[str, Any]:
    if name == "gmail_list_labels":
        return rt.gmail.list_labels()
    if name == "gmail_search_threads":
        return rt.gmail.search_threads(query=str(payload["query"]), max_results=int(payload.get("max_results") or 20))
    if name == "gmail_search_thread_summaries":
        query = str(payload["query"])
        max_results = int(payload.get("max_results") or 20)
        listed = rt.gmail.search_threads(query=query, max_results=max_results)
        threads = listed.get("threads", [])
        summaries: list[dict[str, Any]] = []
        if isinstance(threads, list):
            for t in threads:
                if not isinstance(t, dict):
                    continue
                tid = t.get("thread_id") or t.get("id")
                if not isinstance(tid, str) or not tid:
                    continue
                out = rt.gmail.get_thread(
                    thread_id=tid,
                    format="metadata",
                    metadata_headers=["From", "To", "Cc", "Bcc", "Subject", "Date", "Message-Id", "In-Reply-To", "References"],
                )
                thread = out.get("thread")
                if not isinstance(thread, dict):
                    continue
                messages = thread.get("messages") or []
                if not isinstance(messages, list) or not messages:
                    continue
                last = messages[-1] if isinstance(messages[-1], dict) else None
                if not isinstance(last, dict):
                    continue
                headers = last.get("headers") if isinstance(last.get("headers"), dict) else {}
                summaries.append(
                    {
                        "thread_id": thread.get("id"),
                        "message_id": last.get("id"),
                        "from": headers.get("from"),
                        "to": headers.get("to"),
                        "subject": headers.get("subject"),
                        "date": headers.get("date"),
                        "snippet": last.get("snippet"),
                        "message_count": thread.get("message_count"),
                    }
                )
        return {"query": query, "summaries": summaries, "summary_count": len(summaries), "next_page_token": listed.get("next_page_token")}
    if name == "gmail_get_thread":
        return rt.gmail.get_thread(thread_id=str(payload["thread_id"]))
    if name == "gmail_get_message":
        return rt.gmail.get_message(message_id=str(payload["message_id"]))
    if name == "gmail_warehouse_search_chunks":
        return _tool_gmail_warehouse_search_chunks(rt, payload)
    if name == "gmail_warehouse_thread_brief":
        return _tool_gmail_warehouse_thread_brief(rt, payload)
    if name == "gmail_create_draft":
        return rt.gmail.create_draft(
            to=list(payload.get("to") or []),
            cc=list(payload.get("cc") or []) if payload.get("cc") is not None else None,
            bcc=list(payload.get("bcc") or []) if payload.get("bcc") is not None else None,
            subject=str(payload["subject"]),
            body_text=payload.get("body_text"),
            body_html=payload.get("body_html"),
            thread_id=payload.get("thread_id"),
            in_reply_to=payload.get("in_reply_to"),
            references=list(payload.get("references") or []) if payload.get("references") is not None else None,
        )
    if name == "gmail_send_draft":
        return rt.gmail.send_draft(draft_id=str(payload["draft_id"]))
    if name == "gmail_send_message":
        return rt.gmail.send_message(
            to=list(payload.get("to") or []),
            cc=list(payload.get("cc") or []) if payload.get("cc") is not None else None,
            bcc=list(payload.get("bcc") or []) if payload.get("bcc") is not None else None,
            subject=str(payload["subject"]),
            body_text=payload.get("body_text"),
            body_html=payload.get("body_html"),
            thread_id=payload.get("thread_id"),
            in_reply_to=payload.get("in_reply_to"),
            references=list(payload.get("references") or []) if payload.get("references") is not None else None,
        )
    if name == "gmail_modify_thread_labels":
        return rt.gmail.modify_thread_labels(
            thread_id=str(payload["thread_id"]),
            add_label_ids=list(payload.get("add_label_ids") or []) if payload.get("add_label_ids") is not None else None,
            remove_label_ids=list(payload.get("remove_label_ids") or [])
            if payload.get("remove_label_ids") is not None
            else None,
        )
    if name == "gmail_trash_thread":
        return rt.gmail.trash_thread(thread_id=str(payload["thread_id"]))
    if name == "people_search":
        return _tool_people_search(rt, payload, other_contacts=False)
    if name == "people_search_other_contacts":
        return _tool_people_search(rt, payload, other_contacts=True)
    if name == "people_status":
        return _tool_people_status(rt)
    if name == "gmail_turn_control":
        # Pass-through; interpreted by CLI. Keep deterministic.
        return dict(payload)

    raise ValueError(f"Unknown tool: {name}")
