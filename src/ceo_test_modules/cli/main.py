from __future__ import annotations

import datetime as dt
import json
import os
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import typer
from rich.console import Console
from rich.table import Table

from ceo_test_modules.util.env import load_dotenv

load_dotenv()

from ceo_test_modules.gcal_agent.prompt import append_system_prompt, build_base_system_prompt
from ceo_test_modules.gcal_agent.runner import GcalAgentRuntimeConfig, run_gcal_agent_turn
from ceo_test_modules.gmail_agent.prompt import append_system_prompt as append_gmail_system_prompt
from ceo_test_modules.gmail_agent.prompt import build_base_system_prompt as build_gmail_base_system_prompt
from ceo_test_modules.gmail_agent.runner import GmailAgentRuntimeConfig, run_gmail_agent_turn
from ceo_test_modules.gcal.auth import load_credentials
from ceo_test_modules.gcal.api import GCalClient
from ceo_test_modules.gcal.ingest import (
    append_jsonl as gcal_append_jsonl,
    iter_existing_event_ids,
    load_checkpoint as gcal_load_checkpoint,
    new_checkpoint as gcal_new_checkpoint,
    save_checkpoint as gcal_save_checkpoint,
)
from ceo_test_modules.gcal.warehouse import search_events as gcal_warehouse_search_events
from ceo_test_modules.gmail.api import GmailClient
from ceo_test_modules.gmail.attachment_text import extract_text_from_file, iter_attachment_manifest_records, load_gmail_message_metadata
from ceo_test_modules.gmail.attachments import list_attachments_from_normalized_message, sanitize_filename, write_attachment_raw_bytes
from ceo_test_modules.gmail.body import extract_message_bodies
from ceo_test_modules.gmail.extract import build_chunks_from_gmail_attachment_text_record, build_chunks_from_gmail_body_record, iter_jsonl_dicts
from ceo_test_modules.gmail.ingest import iter_existing_message_ids, load_checkpoint, new_checkpoint, save_checkpoint, append_jsonl
from ceo_test_modules.gmail.warehouse import search_chunks as gmail_warehouse_search_chunks
from ceo_test_modules.gmail.warehouse import thread_brief as gmail_warehouse_thread_brief
from ceo_test_modules.gmail.warehouse import threads_summary as gmail_warehouse_threads_summary
from ceo_test_modules.people.api import PeopleClient
from ceo_test_modules.people.segments import segment_members, segment_summary
from ceo_test_modules.people.store import PeopleStore
from ceo_test_modules.util.session import ConversationState, load_conversation_state, save_conversation_state
from ceo_test_modules.util.time import iso_to_utc_z
from ceo_test_modules.util.trace import JsonlTraceWriter, now_epoch_ms
from ceo_test_modules.workflows.common import enforce_test_recipients, format_meeting_time_human, normalize_emails
from ceo_test_modules.workflows.llm import extract_meeting_preference
from ceo_test_modules.workflows.nudge_log import append_nudge_log, should_send_nudge
from ceo_test_modules.workflows.slots import parse_freebusy_intervals, suggest_slots
from ceo_test_modules.gmail.reply import build_reply_plan
from ceo_test_modules.facts.extract_gcal import extract_facts_from_gcal_events
from ceo_test_modules.facts.extract_gmail import extract_facts_from_gmail_chunks
from ceo_test_modules.facts.jsonl import append_jsonl as facts_append_jsonl, iter_existing_ids as facts_iter_existing_ids


app = typer.Typer(no_args_is_help=True)


@app.callback()
def app_callback() -> None:
    """
    Deterministic Gmail + Google Calendar CLI modules, plus LLM-assisted helpers.

    Quick start (natural language):
      - Calendar: `ceo gcal ask "what does my calendar look like tomorrow?"`
      - Email:    `ceo gmail ask "summarize unread email from the last 2 days and propose replies"`

    Deterministic (repeatable testing):
      - `ceo gcal events list --date 2026-01-05`
      - `ceo gmail threads search "newer_than:7d is:unread" --max-results 20`

    Tip: module flags come before subcommands:
      - Good: `ceo gmail --format json threads search "newer_than:7d"`
      - Bad:  `ceo gmail threads search "newer_than:7d" --format json`
    """
    return

gcal_app = typer.Typer(no_args_is_help=True)
app.add_typer(gcal_app, name="gcal")
gcal_ingest_app = typer.Typer(no_args_is_help=True)
gcal_app.add_typer(gcal_ingest_app, name="ingest")
gcal_warehouse_app = typer.Typer(no_args_is_help=True)
gcal_app.add_typer(gcal_warehouse_app, name="warehouse")
gcal_extract_app = typer.Typer(no_args_is_help=True)
gcal_app.add_typer(gcal_extract_app, name="extract")
gmail_app = typer.Typer(no_args_is_help=True)
app.add_typer(gmail_app, name="gmail")
gmail_labels_app = typer.Typer(no_args_is_help=True)
gmail_app.add_typer(gmail_labels_app, name="labels")
gmail_threads_app = typer.Typer(no_args_is_help=True)
gmail_app.add_typer(gmail_threads_app, name="threads")
gmail_drafts_app = typer.Typer(no_args_is_help=True)
gmail_app.add_typer(gmail_drafts_app, name="drafts")
gmail_attachments_app = typer.Typer(no_args_is_help=True)
gmail_app.add_typer(gmail_attachments_app, name="attachments")
gmail_ingest_app = typer.Typer(no_args_is_help=True)
gmail_app.add_typer(gmail_ingest_app, name="ingest")
gmail_extract_app = typer.Typer(no_args_is_help=True)
gmail_app.add_typer(gmail_extract_app, name="extract")
gmail_warehouse_app = typer.Typer(no_args_is_help=True)
gmail_app.add_typer(gmail_warehouse_app, name="warehouse")
people_app = typer.Typer(no_args_is_help=True)
app.add_typer(people_app, name="people")
people_segments_app = typer.Typer(no_args_is_help=True)
people_app.add_typer(people_segments_app, name="segments")
workflow_app = typer.Typer(no_args_is_help=True)
app.add_typer(workflow_app, name="workflow")


@gcal_ingest_app.callback()
def gcal_ingest_callback() -> None:
    """
    Deterministic Calendar ingestion into the local warehouse.

    Examples:
      - Backfill 2y events: `ceo gcal ingest events --lookback-days 730 --max-events 5000`
      - Build People signals (no network): `ceo gcal ingest people .secrets/default/warehouse/gcal/events_v1.jsonl`
    """
    return


@gcal_warehouse_app.callback()
def gcal_warehouse_callback() -> None:
    """
    Query local Calendar warehouse artifacts (no network).

    Examples:
      - Search by keyword: `ceo gcal warehouse events-search "Project" --after 2025-01-01 --limit 20`
    """
    return


@gcal_extract_app.callback()
def gcal_extract_callback() -> None:
    """
    Deterministic extractions from Calendar warehouse data (no network).

    Examples:
      - Facts: `ceo gcal extract facts .secrets/default/warehouse/gcal/events_v1.jsonl`
    """
    return


@gmail_threads_app.callback()
def gmail_threads_callback() -> None:
    """
    Gmail thread operations.

    Examples:
      - Search: `ceo gmail threads search "newer_than:7d is:unread" --max-results 20`
      - Read:   `ceo gmail threads get <thread_id>`
      - Archive: `ceo gmail --yes threads labels <thread_id> --remove INBOX --remove UNREAD`
    """
    return


@gmail_drafts_app.callback()
def gmail_drafts_callback() -> None:
    """
    Gmail drafting + sending (write-gated).

    Examples:
      - Create: `ceo gmail --yes drafts create --to bryson96790@gmail.com --subject "Test" --body-text "Hello..."`
      - Reply:  `ceo gmail --yes drafts reply <thread_id> --body-text "Thanks — received."`
      - Send:   `ceo gmail --yes drafts send <draft_id>`
    """
    return


@gmail_attachments_app.callback()
def gmail_attachments_callback() -> None:
    """
    Gmail attachment tooling.

    Examples:
      - List: `ceo gmail attachments list <message_id>`
      - Download: `ceo gmail attachments download <message_id>`
      - Extract text (local): `ceo gmail attachments extract-text <message_id>`
    """
    return


@gmail_ingest_app.callback()
def gmail_ingest_callback() -> None:
    """
    Deterministic Gmail ingestion into the local warehouse.

    Examples:
      - Metadata (ids): `ceo gmail ingest messages "newer_than:730d" --max-messages 5000`
      - Bodies: `ceo gmail ingest bodies "newer_than:730d" --max-messages 2000 --max-chars 50000`
    """
    return


@gmail_extract_app.callback()
def gmail_extract_callback() -> None:
    """
    Deterministic extractions from Gmail warehouse data (no network).

    Examples:
      - Chunk bodies: `ceo gmail extract chunks .secrets/default/warehouse/gmail/message_bodies_v1.jsonl`
      - Facts: `ceo gmail extract facts .secrets/default/warehouse/gmail/chunks_v2.jsonl`
    """
    return


@gmail_warehouse_app.callback()
def gmail_warehouse_callback() -> None:
    """
    Query local Gmail warehouse artifacts (no network).

    Examples:
      - Search chunks: `ceo gmail warehouse chunks-search "vendor" --after 2025-01-01 --limit 20`
      - Thread brief:  `ceo gmail warehouse thread-brief <thread_id>`
      - Top threads:   `ceo gmail warehouse threads-summary --after 2025-01-01 --limit 50`
    """
    return


@people_segments_app.callback()
def people_segments_callback() -> None:
    """
    Simple contact segments built from local signals.

    Examples:
      - Summary: `ceo people segments summary --domain carbonrobotics.com`
      - Members: `ceo people segments members carbon_employees --domain carbonrobotics.com --limit 50`
    """
    return


ConsoleErr = Console(stderr=True)

_EMAIL_LIKE_CHARS = set("@")


def _env(name: str) -> str | None:
    v = os.getenv(name)
    return v if v else None


def _parse_hhmm_range(value: str) -> tuple[str, str]:
    parts = value.split("-")
    if len(parts) != 2:
        raise typer.BadParameter("Expected HH:MM-HH:MM")
    return parts[0].strip(), parts[1].strip()


def _parse_workweek(value: str) -> list[str]:
    value = value.strip()
    if value in ("Mon-Fri", "Mon-Fri "):
        return ["Mon", "Tue", "Wed", "Thu", "Fri"]
    if value == "Sun-Sat":
        return ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]
    if "-" in value:
        start, end = [p.strip() for p in value.split("-", 1)]
        order = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
        if start not in order or end not in order:
            raise typer.BadParameter("Expected e.g. Mon-Fri or Mon,Wed,Fri")
        s = order.index(start)
        e = order.index(end)
        if e < s:
            raise typer.BadParameter("Workweek range must be forward (e.g. Mon-Fri)")
        return order[s : e + 1]
    days = [d.strip() for d in value.split(",") if d.strip()]
    if not days:
        raise typer.BadParameter("Expected e.g. Mon-Fri or Mon,Wed,Fri")
    return days


def _rfc3339_for_date(*, date_s: str, time_zone: str) -> tuple[str, str]:
    tz = ZoneInfo(time_zone)
    day = dt.date.fromisoformat(date_s)
    start = dt.datetime.combine(day, dt.time(0, 0), tzinfo=tz)
    end = start + dt.timedelta(days=1)
    return start.isoformat(), end.isoformat()


def _safe_json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True)


def _emit(format: str, payload: dict[str, Any], *, json_indent: int = 0) -> None:
    if format == "json":
        if json_indent and json_indent > 0:
            typer.echo(json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=json_indent))
        else:
            typer.echo(_safe_json(payload))
        return

    if format == "text":
        assistant = payload.get("assistant_text")
        if isinstance(assistant, str) and assistant.strip():
            typer.echo(assistant.strip())
        else:
            typer.echo(_safe_json(payload))
        return

    if format == "pretty":
        _render_pretty(payload)
        return

    if format == "table":
        data = payload.get("data") or {}
        events = data.get("events") or []
        if not isinstance(events, list):
            typer.echo(_safe_json(payload))
            return
        table = Table(title="Calendar Events")
        table.add_column("Start")
        table.add_column("End")
        table.add_column("Summary")
        table.add_column("Status")
        table.add_column("Id")
        for e in events:
            if not isinstance(e, dict):
                continue
            table.add_row(
                str(e.get("start") or ""),
                str(e.get("end") or ""),
                str(e.get("summary") or ""),
                str(e.get("status") or ""),
                str(e.get("id") or ""),
            )
        Console().print(table)
        return

    raise typer.BadParameter("--format must be one of: json, text, table, pretty")


def _render_pretty(payload: dict[str, Any]) -> None:
    console = Console()
    intent = payload.get("intent")
    ok = payload.get("ok")
    tz = payload.get("time_zone")
    assistant = payload.get("assistant_text")
    errors = payload.get("errors") or []

    header = Table(show_header=False, box=None)
    header.add_row("ok", str(ok))
    header.add_row("intent", str(intent))
    header.add_row("time_zone", str(tz))
    console.print(header)

    if isinstance(errors, list) and errors:
        console.print()
        table = Table(title="Errors")
        table.add_column("Type")
        table.add_column("Message")
        for e in errors:
            if not isinstance(e, dict):
                continue
            table.add_row(str(e.get("type") or "error"), str(e.get("message") or ""))
        console.print(table)

    if isinstance(assistant, str) and assistant.strip():
        console.print()
        console.print(assistant.strip())

    data = payload.get("data") or {}
    if not isinstance(data, dict):
        return

    # Job-style summaries (ingest/export)
    job_keys = [
        "calendar_id",
        "time_min",
        "time_max",
        "out_path",
        "checkpoint_path",
        "resume",
        "dedupe",
        "page_size",
        "q",
        "fetched",
        "skipped_existing",
        "processed_events_from_api",
        "next_page_token",
        "input_path",
        "records_scanned",
    ]
    if any(k in data for k in job_keys):
        console.print()
        table = Table(title="Job Summary")
        table.add_column("Field")
        table.add_column("Value")
        for k in job_keys:
            if k in data:
                table.add_row(k, str(data.get(k)))
        console.print(table)

    people_status = data.get("people_status")
    if isinstance(people_status, dict) and people_status:
        console.print()
        table = Table(title="People Store")
        table.add_column("Path")
        table.add_column("Total")
        table.add_column("Latest Updated")
        table.add_column("Sources")
        sources_count = people_status.get("sources_count")
        sources_s = ""
        if isinstance(sources_count, dict):
            parts: list[str] = []
            for k in sorted(sources_count.keys()):
                v = sources_count.get(k)
                if isinstance(k, str) and k and isinstance(v, int):
                    parts.append(f"{k}={v}")
            sources_s = ",".join(parts)
        table.add_row(
            str(people_status.get("path") or ""),
            str(people_status.get("total") or 0),
            str(people_status.get("latest_updated_at") or ""),
            sources_s,
        )
        console.print(table)

    people_matches = data.get("people_matches") or []
    if isinstance(people_matches, list) and people_matches:
        console.print()
        table = Table(title="People Matches")
        table.add_column("Name")
        table.add_column("Email")
        table.add_column("Sources")
        for p in people_matches:
            if not isinstance(p, dict):
                continue
            sources = p.get("sources")
            sources_s = ",".join([s for s in sources if isinstance(s, str)]) if isinstance(sources, list) else ""
            table.add_row(str(p.get("display_name") or ""), str(p.get("email") or ""), sources_s)
        console.print(table)

    events = data.get("events") or []
    if isinstance(events, list) and events:
        console.print()
        table = Table(title="Events")
        table.add_column("Start")
        table.add_column("End")
        table.add_column("Summary")
        table.add_column("Organizer")
        table.add_column("Status")
        table.add_column("Meet/Location")
        for e in events:
            if not isinstance(e, dict):
                continue
            table.add_row(
                str(e.get("start") or ""),
                str(e.get("end") or ""),
                str(e.get("summary") or ""),
                str(e.get("organizer_email") or ""),
                str(e.get("status") or ""),
                str(e.get("meet_link") or e.get("location") or ""),
            )
        console.print(table)

    matches = data.get("matches") or []
    if isinstance(matches, list) and matches:
        console.print()
        table = Table(title=f"Warehouse Events ({len(matches)})")
        table.add_column("Start")
        table.add_column("End")
        table.add_column("Summary")
        table.add_column("Organizer")
        table.add_column("Status")
        table.add_column("Id")
        for e in matches[:50]:
            if not isinstance(e, dict):
                continue
            table.add_row(
                str(e.get("start") or ""),
                str(e.get("end") or ""),
                str(e.get("summary") or ""),
                str(e.get("organizer_email") or ""),
                str(e.get("status") or ""),
                str(e.get("id") or ""),
            )
        console.print(table)

    slots = data.get("suggested_slots") or []
    if isinstance(slots, list) and slots:
        console.print()
        table = Table(title="Suggested Slots")
        table.add_column("Start")
        table.add_column("End")
        for s in slots:
            if not isinstance(s, dict):
                continue
            table.add_row(str(s.get("start") or ""), str(s.get("end") or ""))
        console.print(table)

    unavailable = data.get("unavailable_calendars") or []
    if isinstance(unavailable, list) and unavailable:
        console.print()
        table = Table(title="Unavailable Calendars")
        table.add_column("Id")
        table.add_column("Error")
        for u in unavailable:
            if not isinstance(u, dict):
                continue
            err = u.get("error")
            msg = err.get("message") if isinstance(err, dict) else ""
            table.add_row(str(u.get("id") or ""), str(msg or ""))
        console.print(table)

    conflicts = data.get("conflicts") or []
    if isinstance(conflicts, list) and conflicts:
        console.print()
        table = Table(title="Conflicts")
        table.add_column("Start")
        table.add_column("End")
        table.add_column("Summary")
        table.add_column("Status")
        for e in conflicts:
            if not isinstance(e, dict):
                continue
            table.add_row(
                str(e.get("start") or ""),
                str(e.get("end") or ""),
                str(e.get("summary") or ""),
                str(e.get("status") or ""),
            )
        console.print(table)

    batch_create = data.get("batch_create")
    if isinstance(batch_create, dict) and isinstance(batch_create.get("summary"), dict):
        console.print()
        console.print(f"Batch create: {batch_create['summary']}")

    batch_patch = data.get("batch_patch")
    if isinstance(batch_patch, dict) and isinstance(batch_patch.get("summary"), dict):
        console.print()
        console.print(f"Batch patch: {batch_patch['summary']}")

    batch_delete = data.get("batch_delete")
    if isinstance(batch_delete, dict) and isinstance(batch_delete.get("summary"), dict):
        console.print()
        console.print(f"Batch delete: {batch_delete['summary']}")

    turn_control = data.get("turn_control")
    if isinstance(turn_control, dict):
        if turn_control.get("state") == "needs_input" and isinstance(turn_control.get("follow_up_question"), str):
            console.print()
            console.print(f"Follow-up needed: {turn_control['follow_up_question']}")


def _emit_gmail(format: str, payload: dict[str, Any], *, json_indent: int = 0) -> None:
    if format == "json":
        if json_indent and json_indent > 0:
            typer.echo(json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=json_indent))
        else:
            typer.echo(_safe_json(payload))
        return

    if format == "text":
        assistant = payload.get("assistant_text")
        if isinstance(assistant, str) and assistant.strip():
            typer.echo(assistant.strip())
        else:
            typer.echo(_safe_json(payload))
        return

    if format == "pretty":
        _render_pretty_gmail(payload)
        return

    raise typer.BadParameter("--format must be one of: json, text, pretty")


def _render_pretty_gmail(payload: dict[str, Any]) -> None:
    console = Console()
    intent = payload.get("intent")
    ok = payload.get("ok")
    tz = payload.get("time_zone")
    assistant = payload.get("assistant_text")
    errors = payload.get("errors") or []

    header = Table(show_header=False, box=None)
    header.add_row("ok", str(ok))
    header.add_row("intent", str(intent))
    header.add_row("time_zone", str(tz))
    console.print(header)

    if isinstance(errors, list) and errors:
        console.print()
        table = Table(title="Errors")
        table.add_column("Type")
        table.add_column("Message")
        for e in errors:
            if not isinstance(e, dict):
                continue
            table.add_row(str(e.get("type") or "error"), str(e.get("message") or ""))
        console.print(table)

    if isinstance(assistant, str) and assistant.strip():
        console.print()
        console.print(assistant.strip())

    data = payload.get("data") or {}
    if not isinstance(data, dict):
        return

    people_matches = data.get("people_matches") or []
    if isinstance(people_matches, list) and people_matches:
        console.print()
        table = Table(title="People Matches")
        table.add_column("Name")
        table.add_column("Email")
        table.add_column("Sources")
        for p in people_matches:
            if not isinstance(p, dict):
                continue
            sources = p.get("sources")
            sources_s = ",".join([s for s in sources if isinstance(s, str)]) if isinstance(sources, list) else ""
            table.add_row(str(p.get("display_name") or ""), str(p.get("email") or ""), sources_s)
        console.print(table)

    labels = data.get("labels") or []
    if isinstance(labels, list) and labels:
        console.print()
        table = Table(title="Labels")
        table.add_column("Id")
        table.add_column("Name")
        table.add_column("Type")
        for l in labels:
            if not isinstance(l, dict):
                continue
            table.add_row(str(l.get("id") or ""), str(l.get("name") or ""), str(l.get("type") or ""))
        console.print(table)

    attachments = data.get("attachments") or []
    if isinstance(attachments, list) and attachments:
        console.print()
        table = Table(title=f"Attachments ({len(attachments)})")
        table.add_column("Filename")
        table.add_column("Mime")
        table.add_column("Size")
        table.add_column("Attachment Id")
        for a in attachments:
            if not isinstance(a, dict):
                continue
            table.add_row(
                str(a.get("filename") or ""),
                str(a.get("mime_type") or ""),
                str(a.get("size") or ""),
                str(a.get("attachment_id") or ""),
            )
        console.print(table)

    threads = data.get("threads") or []
    if isinstance(threads, list) and threads:
        console.print()
        table = Table(title="Threads")
        table.add_column("Id")
        table.add_column("Thread Id")
        for t in threads:
            if not isinstance(t, dict):
                continue
            table.add_row(str(t.get("id") or ""), str(t.get("thread_id") or ""))
        console.print(table)

    summaries = data.get("thread_summaries") or []
    if isinstance(summaries, list) and summaries:
        console.print()
        table = Table(title=f"Thread Summaries ({len(summaries)})")
        table.add_column("From")
        table.add_column("Subject")
        table.add_column("Date")
        table.add_column("Snippet")
        table.add_column("Thread Id")
        table.add_column("Message Id")
        for s in summaries:
            if not isinstance(s, dict):
                continue
            table.add_row(
                str(s.get("from") or ""),
                str(s.get("subject") or ""),
                str(s.get("date") or ""),
                str(s.get("snippet") or ""),
                str(s.get("thread_id") or ""),
                str(s.get("message_id") or ""),
            )
        console.print(table)

    chunk_hits = data.get("hits")
    if isinstance(chunk_hits, list) and chunk_hits:
        console.print()
        table = Table(title=f"Chunk Hits ({len(chunk_hits)})")
        table.add_column("Score")
        table.add_column("When")
        table.add_column("From")
        table.add_column("Subject")
        table.add_column("Chunk Id")
        for h in chunk_hits[:50]:
            if not isinstance(h, dict):
                continue
            table.add_row(
                str(h.get("score") or ""),
                str(h.get("internal_date") or ""),
                str(h.get("from_email") or ""),
                str(h.get("subject") or ""),
                str(h.get("id") or ""),
            )
        console.print(table)

    threads_wh = data.get("threads")
    if isinstance(threads_wh, list) and threads_wh and all(isinstance(t, dict) and "chunk_count" in t for t in threads_wh):
        console.print()
        table = Table(title=f"Threads Summary ({len(threads_wh)})")
        table.add_column("Last")
        table.add_column("Msgs")
        table.add_column("Chunks")
        table.add_column("Thread Id")
        for t in threads_wh[:50]:
            if not isinstance(t, dict):
                continue
            table.add_row(
                str(t.get("last_internal_date") or ""),
                str(t.get("message_count") or ""),
                str(t.get("chunk_count") or ""),
                str(t.get("thread_id") or ""),
            )
        console.print(table)

    if isinstance(data, dict) and data.get("thread_id") and isinstance(data.get("message_count"), int) and isinstance(data.get("participants"), list):
        console.print()
        table = Table(title="Thread Brief")
        table.add_column("Field")
        table.add_column("Value")
        table.add_row("thread_id", str(data.get("thread_id") or ""))
        table.add_row("message_count", str(data.get("message_count") or 0))
        table.add_row("last_internal_date", str(data.get("last_internal_date") or ""))
        table.add_row("messages_with_attachments", str(data.get("messages_with_attachments") or 0))
        table.add_row("participants", ", ".join([p for p in data.get("participants") if isinstance(p, str)])[:2000])
        console.print(table)

    thread = data.get("thread")
    if isinstance(thread, dict):
        msgs = thread.get("messages") or []
        if isinstance(msgs, list) and msgs:
            console.print()
            table = Table(title=f"Thread Messages ({len(msgs)})")
            table.add_column("From")
            table.add_column("To")
            table.add_column("Subject")
            table.add_column("Date")
            table.add_column("Snippet")
            table.add_column("Message Id")
            for m in msgs:
                if not isinstance(m, dict):
                    continue
                headers = m.get("headers") if isinstance(m.get("headers"), dict) else {}
                table.add_row(
                    str(headers.get("from") or ""),
                    str(headers.get("to") or ""),
                    str(headers.get("subject") or ""),
                    str(headers.get("date") or ""),
                    str(m.get("snippet") or ""),
                    str(m.get("id") or ""),
                )
            console.print(table)

    sent = data.get("sent_message")
    if isinstance(sent, dict):
        headers = sent.get("headers") if isinstance(sent.get("headers"), dict) else {}
        console.print()
        table = Table(title="Sent Message")
        table.add_column("Field")
        table.add_column("Value")
        table.add_row("to", str(headers.get("to") or ""))
        table.add_row("subject", str(headers.get("subject") or ""))
        table.add_row("id", str(sent.get("id") or ""))
        table.add_row("thread_id", str(sent.get("thread_id") or ""))
        console.print(table)

    # Job-style summaries (ingest/extract)
    job_keys = [
        "query",
        "input_path",
        "out_path",
        "checkpoint_path",
        "resume",
        "dedupe",
        "page_size",
        "include_spam_trash",
        "max_chars",
        "max_messages",
        "fetched",
        "skipped_existing",
        "processed_messages_from_api",
        "next_page_token",
        "max_records",
        "max_chunks",
        "max_chars_per_chunk",
        "records_scanned",
        "chunks_emitted",
        "chunks_skipped_existing",
    ]
    if any(k in data for k in job_keys):
        console.print()
        table = Table(title="Job Summary")
        table.add_column("Field")
        table.add_column("Value")
        for k in job_keys:
            if k in data:
                table.add_row(k, str(data.get(k)))
        console.print(table)

    tc = data.get("turn_control")
    if isinstance(tc, dict) and tc.get("state") == "needs_input" and isinstance(tc.get("follow_up_question"), str):
        console.print()
        console.print(f"Follow-up needed: {tc['follow_up_question']}")


def _emit_people(format: str, payload: dict[str, Any], *, json_indent: int = 0) -> None:
    if format == "json":
        if json_indent and json_indent > 0:
            typer.echo(json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=json_indent))
        else:
            typer.echo(_safe_json(payload))
        return
    if format == "pretty":
        _render_pretty_people(payload)
        return
    raise typer.BadParameter("--format must be one of: json, pretty")


def _render_pretty_people(payload: dict[str, Any]) -> None:
    console = Console()
    ok = payload.get("ok")
    command = payload.get("command")
    errors = payload.get("errors") or []
    data = payload.get("data") or {}

    header = Table(show_header=False, box=None)
    header.add_row("ok", str(ok))
    header.add_row("command", str(command))
    console.print(header)

    if isinstance(errors, list) and errors:
        console.print()
        table = Table(title="Errors")
        table.add_column("Type")
        table.add_column("Message")
        for e in errors:
            if not isinstance(e, dict):
                continue
            table.add_row(str(e.get("type") or "error"), str(e.get("message") or ""))
        console.print(table)

    if not isinstance(data, dict):
        return

    stats = data.get("stats")
    if isinstance(stats, dict):
        console.print()
        table = Table(title="People Store")
        table.add_column("Path")
        table.add_column("Total")
        table.add_column("Latest Updated")
        table.add_column("Sources")
        sources_count = stats.get("sources_count")
        sources_s = ""
        if isinstance(sources_count, dict):
            parts: list[str] = []
            for k in sorted(sources_count.keys()):
                v = sources_count.get(k)
                if isinstance(k, str) and k and isinstance(v, int):
                    parts.append(f"{k}={v}")
            sources_s = ",".join(parts)
        table.add_row(
            str(stats.get("path") or ""),
            str(stats.get("total") or 0),
            str(stats.get("latest_updated_at") or ""),
            sources_s,
        )
        console.print(table)

    # Command-specific summaries (pretty mode)
    if isinstance(data, dict):
        if command == "people_sync":
            synced_contacts = data.get("synced_contacts")
            synced_other = data.get("synced_other_contacts")
            pages_contacts = data.get("pages_contacts")
            pages_other = data.get("pages_other_contacts")
            if any(v is not None for v in (synced_contacts, synced_other, pages_contacts, pages_other)):
                console.print()
                t = Table(title="Sync Summary")
                t.add_column("Field")
                t.add_column("Value")
                t.add_row("synced_contacts", str(synced_contacts or 0))
                t.add_row("pages_contacts", str(pages_contacts or 0))
                t.add_row("synced_other_contacts", str(synced_other or 0))
                t.add_row("pages_other_contacts", str(pages_other or 0))
                console.print(t)

        if command == "people_ingest_calendar":
            console.print()
            t = Table(title="Calendar Ingest")
            t.add_column("Field")
            t.add_column("Value")
            for k in (
                "calendar_id",
                "time_zone",
                "lookback_days",
                "time_min_rfc3339",
                "time_max_rfc3339",
                "pages",
                "events_scanned",
                "unique_emails_seen",
            ):
                if k in data:
                    t.add_row(k, str(data.get(k) or ""))
            console.print(t)

        if command == "people_segments_summary":
            segments = data.get("segments")
            if isinstance(segments, dict):
                console.print()
                t = Table(title="Segments Summary")
                t.add_column("Segment")
                t.add_column("Count")
                for k in sorted(segments.keys()):
                    v = segments.get(k)
                    if isinstance(k, str) and isinstance(v, int):
                        t.add_row(k, str(v))
                console.print(t)

        if command == "people_segments_members":
            members = data.get("members")
            if isinstance(members, list):
                console.print()
                t = Table(title=f"Segment Members: {data.get('segment')}")
                t.add_column("Name")
                t.add_column("Email")
                t.add_column("Sources")
                t.add_column("Last Calendar Seen")
                t.add_column("Next Calendar Event")
                for p in members:
                    if not isinstance(p, dict):
                        continue
                    sources = p.get("sources")
                    sources_s = ",".join([s for s in sources if isinstance(s, str)]) if isinstance(sources, list) else ""
                    t.add_row(
                        str(p.get("display_name") or ""),
                        str(p.get("email") or ""),
                        sources_s,
                        str(p.get("last_calendar_seen_at") or ""),
                        str(p.get("next_calendar_event_at") or ""),
                    )
                console.print(t)

    matches = data.get("matches") or []
    if isinstance(matches, list) and matches:
        console.print()
        table = Table(title="People Matches")
        table.add_column("Name")
        table.add_column("Email")
        table.add_column("Sources")
        for p in matches:
            if not isinstance(p, dict):
                continue
            sources = p.get("sources")
            sources_s = ",".join([s for s in sources if isinstance(s, str)]) if isinstance(sources, list) else ""
            table.add_row(str(p.get("display_name") or ""), str(p.get("email") or ""), sources_s)
        console.print(table)


def _intent_from_tools(tool_calls: list[dict[str, Any]]) -> str:
    names = [c.get("name") for c in tool_calls if isinstance(c.get("name"), str)]
    if any(n in ("gcal_delete_event", "gcal_batch_delete_events") for n in names):
        return "delete_event"
    if any(
        n
        in (
            "gcal_patch_event",
            "gcal_batch_patch_events",
            "gcal_add_google_meet",
            "gcal_add_attendees",
            "gcal_set_visibility",
            "gcal_set_reminder",
            "gcal_set_title",
            "gcal_set_description",
            "gcal_set_location",
            "gcal_set_transparency",
            "gcal_set_color",
            "gcal_set_guest_permissions",
            "gcal_notify_attendees",
        )
        for n in names
    ):
        return "update_event"
    if any(n in ("gcal_create_event", "gcal_batch_create_events") for n in names):
        return "create_event"
    if "gcal_suggest_slots" in names:
        return "suggest_slots"
    if any(n in ("gcal_list_events", "gcal_get_event", "gcal_search_events") for n in names):
        return "list_schedule"
    return "unknown"

def _is_generic_assistant_text(text: str) -> bool:
    t = " ".join((text or "").strip().lower().split())
    if not t:
        return True
    return t in {
        "anything else i can help with?",
        "anything else i can help with",
        "anything else?",
        "anything else",
    }


def _assistant_text_has_email(text: str) -> bool:
    # Minimal heuristic: if there is an '@' at all, assume there's an email-like string.
    # This avoids regex complexity and is good enough for guarding "missing people result" cases.
    return any(ch in _EMAIL_LIKE_CHARS for ch in (text or ""))


def _summarize_people_matches(people_matches: list[dict[str, Any]], *, max_items: int = 5) -> str:
    items: list[tuple[str, str]] = []
    for p in people_matches:
        if not isinstance(p, dict):
            continue
        email = p.get("email")
        if not isinstance(email, str) or not email.strip():
            continue
        name = p.get("display_name")
        label = name.strip() if isinstance(name, str) and name.strip() else email.strip()
        items.append((label, email.strip()))

    if not items:
        return ""

    items = items[: max(1, min(int(max_items), 10))]
    if len(items) == 1:
        label, email = items[0]
        if label == email:
            return f"Found: {email}"
        return f"Found: {label} — {email}"

    lines = ["I found these matches:"]
    for i, (label, email) in enumerate(items, start=1):
        if label == email:
            lines.append(f"{i}. {email}")
        else:
            lines.append(f"{i}. {label} — {email}")
    return "\n".join(lines)


def _summarize_events(events: list[dict[str, Any]], *, max_items: int = 10) -> str:
    items: list[str] = []
    for e in events:
        if not isinstance(e, dict):
            continue
        start = e.get("start")
        end = e.get("end")
        summary = e.get("summary")
        if isinstance(summary, str) and summary.strip():
            title = summary.strip()
        else:
            title = "(No title)"
        s = str(start) if start is not None else ""
        en = str(end) if end is not None else ""
        if s or en:
            items.append(f"- {s} → {en}: {title}")
        else:
            items.append(f"- {title}")
        if len(items) >= max(1, min(int(max_items), 50)):
            break
    if not items:
        return ""
    return "Here are the relevant events:\n" + "\n".join(items)


def _summarize_slots(slots: list[dict[str, Any]], *, max_items: int = 5) -> str:
    items: list[str] = []
    for s in slots:
        if not isinstance(s, dict):
            continue
        start = s.get("start")
        end = s.get("end")
        if start is None and end is None:
            continue
        items.append(f"- {start} → {end}")
        if len(items) >= max(1, min(int(max_items), 20)):
            break
    if not items:
        return ""
    return "Suggested slots:\n" + "\n".join(items)


def _ensure_assistant_text_integrity(*, assistant_text: str, data: dict[str, Any]) -> str:
    """
    Deterministic guardrail: if the model returns a generic "Anything else?" style response
    while tool results contain actionable data, inject a minimal summary so the CLI is useful.
    """
    if not _is_generic_assistant_text(assistant_text):
        # Still patch in missing people matches if the user-visible text doesn't include any email-like content.
        people_matches = data.get("people_matches")
        if isinstance(people_matches, list) and people_matches and not _assistant_text_has_email(assistant_text):
            people_summary = _summarize_people_matches([p for p in people_matches if isinstance(p, dict)])
            if people_summary:
                return people_summary + "\n\n" + assistant_text.strip()
        return assistant_text

    parts: list[str] = []

    people_matches = data.get("people_matches")
    if isinstance(people_matches, list) and people_matches:
        people_summary = _summarize_people_matches([p for p in people_matches if isinstance(p, dict)])
        if people_summary:
            parts.append(people_summary)

    conflicts = data.get("conflicts")
    if isinstance(conflicts, list) and conflicts:
        conflicts_summary = _summarize_events([e for e in conflicts if isinstance(e, dict)], max_items=5)
        if conflicts_summary:
            parts.append("Conflicts found:\n" + "\n".join(conflicts_summary.splitlines()[1:]))

    slots = data.get("suggested_slots")
    if isinstance(slots, list) and slots:
        slots_summary = _summarize_slots([s for s in slots if isinstance(s, dict)])
        if slots_summary:
            parts.append(slots_summary)

    events = data.get("events")
    if isinstance(events, list) and events:
        events_summary = _summarize_events([e for e in events if isinstance(e, dict)], max_items=10)
        if events_summary:
            parts.append(events_summary)

    created = data.get("created_event")
    if isinstance(created, dict):
        s = created.get("start")
        en = created.get("end")
        summary = created.get("summary")
        meet = created.get("meet_link")
        line = f"Created event: {summary or '(No title)'}"
        if s or en:
            line += f" ({s} → {en})"
        if isinstance(meet, str) and meet.strip():
            line += f" — Meet: {meet.strip()}"
        parts.append(line)

    if parts:
        return "\n\n".join([p for p in parts if p.strip()]) + "\n\nAnything else I can help with?"

    return assistant_text

def _build_chat_response(
    *,
    conversation_id: str,
    turn_id: int,
    user_input: str,
    assistant_text: str,
    time_zone: str,
    tool_calls: list[dict[str, Any]],
    tool_results: list[dict[str, Any]],
) -> dict[str, Any]:
    actions: list[dict[str, Any]] = []
    data: dict[str, Any] = {"events": [], "suggested_slots": [], "notes": []}
    errors: list[dict[str, Any]] = []

    result_ref_by_tool_use_id: dict[str, str] = {}
    for i, tr in enumerate(tool_results, start=1):
        tool_use_id = tr.get("tool_use_id")
        if isinstance(tool_use_id, str):
            result_ref_by_tool_use_id[tool_use_id] = f"tool_result_{i}"

    call_by_tool_use_id: dict[str, dict[str, Any]] = {}
    for call in tool_calls:
        tool_use_id = call.get("tool_use_id")
        if isinstance(tool_use_id, str):
            call_by_tool_use_id[tool_use_id] = call
        actions.append(
            {
                "type": "tool_call",
                "tool": call.get("name"),
                "input": call.get("input"),
                "result_ref": result_ref_by_tool_use_id.get(tool_use_id, None),
            }
        )

    # If the model tried an update tool, failed, and then succeeded on the same target,
    # don't treat the earlier attempt as a user-visible failure (trace still captures it).
    recovered_error_tool_use_ids: set[str] = set()
    successful_targets_by_tool: set[tuple[str, str]] = set()
    for tr in tool_results:
        if tr.get("is_error") is True:
            continue
        name = tr.get("name")
        tool_use_id = tr.get("tool_use_id")
        call = call_by_tool_use_id.get(tool_use_id) if isinstance(tool_use_id, str) else None
        if not isinstance(name, str) or not isinstance(call, dict):
            continue
        inp = call.get("input")
        if isinstance(inp, dict) and isinstance(inp.get("event_id"), str):
            successful_targets_by_tool.add((name, inp["event_id"]))

    for tr in tool_results:
        if tr.get("is_error") is not True:
            continue
        name = tr.get("name")
        tool_use_id = tr.get("tool_use_id")
        call = call_by_tool_use_id.get(tool_use_id) if isinstance(tool_use_id, str) else None
        if not isinstance(name, str) or not isinstance(call, dict):
            continue
        inp = call.get("input")
        if isinstance(inp, dict) and isinstance(inp.get("event_id"), str):
            if (name, inp["event_id"]) in successful_targets_by_tool and isinstance(tool_use_id, str):
                recovered_error_tool_use_ids.add(tool_use_id)

    for tr in tool_results:
        out = tr.get("output")
        tool_name = tr.get("name")
        if tr.get("is_error") is True and isinstance(out, dict):
            tool_use_id = tr.get("tool_use_id")
            if isinstance(tool_use_id, str) and tool_use_id in recovered_error_tool_use_ids:
                data.setdefault("notes", []).append("Recovered from an intermediate tool error during execution.")
                continue
            errors.append(out.get("error") if isinstance(out.get("error"), dict) else {"message": "tool_error"})
            continue
        if not isinstance(out, dict):
            continue

        if isinstance(out.get("events"), list):
            data["events"] = out["events"]
        if tool_name == "gcal_search_events" and isinstance(out.get("matches"), list):
            if not data["events"]:
                data["events"] = out["matches"]
            data["match_count"] = out.get("match_count")
        if tool_name == "people_search" and isinstance(out.get("matches"), list):
            data["people_matches"] = out["matches"]
            data["people_match_count"] = out.get("match_count")
            if isinstance(out.get("notes"), list):
                data.setdefault("notes", []).extend(out.get("notes") or [])
        if tool_name == "people_status" and isinstance(out.get("ok"), bool):
            data["people_status"] = out
        if isinstance(out.get("event"), dict):
            data["events"] = [out["event"]]
        if isinstance(out.get("suggested_slots"), list):
            data["suggested_slots"] = out["suggested_slots"]
        if isinstance(out.get("calendars_considered"), list):
            data["calendars_considered"] = out.get("calendars_considered")
        if isinstance(out.get("unavailable_calendars"), list):
            data["unavailable_calendars"] = out.get("unavailable_calendars")
        if isinstance(out.get("calendars"), list):
            data["calendars"] = out.get("calendars")
        if tool_name == "people_sync_contacts" and isinstance(out.get("ok"), bool):
            data["people_sync"] = out
        if isinstance(out.get("created_event"), dict):
            data["created_event"] = out["created_event"]
        if isinstance(out.get("before"), dict) and isinstance(out.get("after"), dict):
            data["updated_event_before"] = out["before"]
            data["updated_event_after"] = out["after"]
        if isinstance(out.get("after"), dict) and isinstance(out.get("after", {}).get("meet_link"), str):
            data["meet_link"] = out["after"]["meet_link"]
        if out.get("deleted") is True and isinstance(out.get("event_id"), str):
            data.setdefault("deleted", []).append({"id": out["event_id"]})
        if isinstance(out.get("results"), list) and isinstance(out.get("summary"), dict):
            if tr.get("name") == "gcal_batch_delete_events":
                data["batch_delete"] = {"results": out["results"], "summary": out["summary"]}
            if tr.get("name") == "gcal_batch_create_events":
                data["batch_create"] = {"results": out["results"], "summary": out["summary"]}
            if tr.get("name") == "gcal_batch_patch_events":
                data["batch_patch"] = {"results": out["results"], "summary": out["summary"]}
        if isinstance(out.get("conflicts"), list):
            data["conflicts"] = out.get("conflicts")
            data["conflict_count"] = out.get("conflict_count")
            data["conflict_window"] = out.get("window")
        if tr.get("name") == "gcal_turn_control":
            data["turn_control"] = out

    intent = _intent_from_tools(tool_calls)
    if isinstance(data.get("turn_control"), dict):
        tc_intent = data["turn_control"].get("intent")
        if isinstance(tc_intent, str) and tc_intent:
            intent = tc_intent

    assistant_text_final = _ensure_assistant_text_integrity(assistant_text=assistant_text, data=data)

    return {
        "ok": len(errors) == 0,
        "conversation_id": conversation_id,
        "turn_id": turn_id,
        "intent": intent,
        "assistant_text": assistant_text_final,
        "time_zone": time_zone,
        "actions": actions,
        "data": data,
        "errors": errors,
    }


def _gmail_intent_from_tools(tool_calls: list[dict[str, Any]]) -> str:
    names = [c.get("name") for c in tool_calls if isinstance(c.get("name"), str)]
    if any(n in ("gmail_send_draft", "gmail_send_message") for n in names):
        return "send_email"
    if "gmail_create_draft" in names:
        return "draft_email"
    if any(n in ("gmail_modify_thread_labels", "gmail_trash_thread") for n in names):
        return "label"
    if any(n in ("gmail_get_thread", "gmail_get_message") for n in names):
        return "read_thread"
    if "gmail_search_threads" in names:
        return "search"
    return "unknown"


def _summarize_gmail_thread(thread: dict[str, Any]) -> str:
    messages = thread.get("messages") or []
    if not isinstance(messages, list) or not messages:
        return ""
    # Show the latest (last) message header summary when possible.
    last = messages[-1] if isinstance(messages[-1], dict) else None
    if not isinstance(last, dict):
        return ""
    headers = last.get("headers")
    if not isinstance(headers, dict):
        headers = {}
    subj = headers.get("subject") or "(No subject)"
    frm = headers.get("from") or ""
    snippet = last.get("snippet") or ""
    line = f"Latest message: {subj}"
    if frm:
        line += f" (from {frm})"
    if snippet:
        line += f"\nSnippet: {snippet}"
    return line


def _ensure_gmail_assistant_text_integrity(*, assistant_text: str, data: dict[str, Any]) -> str:
    if not _is_generic_assistant_text(assistant_text):
        people_matches = data.get("people_matches")
        if isinstance(people_matches, list) and people_matches and not _assistant_text_has_email(assistant_text):
            people_summary = _summarize_people_matches([p for p in people_matches if isinstance(p, dict)])
            if people_summary:
                return people_summary + "\n\n" + assistant_text.strip()
        return assistant_text

    parts: list[str] = []

    people_matches = data.get("people_matches")
    if isinstance(people_matches, list) and people_matches:
        people_summary = _summarize_people_matches([p for p in people_matches if isinstance(p, dict)])
        if people_summary:
            parts.append(people_summary)

    labels = data.get("labels")
    if isinstance(labels, list) and labels:
        parts.append(f"Labels returned: {len(labels)}")

    threads = data.get("threads")
    if isinstance(threads, list) and threads:
        parts.append(f"Threads returned: {len(threads)}")

    thread = data.get("thread")
    if isinstance(thread, dict):
        summary = _summarize_gmail_thread(thread)
        if summary:
            parts.append(summary)

    sent = data.get("sent_message")
    if isinstance(sent, dict):
        headers = sent.get("headers") if isinstance(sent.get("headers"), dict) else {}
        parts.append(f"Sent: {headers.get('subject') or '(No subject)'} to {headers.get('to') or ''}".strip())

    if parts:
        return "\n\n".join(parts) + "\n\nAnything else I can help with?"
    return assistant_text


def _build_gmail_chat_response(
    *,
    conversation_id: str,
    turn_id: int,
    user_input: str,
    assistant_text: str,
    time_zone: str,
    tool_calls: list[dict[str, Any]],
    tool_results: list[dict[str, Any]],
) -> dict[str, Any]:
    actions: list[dict[str, Any]] = []
    data: dict[str, Any] = {"notes": []}
    errors: list[dict[str, Any]] = []

    result_ref_by_tool_use_id: dict[str, str] = {}
    for i, tr in enumerate(tool_results, start=1):
        tool_use_id = tr.get("tool_use_id")
        if isinstance(tool_use_id, str):
            result_ref_by_tool_use_id[tool_use_id] = f"tool_result_{i}"

    for call in tool_calls:
        tool_use_id = call.get("tool_use_id")
        actions.append(
            {
                "type": "tool_call",
                "tool": call.get("name"),
                "input": call.get("input"),
                "result_ref": result_ref_by_tool_use_id.get(tool_use_id, None) if isinstance(tool_use_id, str) else None,
            }
        )

    for tr in tool_results:
        out = tr.get("output")
        tool_name = tr.get("name")
        if tr.get("is_error") is True and isinstance(out, dict):
            errors.append(out.get("error") if isinstance(out.get("error"), dict) else {"message": "tool_error"})
            continue
        if not isinstance(out, dict):
            continue

        if tool_name == "gmail_list_labels" and isinstance(out.get("labels"), list):
            data["labels"] = out.get("labels")
        if tool_name == "gmail_search_threads" and isinstance(out.get("threads"), list):
            data["threads"] = out.get("threads")
            if isinstance(out.get("next_page_token"), str):
                data["next_page_token"] = out.get("next_page_token")
        if tool_name == "gmail_search_thread_summaries" and isinstance(out.get("summaries"), list):
            data["thread_summaries"] = out.get("summaries")
            data["thread_summary_count"] = out.get("summary_count")
            if isinstance(out.get("next_page_token"), str):
                data["next_page_token"] = out.get("next_page_token")
        if tool_name == "gmail_get_thread" and isinstance(out.get("thread"), dict):
            data["thread"] = out.get("thread")
        if tool_name == "gmail_get_message" and isinstance(out.get("message"), dict):
            data["message"] = out.get("message")
        if tool_name == "gmail_create_draft":
            if isinstance(out.get("draft_id"), str):
                data["draft_id"] = out.get("draft_id")
            if isinstance(out.get("message"), dict):
                data["draft_message"] = out.get("message")
        if tool_name in ("gmail_send_draft", "gmail_send_message") and isinstance(out.get("sent_message"), dict):
            data["sent_message"] = out.get("sent_message")
        if tool_name in ("gmail_modify_thread_labels", "gmail_trash_thread") and isinstance(out.get("ok"), bool):
            data.setdefault("actions_result", []).append(out)
        if tool_name == "people_search" and isinstance(out.get("matches"), list):
            data["people_matches"] = out.get("matches")
            data["people_match_count"] = out.get("match_count")
            if isinstance(out.get("notes"), list):
                data.setdefault("notes", []).extend(out.get("notes") or [])
        if tool_name == "people_search_other_contacts" and isinstance(out.get("matches"), list):
            data["people_matches"] = out.get("matches")
            data["people_match_count"] = out.get("match_count")
            if isinstance(out.get("notes"), list):
                data.setdefault("notes", []).extend(out.get("notes") or [])
        if tool_name == "people_status" and isinstance(out.get("ok"), bool):
            data["people_status"] = out
        if tool_name == "gmail_turn_control":
            data["turn_control"] = out

    intent = _gmail_intent_from_tools(tool_calls)
    if isinstance(data.get("turn_control"), dict):
        tc_intent = data["turn_control"].get("intent")
        if isinstance(tc_intent, str) and tc_intent:
            intent = tc_intent

    assistant_text_final = _ensure_gmail_assistant_text_integrity(assistant_text=assistant_text, data=data)
    return {
        "ok": len(errors) == 0,
        "conversation_id": conversation_id,
        "turn_id": turn_id,
        "intent": intent,
        "assistant_text": assistant_text_final,
        "time_zone": time_zone,
        "actions": actions,
        "data": data,
        "errors": errors,
    }


def _default_turn_control() -> dict[str, Any]:
    return {"state": "ready", "follow_up_question": None, "suggested_quick_replies": [], "end_session": False}


def _infer_turn_control_from_text(assistant_text: str) -> dict[str, Any]:
    text = assistant_text.strip().lower()
    if text in {"no", "nope", "all set", "done", "nothing else"}:
        return {"state": "done", "follow_up_question": None, "suggested_quick_replies": [], "end_session": True}
    if assistant_text.strip().endswith("?"):
        return {
            "state": "needs_input",
            "follow_up_question": assistant_text.strip(),
            "suggested_quick_replies": [],
            "end_session": False,
        }
    return _default_turn_control()


def _assistant_already_asked_anything_else(assistant_text: str) -> bool:
    t = assistant_text.strip().lower()
    if not t:
        return False
    return any(
        phrase in t
        for phrase in (
            "anything else",
            "anything i can help",
            "what else",
        )
    )


def _user_means_done(user_input: str) -> bool:
    t = " ".join(user_input.strip().lower().split())
    if t in {"no", "nope", "nah", "all set", "done", "exit", "quit"}:
        return True
    if t in {"nothing", "nothing right now", "nothing else", "nothing for now"}:
        return True
    if t in {"thanks", "thank you", "thanks!", "thank you!"}:
        return True
    if t.startswith("no "):
        return True
    if t.startswith("nothing "):
        return True
    if "nothing" in t and ("thanks" in t or "thank you" in t):
        return True
    return False


def _default_token_path(*, profile: str) -> Path:
    return Path(".secrets") / profile / "token.json"

def _default_gcal_token_path(*, profile: str) -> Path:
    return Path(".secrets") / profile / "gcal_token.json"


def _default_gmail_token_path(*, profile: str) -> Path:
    return Path(".secrets") / profile / "gmail_token.json"


def _choose_token_path(*, profile: str, preferred: Path) -> Path:
    legacy = _default_token_path(profile=profile)
    if preferred.exists():
        return preferred
    if legacy.exists():
        return legacy
    return preferred

def _default_session_path(*, profile: str, session: str) -> Path:
    return Path(".secrets") / profile / "sessions" / f"{session}.json"

def _default_people_store_path(*, profile: str) -> Path:
    return Path(".secrets") / profile / "people.json"

def _default_facts_dir(*, profile: str) -> Path:
    return Path(".secrets") / profile / "warehouse" / "facts"

def _default_gmail_facts_out_path(*, profile: str) -> Path:
    return _default_facts_dir(profile=profile) / "gmail_facts_v1.jsonl"

def _default_gcal_facts_out_path(*, profile: str) -> Path:
    return _default_facts_dir(profile=profile) / "gcal_facts_v1.jsonl"


def _env_bool(name: str) -> bool | None:
    v = os.getenv(name)
    if v is None or v == "":
        return None
    t = v.strip().lower()
    if t in {"1", "true", "yes", "y", "on"}:
        return True
    if t in {"0", "false", "no", "n", "off"}:
        return False
    return None


def _confirm_write(tool_name: str, tool_input: dict[str, Any], *, yes: bool) -> bool:
    if yes:
        return True
    if not sys.stdin.isatty():
        return False
    ConsoleErr.print(f"[yellow]Write action requested:[/yellow] {tool_name}")
    ConsoleErr.print(_safe_json(tool_input))
    return typer.confirm("Proceed?", default=False)

def _summarize_write_action(tool_name: str, tool_input: dict[str, Any]) -> dict[str, str]:
    def s(v: Any) -> str:
        if v is None:
            return ""
        if isinstance(v, (str, int, float, bool)):
            return str(v)
        return ""

    def patch_dt(patch: Any, which: str) -> str:
        if not isinstance(patch, dict):
            return ""
        v = patch.get(which)
        if isinstance(v, str):
            return v
        if isinstance(v, dict):
            # Google can use dateTime or date for all-day.
            dt_v = v.get("dateTime") or v.get("date")
            return dt_v if isinstance(dt_v, str) else ""
        return ""

    if tool_name == "gcal_create_event":
        return {
            "tool": tool_name,
            "summary": s(tool_input.get("summary")),
            "start": s(tool_input.get("start_rfc3339")),
            "end": s(tool_input.get("end_rfc3339")),
            "event_id": "",
        }
    if tool_name in ("gcal_patch_event",):
        patch = tool_input.get("patch")
        patch_keys = ""
        if isinstance(patch, dict):
            patch_keys = ",".join(sorted([k for k in patch.keys() if isinstance(k, str)])[:6])
        return {
            "tool": tool_name,
            "summary": patch_keys,
            "start": patch_dt(patch, "start"),
            "end": patch_dt(patch, "end"),
            "event_id": s(tool_input.get("event_id")),
        }
    if tool_name in ("gcal_add_google_meet", "gcal_notify_attendees"):
        return {"tool": tool_name, "summary": s(tool_input.get("notify")), "start": "", "end": "", "event_id": s(tool_input.get("event_id"))}
    if tool_name == "gcal_add_attendees":
        attendees = tool_input.get("attendees")
        summary = ""
        if isinstance(attendees, list):
            summary = ",".join([a for a in attendees if isinstance(a, str)][:3])
        return {"tool": tool_name, "summary": summary, "start": "", "end": "", "event_id": s(tool_input.get("event_id"))}
    if tool_name == "gcal_set_visibility":
        return {"tool": tool_name, "summary": s(tool_input.get("visibility")), "start": "", "end": "", "event_id": s(tool_input.get("event_id"))}
    if tool_name == "gcal_set_reminder":
        return {"tool": tool_name, "summary": f"{s(tool_input.get('method'))}@{s(tool_input.get('minutes'))}m", "start": "", "end": "", "event_id": s(tool_input.get("event_id"))}
    if tool_name == "gcal_set_title":
        return {"tool": tool_name, "summary": s(tool_input.get("summary")), "start": "", "end": "", "event_id": s(tool_input.get("event_id"))}
    if tool_name == "gcal_set_description":
        desc = tool_input.get("description")
        return {"tool": tool_name, "summary": f"len={len(desc) if isinstance(desc, str) else 0}", "start": "", "end": "", "event_id": s(tool_input.get("event_id"))}
    if tool_name == "gcal_set_location":
        return {"tool": tool_name, "summary": s(tool_input.get("location")), "start": "", "end": "", "event_id": s(tool_input.get("event_id"))}
    if tool_name == "gcal_set_transparency":
        return {"tool": tool_name, "summary": s(tool_input.get("transparency")), "start": "", "end": "", "event_id": s(tool_input.get("event_id"))}
    if tool_name == "gcal_set_color":
        return {"tool": tool_name, "summary": s(tool_input.get("color_id")), "start": "", "end": "", "event_id": s(tool_input.get("event_id"))}
    if tool_name == "gcal_set_guest_permissions":
        flags: list[str] = []
        if "guests_can_invite_others" in tool_input:
            flags.append(f"invite={s(tool_input.get('guests_can_invite_others'))}")
        if "guests_can_modify" in tool_input:
            flags.append(f"modify={s(tool_input.get('guests_can_modify'))}")
        if "guests_can_see_other_guests" in tool_input:
            flags.append(f"seeGuests={s(tool_input.get('guests_can_see_other_guests'))}")
        return {"tool": tool_name, "summary": ",".join(flags), "start": "", "end": "", "event_id": s(tool_input.get("event_id"))}
    if tool_name in ("gcal_delete_event",):
        return {"tool": tool_name, "summary": "", "start": "", "end": "", "event_id": s(tool_input.get("event_id"))}
    if tool_name in ("gcal_batch_delete_events", "gcal_batch_create_events", "gcal_batch_patch_events"):
        count = ""
        if tool_name == "gcal_batch_delete_events" and isinstance(tool_input.get("event_ids"), list):
            count = str(len(tool_input["event_ids"]))
        if tool_name == "gcal_batch_create_events" and isinstance(tool_input.get("events"), list):
            count = str(len(tool_input["events"]))
        if tool_name == "gcal_batch_patch_events" and isinstance(tool_input.get("event_patches"), list):
            count = str(len(tool_input["event_patches"]))
        return {"tool": tool_name, "summary": f"count={count}" if count else "", "start": "", "end": "", "event_id": ""}

    if tool_name == "gmail_create_draft":
        to = tool_input.get("to")
        to_s = ",".join([x for x in to if isinstance(x, str)]) if isinstance(to, list) else ""
        subj = s(tool_input.get("subject"))
        return {"tool": tool_name, "summary": f"to={to_s[:60]} subj={subj[:60]}".strip(), "start": "", "end": "", "event_id": ""}
    if tool_name == "gmail_send_message":
        to = tool_input.get("to")
        to_s = ",".join([x for x in to if isinstance(x, str)]) if isinstance(to, list) else ""
        subj = s(tool_input.get("subject"))
        return {"tool": tool_name, "summary": f"to={to_s[:60]} subj={subj[:60]}".strip(), "start": "", "end": "", "event_id": ""}
    if tool_name == "gmail_send_draft":
        return {"tool": tool_name, "summary": f"draft_id={s(tool_input.get('draft_id'))}", "start": "", "end": "", "event_id": ""}
    if tool_name == "gmail_modify_thread_labels":
        adds = tool_input.get("add_label_ids")
        rems = tool_input.get("remove_label_ids")
        add_n = len([x for x in adds if isinstance(x, str)]) if isinstance(adds, list) else 0
        rem_n = len([x for x in rems if isinstance(x, str)]) if isinstance(rems, list) else 0
        return {"tool": tool_name, "summary": f"add={add_n} remove={rem_n}", "start": "", "end": "", "event_id": s(tool_input.get("thread_id"))}
    if tool_name == "gmail_trash_thread":
        return {"tool": tool_name, "summary": "", "start": "", "end": "", "event_id": s(tool_input.get("thread_id"))}
    return {"tool": tool_name, "summary": "", "start": "", "end": "", "event_id": s(tool_input.get("event_id"))}


def _confirm_write_batch(tool_uses: list[dict[str, Any]], *, yes: bool) -> bool:
    if yes:
        return True
    if not sys.stdin.isatty():
        return False
    if not tool_uses:
        return False

    table = Table(title="Write Actions (batch approval)")
    table.add_column("Tool")
    table.add_column("Summary / Fields")
    table.add_column("Start")
    table.add_column("End")
    table.add_column("Event ID")

    for tu in tool_uses:
        name = tu.get("name")
        inp = tu.get("input")
        if not isinstance(name, str) or not isinstance(inp, dict):
            continue
        row = _summarize_write_action(name, inp)
        table.add_row(row["tool"], row["summary"], row["start"], row["end"], row["event_id"])

    ConsoleErr.print(table)
    return typer.confirm("Proceed with all write actions?", default=False)


def _system_prompt(*, time_zone: str, workday: tuple[str, str], lunch: tuple[str, str], workweek_days: list[str]) -> str:
    return build_base_system_prompt(time_zone=time_zone, workday=workday, lunch=lunch, workweek_days=workweek_days)


@dataclass
class GcalContext:
    profile: str
    credentials_path: Path
    token_path: Path
    calendar_id: str
    time_zone: str
    workday: tuple[str, str]
    lunch: tuple[str, str]
    workweek_days: list[str]
    format: str
    json_indent: int
    trace_path: Path | None
    yes: bool
    people_enabled: bool
    people_include_other_contacts: bool
    people_store_path: Path
    system_append_path: Path | None
    no_system_append: bool
    session: str | None
    session_path: Path | None
    session_reset: bool


@gcal_app.callback()
def gcal_callback(
    ctx: typer.Context,
    profile: str = typer.Option(_env("CEO_GCAL_PROFILE") or "default", "--profile"),
    credentials_path: Path = typer.Option(
        Path(_env("CEO_GCAL_CREDENTIALS_PATH") or "credentials.json"), "--credentials"
    ),
    token_path: Path | None = typer.Option(None, "--token-path"),
    calendar_id: str = typer.Option(_env("CEO_GCAL_CALENDAR_ID") or "primary", "--calendar-id"),
    tz: str = typer.Option(_env("CEO_GCAL_TIME_ZONE") or "America/Los_Angeles", "--tz"),
    workday: str = typer.Option(_env("CEO_GCAL_WORKDAY") or "09:00-17:00", "--workday"),
    lunch: str = typer.Option(_env("CEO_GCAL_LUNCH") or "12:00-13:00", "--lunch"),
    workweek: str = typer.Option(_env("CEO_GCAL_WORKWEEK") or "Mon-Fri", "--workweek"),
    format: str | None = typer.Option(None, "--format", help="Output format (default: pretty in TTY, json otherwise)"),
    json_indent: int = typer.Option(0, "--json-indent", help="Indent JSON output for readability (0 = compact)"),
    trace: Path | None = typer.Option(None, "--trace"),
    yes: bool = typer.Option(False, "--yes"),
    people: bool = typer.Option(
        _env_bool("CEO_GOOGLE_PEOPLE") if _env_bool("CEO_GOOGLE_PEOPLE") is not None else True,
        "--people/--no-people",
        help="Enable Google People API (contacts) as an optional source for resolving names to emails.",
    ),
    people_other_contacts: bool = typer.Option(
        _env_bool("CEO_PEOPLE_INCLUDE_OTHER_CONTACTS")
        if _env_bool("CEO_PEOPLE_INCLUDE_OTHER_CONTACTS") is not None
        else True,
        "--people-other-contacts/--no-people-other-contacts",
        help="If People is enabled, also include Google 'Other contacts' (auto-saved recipients). Requires contacts.other.readonly scope.",
    ),
    people_store_path: Path | None = typer.Option(
        None,
        "--people-store-path",
        help="Path to local people store (derived from calendar + contacts); defaults to ./.secrets/<profile>/people.json",
    ),
    system_append: Path | None = typer.Option(
        None,
        "--system-append",
        help="Path to a text file appended to the built-in system prompt (CEO prefs, company context, style).",
    ),
    no_system_append: bool = typer.Option(
        False,
        "--no-system-append",
        help="Disable loading any system prompt appendix (for baseline testing).",
    ),
    session: str | None = typer.Option(
        None,
        "--session",
        help="Persist conversation state across multiple `ask` invocations (useful for follow-up answers).",
    ),
    session_path: Path | None = typer.Option(
        None,
        "--session-path",
        help="Explicit path for session state JSON (overrides --session default path).",
    ),
    session_reset: bool = typer.Option(False, "--session-reset", help="Reset session state before running."),
) -> None:
    """
    Google Calendar module.

    Natural language (recommended for “this afternoon / next Friday / tomorrow”):
      - `ceo gcal ask "what does my calendar look like this afternoon?"`
      - `ceo gcal ask "do i have anything next friday?"`
      - `ceo gcal ask "create a 15 minute meeting in 30 minutes with Bryson Corey using his personal email"`

    Deterministic calendar CRUD:
      - List:   `ceo gcal events list --date 2026-01-05`
      - Create: `ceo gcal --yes events create --summary "Test" --start 2026-01-05T11:00:00-08:00 --end 2026-01-05T11:15:00-08:00 --attendee bryson96790@gmail.com --add-google-meet`
      - Patch:  `ceo gcal --yes events patch --id <event_id> --set summary="New title"`
      - Delete: `ceo gcal --yes events delete --id <event_id> --notify all`

    Troubleshooting:
      - Add traces: `ceo gcal --trace ./traces/gcal.jsonl ask "..."` (writes require `--yes` or confirmation)
    """
    token_path_final = token_path or Path(
        _env("CEO_GCAL_TOKEN_PATH") or _choose_token_path(profile=profile, preferred=_default_gcal_token_path(profile=profile))
    )
    people_store_path_final = people_store_path or Path(
        _env("CEO_PEOPLE_STORE_PATH") or _default_people_store_path(profile=profile)
    )
    format_final = format or ("pretty" if sys.stdout.isatty() else "json")
    ctx.obj = GcalContext(
        profile=profile,
        credentials_path=credentials_path,
        token_path=token_path_final,
        calendar_id=calendar_id,
        time_zone=tz,
        workday=_parse_hhmm_range(workday),
        lunch=_parse_hhmm_range(lunch),
        workweek_days=_parse_workweek(workweek),
        format=format_final,
        json_indent=json_indent,
        trace_path=trace,
        yes=yes,
        people_enabled=bool(people),
        people_include_other_contacts=bool(people_other_contacts),
        people_store_path=people_store_path_final,
        system_append_path=system_append,
        no_system_append=no_system_append,
        session=session,
        session_path=session_path,
        session_reset=session_reset,
    )


@dataclass
class GmailContext:
    profile: str
    credentials_path: Path
    token_path: Path
    user_id: str
    time_zone: str
    format: str
    json_indent: int
    trace_path: Path | None
    yes: bool
    people_enabled: bool
    people_include_other_contacts: bool
    people_store_path: Path
    system_append_path: Path | None
    no_system_append: bool
    session: str | None
    session_path: Path | None
    session_reset: bool


@gmail_app.callback()
def gmail_callback(
    ctx: typer.Context,
    profile: str = typer.Option(_env("CEO_GMAIL_PROFILE") or "default", "--profile"),
    credentials_path: Path = typer.Option(
        Path(_env("CEO_GMAIL_CREDENTIALS_PATH") or _env("CEO_GCAL_CREDENTIALS_PATH") or "credentials.json"),
        "--credentials",
    ),
    token_path: Path | None = typer.Option(None, "--token-path"),
    user_id: str = typer.Option(_env("CEO_GMAIL_USER_ID") or "me", "--user-id"),
    tz: str = typer.Option(_env("CEO_GMAIL_TIME_ZONE") or _env("CEO_GCAL_TIME_ZONE") or "America/Los_Angeles", "--tz"),
    format: str | None = typer.Option(None, "--format", help="Output format (default: pretty in TTY, json otherwise)"),
    json_indent: int = typer.Option(0, "--json-indent", help="Indent JSON output for readability (0 = compact)"),
    trace: Path | None = typer.Option(None, "--trace"),
    yes: bool = typer.Option(False, "--yes"),
    people: bool = typer.Option(
        _env_bool("CEO_GOOGLE_PEOPLE") if _env_bool("CEO_GOOGLE_PEOPLE") is not None else True,
        "--people/--no-people",
        help="Enable Google People API (contacts) as an optional source for resolving names to emails.",
    ),
    people_other_contacts: bool = typer.Option(
        _env_bool("CEO_PEOPLE_INCLUDE_OTHER_CONTACTS")
        if _env_bool("CEO_PEOPLE_INCLUDE_OTHER_CONTACTS") is not None
        else True,
        "--people-other-contacts/--no-people-other-contacts",
        help="If People is enabled, also include Google 'Other contacts' (auto-saved recipients). Requires contacts.other.readonly scope.",
    ),
    people_store_path: Path | None = typer.Option(
        None,
        "--people-store-path",
        help="Path to local people store (derived from calendar + contacts); defaults to ./.secrets/<profile>/people.json",
    ),
    system_append: Path | None = typer.Option(
        None,
        "--system-append",
        help="Path to a text file appended to the built-in system prompt (Gmail prefs, company context, style).",
    ),
    no_system_append: bool = typer.Option(
        False,
        "--no-system-append",
        help="Disable loading any system prompt appendix (for baseline testing).",
    ),
    session: str | None = typer.Option(
        None,
        "--session",
        help="Persist conversation state across multiple `ask` invocations (useful for follow-up answers).",
    ),
    session_path: Path | None = typer.Option(
        None,
        "--session-path",
        help="Explicit path for session state JSON (overrides --session default path).",
    ),
    session_reset: bool = typer.Option(False, "--session-reset", help="Reset session state before running."),
) -> None:
    """
    Gmail module.

    Natural language:
      - `ceo gmail ask "summarize unread email from the last 2 days and propose replies"`
      - `ceo gmail ask "draft a reply to the latest thread about <topic>"`

    Deterministic:
      - Search unread: `ceo gmail threads search "newer_than:7d is:unread" --max-results 20`
      - Inspect:       `ceo gmail threads get <thread_id>`
      - Mark read/archive: `ceo gmail --yes threads labels <thread_id> --remove UNREAD --remove INBOX`
      - Draft + send:
        - `ceo gmail --yes drafts create --to bryson96790@gmail.com --subject "Test" --body-text "Hello..."`
        - `ceo gmail --yes drafts send <draft_id>`

    Attachments:
      - Download: `ceo gmail attachments download <message_id>`
      - Extract text (local): `ceo gmail attachments extract-text <message_id>`
      - Search locally: `ceo gmail warehouse chunks-search "Invoice" --has-attachments --limit 20`
    """
    token_path_final = token_path or Path(
        _env("CEO_GMAIL_TOKEN_PATH")
        or _env("CEO_GCAL_TOKEN_PATH")
        or _choose_token_path(profile=profile, preferred=_default_gmail_token_path(profile=profile))
    )
    people_store_path_final = people_store_path or Path(
        _env("CEO_PEOPLE_STORE_PATH") or _default_people_store_path(profile=profile)
    )
    format_final = format or ("pretty" if sys.stdout.isatty() else "json")
    ctx.obj = GmailContext(
        profile=profile,
        credentials_path=credentials_path,
        token_path=token_path_final,
        user_id=user_id,
        time_zone=tz,
        format=format_final,
        json_indent=json_indent,
        trace_path=trace,
        yes=yes,
        people_enabled=bool(people),
        people_include_other_contacts=bool(people_other_contacts),
        people_store_path=people_store_path_final,
        system_append_path=system_append,
        no_system_append=no_system_append,
        session=session,
        session_path=session_path,
        session_reset=session_reset,
    )


@dataclass
class WorkflowContext:
    profile: str
    credentials_path: Path
    gcal_token_path: Path
    gmail_token_path: Path
    calendar_id: str
    gmail_user_id: str
    time_zone: str
    format: str
    json_indent: int
    trace_path: Path | None
    yes: bool
    allow_non_test_recipients: bool


@workflow_app.callback()
def workflow_callback(
    ctx: typer.Context,
    profile: str = typer.Option(_env("CEO_WORKFLOW_PROFILE") or _env("CEO_GCAL_PROFILE") or _env("CEO_GMAIL_PROFILE") or "default", "--profile"),
    credentials_path: Path = typer.Option(
        Path(_env("CEO_WORKFLOW_CREDENTIALS_PATH") or _env("CEO_GCAL_CREDENTIALS_PATH") or _env("CEO_GMAIL_CREDENTIALS_PATH") or "credentials.json"),
        "--credentials",
    ),
    gcal_token_path: Path | None = typer.Option(None, "--gcal-token-path"),
    gmail_token_path: Path | None = typer.Option(None, "--gmail-token-path"),
    calendar_id: str = typer.Option(_env("CEO_WORKFLOW_CALENDAR_ID") or _env("CEO_GCAL_CALENDAR_ID") or "primary", "--calendar-id"),
    gmail_user_id: str = typer.Option(_env("CEO_WORKFLOW_GMAIL_USER_ID") or _env("CEO_GMAIL_USER_ID") or "me", "--gmail-user-id"),
    tz: str = typer.Option(_env("CEO_WORKFLOW_TIME_ZONE") or _env("CEO_GCAL_TIME_ZONE") or _env("CEO_GMAIL_TIME_ZONE") or "America/Los_Angeles", "--tz"),
    format: str | None = typer.Option(None, "--format", help="Output format (default: pretty in TTY, json otherwise)"),
    json_indent: int = typer.Option(0, "--json-indent", help="Indent JSON output for readability (0 = compact)"),
    trace: Path | None = typer.Option(None, "--trace"),
    yes: bool = typer.Option(False, "--yes"),
    allow_non_test_recipients: bool = typer.Option(
        False,
        "--allow-non-test-recipients/--no-allow-non-test-recipients",
        help="Safety switch: by default, workflows only allow the two test emails (work + personal).",
    ),
) -> None:
    """
    Cross-module workflows (Gmail + Calendar).

    These are “macros” that behave like a CEO assistant would, but are still CLI-first and write-gated.

    Schedule-from-email (plan first):
      - `ceo workflow schedule-from-email <thread_id> --attendee bryson96790@gmail.com --plan-only`
      - Execute: `ceo workflow --yes schedule-from-email <thread_id> --attendee bryson96790@gmail.com --send-email`

    Nudge attendance (idempotent via cooldown log):
      - `ceo workflow --yes nudge-attendance --attendee bryson96790@gmail.com --only-needs-action --cooldown-hours 24 --send-email`
    """
    # Workflows should be resilient to older setups that set CEO_GCAL_TOKEN_PATH to legacy `token.json`.
    # Prefer module-specific token defaults unless the user explicitly overrides via flags/env.
    gcal_token_path_final = gcal_token_path or Path(
        _env("CEO_WORKFLOW_GCAL_TOKEN_PATH")
        or _choose_token_path(profile=profile, preferred=_default_gcal_token_path(profile=profile))
    )
    gmail_token_path_final = gmail_token_path or Path(
        _env("CEO_WORKFLOW_GMAIL_TOKEN_PATH")
        or _choose_token_path(profile=profile, preferred=_default_gmail_token_path(profile=profile))
    )
    format_final = format or ("pretty" if sys.stdout.isatty() else "json")
    ctx.obj = WorkflowContext(
        profile=profile,
        credentials_path=credentials_path,
        gcal_token_path=gcal_token_path_final,
        gmail_token_path=gmail_token_path_final,
        calendar_id=calendar_id,
        gmail_user_id=gmail_user_id,
        time_zone=tz,
        format=format_final,
        json_indent=json_indent,
        trace_path=trace,
        yes=yes,
        allow_non_test_recipients=bool(allow_non_test_recipients),
    )


@workflow_app.command("schedule-from-email")
def workflow_schedule_from_email(
    ctx: typer.Context,
    thread_id: str = typer.Argument(...),
    attendee: list[str] = typer.Option(["bryson96790@gmail.com"], "--attendee"),
    title: str | None = typer.Option(None, "--title"),
    start: str | None = typer.Option(None, "--start", help="RFC3339 start time (overrides --in-minutes)"),
    in_minutes: int | None = typer.Option(None, "--in-minutes", help="Schedule relative to now in local time"),
    duration_minutes: int | None = typer.Option(None, "--duration-minutes", help="Meeting duration"),
    lookahead_days: int = typer.Option(7, "--lookahead-days", help="How far ahead to search for a free slot"),
    stride_minutes: int = typer.Option(15, "--stride-minutes", help="Slot search stride after conflicts"),
    max_candidates: int = typer.Option(3, "--max-candidates", help="Number of slot options to propose"),
    notify: str | None = typer.Option("all", "--notify", help="Calendar sendUpdates: all, externalOnly, none"),
    add_google_meet: bool = typer.Option(True, "--add-google-meet/--no-add-google-meet"),
    send_email: bool = typer.Option(False, "--send-email/--no-send-email", help="If enabled, send the drafted email after creation"),
    confirm_in_thread: bool = typer.Option(False, "--confirm-in-thread/--no-confirm-in-thread", help="If enabled, draft a reply in the source thread instead of a new email"),
    plan_only: bool = typer.Option(False, "--plan-only", help="Plan only (no writes)"),
    use_llm: bool = typer.Option(False, "--use-llm/--no-use-llm", help="Use Claude to extract meeting prefs from the email body (best-effort)"),
    llm_model: str | None = typer.Option(None, "--llm-model", help="Override the Claude model for meeting preference extraction"),
    llm_prompt: Path | None = typer.Option(None, "--llm-prompt", help="Optional system prompt overlay for the LLM extractor"),
) -> None:
    """Create a calendar event and a confirmation draft from a Gmail thread (typed, write-gated)."""
    c: WorkflowContext = ctx.obj
    attendees = normalize_emails(attendee)
    if not attendees:
        raise typer.BadParameter("--attendee is required")
    try:
        enforce_test_recipients(attendees, allow_non_test=c.allow_non_test_recipients)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc

    gmail_scopes = ["https://www.googleapis.com/auth/gmail.modify", "https://www.googleapis.com/auth/gmail.send"]
    gcal_scopes = ["https://www.googleapis.com/auth/calendar"]

    google_api_calls: list[dict[str, Any]] = []

    gmail_creds = load_credentials(scopes=gmail_scopes, credentials_path=c.credentials_path, token_path=c.gmail_token_path)
    gmail = GmailClient(credentials=gmail_creds, google_api_calls=google_api_calls, user_id=c.gmail_user_id)

    default_headers = ["From", "To", "Cc", "Bcc", "Subject", "Date", "Message-Id", "In-Reply-To", "References"]
    thread_out = gmail.get_thread(thread_id=thread_id, format="metadata", metadata_headers=default_headers)
    thread = thread_out.get("thread") if isinstance(thread_out, dict) else None
    thread2 = thread if isinstance(thread, dict) else {}
    messages = thread2.get("messages") if isinstance(thread2.get("messages"), list) else []
    if not messages:
        raise typer.BadParameter(f"No messages found for thread_id={thread_id}")

    best: dict[str, Any] | None = None
    best_ms = -1
    for m in messages:
        if not isinstance(m, dict):
            continue
        ms = m.get("internal_date_ms") if isinstance(m.get("internal_date_ms"), int) else 0
        if ms >= best_ms:
            best_ms = ms
            best = m
    best = best or {}
    latest_message_id = best.get("id") if isinstance(best.get("id"), str) else None
    hdrs = best.get("headers") if isinstance(best.get("headers"), dict) else {}
    subj = hdrs.get("subject") if isinstance(hdrs.get("subject"), str) else None
    snippet = best.get("snippet") if isinstance(best.get("snippet"), str) else None

    # Optional: fetch minimal body context for LLM parsing.
    body_plain = ""
    if latest_message_id:
        try:
            raw = gmail.get_message_raw(message_id=latest_message_id, format="full")
            body = extract_message_bodies(raw, max_chars=20_000)
            body_plain = (body.get("plain") if isinstance(body, dict) and isinstance(body.get("plain"), str) else "").strip()
        except Exception:  # noqa: BLE001
            body_plain = ""

    pref = None
    if use_llm:
        api_key = _env("ANTHROPIC_API_KEY")
        if api_key:
            model = llm_model or (_env("CLAUDE_SCHEDULER_MODEL") or _env("CLAUDE_MODEL") or "claude-3-5-haiku-20241022")
            ctx_text = "\n".join(
                [
                    f"thread_id: {thread_id}",
                    f"subject: {subj or ''}",
                    f"from: {hdrs.get('from') or ''}",
                    f"to: {hdrs.get('to') or ''}",
                    f"date: {hdrs.get('date') or ''}",
                    f"snippet: {snippet or ''}",
                    "",
                    (body_plain or ""),
                ]
            ).strip()
            try:
                pref = extract_meeting_preference(api_key=api_key, model=model, time_zone=c.time_zone, email_context=ctx_text, prompt_path=llm_prompt)
            except Exception:  # noqa: BLE001
                pref = None

    final_title = (title or (pref.title if pref else None) or subj or "Meeting").strip()

    # Determine desired time + duration.
    duration_final = int(duration_minutes) if isinstance(duration_minutes, int) and duration_minutes > 0 else (pref.duration_minutes if pref and pref.duration_minutes else 15)
    in_minutes_final = in_minutes
    if start is None:
        if in_minutes_final is None:
            in_minutes_final = pref.in_minutes if pref and pref.in_minutes is not None else 30
    else:
        in_minutes_final = None

    # Desired start in local time zone
    tz = ZoneInfo(c.time_zone)
    if start:
        desired_start_dt = dt.datetime.fromisoformat(start.replace("Z", "+00:00"))
        if desired_start_dt.tzinfo is None:
            desired_start_dt = desired_start_dt.replace(tzinfo=tz)
        desired_start_dt = desired_start_dt.astimezone(tz)
    else:
        mins = int(in_minutes_final or 0)
        if mins < 0:
            raise typer.BadParameter("--in-minutes must be >= 0")
        desired_start_dt = dt.datetime.now(tz=tz) + dt.timedelta(minutes=mins)
    desired_start = desired_start_dt.isoformat()

    desc_lines = [
        "Created by ceo-test-modules workflow: schedule-from-email",
        f"Source Gmail thread_id: {thread_id}",
    ]
    if subj:
        desc_lines.append(f"Gmail subject: {subj}")
    description = "\n".join(desc_lines).strip()

    # Suggest conflict-free slots (calendar read).
    lookahead_days = max(0, min(int(lookahead_days), 3650))
    stride_minutes = max(1, min(int(stride_minutes), 240))
    max_candidates = max(1, min(int(max_candidates), 20))
    fb_time_max = (desired_start_dt + dt.timedelta(days=lookahead_days)).isoformat()

    gcal_creds = load_credentials(scopes=gcal_scopes, credentials_path=c.credentials_path, token_path=c.gcal_token_path)
    gcal = GCalClient(credentials=gcal_creds, google_api_calls=google_api_calls)
    freebusy = gcal.freebusy_query(
        time_min_rfc3339=desired_start,
        time_max_rfc3339=fb_time_max,
        items=[{"id": c.calendar_id}],
        time_zone=c.time_zone,
    )
    busy = parse_freebusy_intervals(freebusy, calendar_id=c.calendar_id, time_zone=c.time_zone)
    candidates = suggest_slots(
        desired_start_rfc3339=desired_start,
        duration_minutes=duration_final,
        busy=busy,
        time_zone=c.time_zone,
        stride_minutes=stride_minutes,
        max_candidates=max_candidates,
    )
    chosen_start, chosen_end = candidates[0]

    plan = {
        "thread_id": thread_id,
        "title": final_title,
        "attendees": attendees,
        "desired_start": desired_start,
        "duration_minutes": duration_final,
        "slot_candidates": [{"start": s, "end": e} for s, e in candidates],
        "chosen": {"start": chosen_start, "end": chosen_end},
        "llm_preference": pref.to_dict() if pref else None,
    }

    if plan_only:
        payload = {"ok": True, "intent": "unknown", "time_zone": c.time_zone, "data": {"plan": plan}, "errors": []}
        _emit_gmail(c.format, payload, json_indent=c.json_indent)
        return

    if not _confirm_write(
        "gcal_create_event",
        {"summary": final_title, "start_rfc3339": chosen_start, "end_rfc3339": chosen_end, "attendees": attendees},
        yes=c.yes,
    ):
        raise typer.Exit(code=2)
    created = gcal.create_event(
        calendar_id=c.calendar_id,
        summary=final_title,
        start_rfc3339=chosen_start,
        end_rfc3339=chosen_end,
        time_zone=c.time_zone,
        description=description,
        attendees=attendees,
        add_google_meet=add_google_meet,
        notify=notify,
    )
    created_event = created.get("created_event") if isinstance(created, dict) and isinstance(created.get("created_event"), dict) else {}
    event_id = created_event.get("id") if isinstance(created_event.get("id"), str) else None
    meet_link = created_event.get("meet_link") if isinstance(created_event.get("meet_link"), str) else None
    html_link = created_event.get("html_link") if isinstance(created_event.get("html_link"), str) else None

    human_when = format_meeting_time_human(start_rfc3339=chosen_start, end_rfc3339=chosen_end, time_zone=c.time_zone)
    body_lines = [
        "Hi Bryson,",
        "",
        f"I scheduled: {final_title}",
        f"When: {human_when}",
    ]
    if meet_link:
        body_lines.append(f"Google Meet: {meet_link}")
    if html_link:
        body_lines.append(f"Calendar link: {html_link}")
    if event_id:
        body_lines.append(f"Event ID: {event_id}")
    body_lines.extend(["", "This was created automatically for testing.", ""])
    body_text = "\n".join(body_lines)

    draft_to = attendees
    draft_cc: list[str] | None = None
    draft_thread_id: str | None = None
    in_reply_to: str | None = None
    references: list[str] | None = None
    if confirm_in_thread:
        plan2 = build_reply_plan(
            thread_id=thread_id,
            latest_message_headers=hdrs,
            self_email=_env("CEO_SELF_EMAIL") or "bryson@carbonrobotics.com",
            reply_all=False,
            subject_override=f"Meeting scheduled: {final_title}",
        )
        draft_to = plan2.to or attendees
        draft_cc = plan2.cc or None
        draft_thread_id = thread_id
        in_reply_to = plan2.in_reply_to
        references = plan2.references or None

    try:
        enforce_test_recipients(draft_to + (draft_cc or []), allow_non_test=c.allow_non_test_recipients)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc

    if not _confirm_write(
        "gmail_create_draft",
        {"to": draft_to, "cc": draft_cc, "subject": f"Meeting scheduled: {final_title}", "thread_id": draft_thread_id},
        yes=c.yes,
    ):
        raise typer.Exit(code=2)

    draft = gmail.create_draft(
        to=draft_to,
        cc=draft_cc,
        subject=f"Meeting scheduled: {final_title}",
        body_text=body_text,
        thread_id=draft_thread_id,
        in_reply_to=in_reply_to,
        references=references,
    )
    draft_id = draft.get("draft_id") if isinstance(draft, dict) and isinstance(draft.get("draft_id"), str) else None

    sent: dict[str, Any] | None = None
    if send_email and draft_id:
        if not _confirm_write("gmail_send_draft", {"draft_id": draft_id}, yes=c.yes):
            raise typer.Exit(code=2)
        sent = gmail.send_draft(draft_id=draft_id)

    payload = {
        "ok": True,
        "intent": "unknown",
        "time_zone": c.time_zone,
        "data": {
            "thread_id": thread_id,
            "plan": plan,
            "title": final_title,
            "attendees": attendees,
            "start": chosen_start,
            "end": chosen_end,
            "created_event": created_event,
            "draft_id": draft_id,
            "sent": sent,
        },
        "errors": [],
    }
    if c.trace_path:
        JsonlTraceWriter(c.trace_path).append(
            {
                "conversation_id": str(uuid.uuid4()),
                "turn_id": 1,
                "timestamp_ms": now_epoch_ms(),
                "user_input": {"command": "workflow.schedule-from-email", "thread_id": thread_id},
                "google_api_calls": google_api_calls,
                "final_structured_summary": payload,
            }
        )
    _emit_gmail(c.format, payload, json_indent=c.json_indent)


@workflow_app.command("nudge-attendance")
def workflow_nudge_attendance(
    ctx: typer.Context,
    attendee: list[str] = typer.Option(["bryson96790@gmail.com"], "--attendee"),
    lookahead_days: int = typer.Option(7, "--lookahead-days"),
    max_events: int = typer.Option(50, "--max-events"),
    only_needs_action: bool = typer.Option(True, "--only-needs-action/--include-non-accepted"),
    cooldown_hours: int = typer.Option(24, "--cooldown-hours", help="Do not send another nudge for the same event+attendee within this window"),
    log_path: Path | None = typer.Option(None, "--log-path", help="Append-only JSONL log path for sent nudges"),
    send_email: bool = typer.Option(False, "--send-email/--no-send-email"),
    dry_run: bool = typer.Option(False, "--dry-run"),
) -> None:
    """Draft (and optionally send) nudges for upcoming meetings where an attendee hasn't responded."""
    c: WorkflowContext = ctx.obj
    targets = normalize_emails(attendee)
    if not targets:
        raise typer.BadParameter("--attendee is required")
    try:
        enforce_test_recipients(targets, allow_non_test=c.allow_non_test_recipients)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc

    max_events = max(1, min(int(max_events), 5000))
    lookahead_days = max(0, min(int(lookahead_days), 3650))

    now_local = dt.datetime.now(tz=ZoneInfo(c.time_zone))
    time_min = now_local.isoformat()
    time_max = (now_local + dt.timedelta(days=lookahead_days)).isoformat()

    gmail_scopes = ["https://www.googleapis.com/auth/gmail.modify", "https://www.googleapis.com/auth/gmail.send"]
    gcal_scopes = ["https://www.googleapis.com/auth/calendar"]
    google_api_calls: list[dict[str, Any]] = []

    gcal_creds = load_credentials(scopes=gcal_scopes, credentials_path=c.credentials_path, token_path=c.gcal_token_path)
    gcal = GCalClient(credentials=gcal_creds, google_api_calls=google_api_calls)

    page_token: str | None = None
    events: list[dict[str, Any]] = []
    while True:
        out = gcal.list_events(
            calendar_id=c.calendar_id,
            time_min_rfc3339=time_min,
            time_max_rfc3339=time_max,
            max_results=2500,
            page_token=page_token,
        )
        batch = out.get("events") if isinstance(out, dict) else None
        if isinstance(batch, list):
            for e in batch:
                if isinstance(e, dict):
                    events.append(e)
        page_token = out.get("next_page_token") if isinstance(out, dict) and isinstance(out.get("next_page_token"), str) else None
        if not page_token:
            break
        if len(events) >= 10_000:
            break

    needs: list[dict[str, Any]] = []
    for e in events:
        status = e.get("status")
        if isinstance(status, str) and status.lower() == "cancelled":
            continue
        attendees = e.get("attendees")
        if not isinstance(attendees, list):
            continue
        for t in targets:
            for a in attendees:
                if not isinstance(a, dict):
                    continue
                em = a.get("email")
                if not isinstance(em, str) or em.lower() != t:
                    continue
                rs = a.get("response_status")
                if only_needs_action and rs not in (None, "needsAction"):
                    continue
                if not only_needs_action and rs not in (None, "needsAction", "tentative"):
                    continue
                needs.append({"event": e, "attendee": t, "response_status": rs})
        if len(needs) >= max_events:
            break

    log_path_final = log_path or (Path(".secrets") / c.profile / "warehouse" / "workflows" / "nudge_log_v1.jsonl")
    cooldown_hours = max(0, min(int(cooldown_hours), 24 * 365))

    planned_emails: list[dict[str, Any]] = []
    skipped_cooldown = 0
    for item in needs:
        e = item["event"]
        event_id = e.get("id") if isinstance(e.get("id"), str) else ""
        attendee_email = item.get("attendee") if isinstance(item.get("attendee"), str) else ""
        if event_id and attendee_email:
            if not should_send_nudge(log_path=log_path_final, event_id=event_id, attendee_email=attendee_email, cooldown_hours=cooldown_hours):
                skipped_cooldown += 1
                continue
        summary = e.get("summary") if isinstance(e.get("summary"), str) else "Meeting"
        start_s = e.get("start") if isinstance(e.get("start"), str) else ""
        end_s = e.get("end") if isinstance(e.get("end"), str) else ""
        meet_link = e.get("meet_link") if isinstance(e.get("meet_link"), str) else None
        html_link = e.get("html_link") if isinstance(e.get("html_link"), str) else None

        when_h = ""
        if start_s and end_s:
            try:
                when_h = format_meeting_time_human(start_rfc3339=start_s, end_rfc3339=end_s, time_zone=c.time_zone)
            except Exception:  # noqa: BLE001
                when_h = f"{start_s} – {end_s}"
        subject = f"Please respond: {summary}"
        body = "\n".join(
            [
                "Hi Bryson,",
                "",
                "Quick nudge to accept/decline this meeting invite:",
                f"Title: {summary}",
                f"When: {when_h}" if when_h else "",
                f"Google Meet: {meet_link}" if meet_link else "",
                f"Calendar link: {html_link}" if html_link else "",
                f"Event ID: {event_id}" if event_id else "",
                "",
                "Thanks.",
                "",
            ]
        ).strip() + "\n"
        planned_emails.append({"to": [attendee_email], "subject": subject, "body_text": body, "event_id": event_id})

    if dry_run or not planned_emails:
        payload = {
            "ok": True,
            "intent": "unknown",
            "time_zone": c.time_zone,
            "data": {
                "time_min": time_min,
                "time_max": time_max,
                "targets": targets,
                "matches": needs[:50],
                "planned_emails": [{"to": e["to"], "subject": e["subject"], "event_id": e["event_id"]} for e in planned_emails[:50]],
                "match_count": len(needs),
                "planned_count": len(planned_emails),
                "skipped_cooldown": skipped_cooldown,
                "cooldown_hours": cooldown_hours,
                "log_path": str(log_path_final),
                "dry_run": bool(dry_run) or (not planned_emails),
            },
            "errors": [],
        }
        _emit_gmail(c.format, payload, json_indent=c.json_indent)
        return

    gmail_creds = load_credentials(scopes=gmail_scopes, credentials_path=c.credentials_path, token_path=c.gmail_token_path)
    gmail = GmailClient(credentials=gmail_creds, google_api_calls=google_api_calls, user_id=c.gmail_user_id)

    tool_uses = [{"name": "gmail_create_draft", "input": {"to": e["to"], "subject": e["subject"]}} for e in planned_emails]
    if not _confirm_write_batch(tool_uses, yes=c.yes):
        raise typer.Exit(code=2)

    drafts: list[dict[str, Any]] = []
    for e in planned_emails:
        d = gmail.create_draft(to=e["to"], subject=e["subject"], body_text=e["body_text"])
        drafts.append({"event_id": e["event_id"], "to": e["to"], "draft_id": d.get("draft_id"), "message": d.get("message")})

    sent_results: list[dict[str, Any]] = []
    if send_email:
        send_uses = [{"name": "gmail_send_draft", "input": {"draft_id": d.get("draft_id")}} for d in drafts if isinstance(d.get("draft_id"), str)]
        if send_uses and not _confirm_write_batch(send_uses, yes=c.yes):
            raise typer.Exit(code=2)
        for d in drafts:
            did = d.get("draft_id")
            if not isinstance(did, str) or not did:
                continue
            sent_results.append({"draft_id": did, "sent": gmail.send_draft(draft_id=did)})
            eid = d.get("event_id")
            tos = d.get("to")
            to0 = tos[0] if isinstance(tos, list) and tos and isinstance(tos[0], str) else None
            if isinstance(eid, str) and eid and isinstance(to0, str) and to0:
                append_nudge_log(log_path=log_path_final, event_id=eid, attendee_email=to0)

    payload = {
        "ok": True,
        "intent": "unknown",
        "time_zone": c.time_zone,
        "data": {
            "time_min": time_min,
            "time_max": time_max,
            "targets": targets,
            "match_count": len(needs),
            "planned_count": len(planned_emails),
            "skipped_cooldown": skipped_cooldown,
            "cooldown_hours": cooldown_hours,
            "log_path": str(log_path_final),
            "drafts": drafts[:50],
            "sent": sent_results[:50],
        },
        "errors": [],
    }
    if c.trace_path:
        JsonlTraceWriter(c.trace_path).append(
            {
                "conversation_id": str(uuid.uuid4()),
                "turn_id": 1,
                "timestamp_ms": now_epoch_ms(),
                "user_input": {"command": "workflow.nudge-attendance", "targets": targets},
                "google_api_calls": google_api_calls,
                "final_structured_summary": payload,
            }
        )
    _emit_gmail(c.format, payload, json_indent=c.json_indent)


@dataclass
class PeopleContext:
    profile: str
    credentials_path: Path
    token_path: Path
    people_store_path: Path
    format: str
    json_indent: int
    trace_path: Path | None
    include_calendar_scope: bool


@people_app.callback()
def people_callback(
    ctx: typer.Context,
    profile: str = typer.Option(_env("CEO_PEOPLE_PROFILE") or _env("CEO_GCAL_PROFILE") or "default", "--profile"),
    credentials_path: Path = typer.Option(
        Path(_env("CEO_GCAL_CREDENTIALS_PATH") or "credentials.json"), "--credentials"
    ),
    token_path: Path | None = typer.Option(None, "--token-path"),
    people_store_path: Path | None = typer.Option(None, "--people-store-path"),
    format: str | None = typer.Option(None, "--format", help="Output format (default: pretty in TTY, json otherwise)"),
    json_indent: int = typer.Option(0, "--json-indent", help="Indent JSON output for readability (0 = compact)"),
    trace: Path | None = typer.Option(None, "--trace"),
    include_calendar_scope: bool = typer.Option(
        True,
        "--include-calendar-scope/--no-include-calendar-scope",
        help="If enabled (default), consent includes Calendar scope too so the same token works for gcal + people.",
    ),
) -> None:
    """
    Google People + local PeopleStore (contacts cache).

    Typical flow:
      - Sync contacts: `ceo people sync --trace ./traces/people_sync.jsonl`
      - Search:        `ceo people search "Bryson Corey"`

    Then use the resolved email in Calendar/Gmail commands:
      - `ceo gcal ask "schedule a meeting with <name>"`
      - `ceo gcal events create --attendee <email> ...`
    """
    token_path_final = token_path or Path(
        _env("CEO_GCAL_TOKEN_PATH") or _choose_token_path(profile=profile, preferred=_default_gcal_token_path(profile=profile))
    )
    people_store_path_final = people_store_path or Path(
        _env("CEO_PEOPLE_STORE_PATH") or _default_people_store_path(profile=profile)
    )
    format_final = format or ("pretty" if sys.stdout.isatty() else "json")
    ctx.obj = PeopleContext(
        profile=profile,
        credentials_path=credentials_path,
        token_path=token_path_final,
        people_store_path=people_store_path_final,
        format=format_final,
        json_indent=json_indent,
        trace_path=trace,
        include_calendar_scope=include_calendar_scope,
    )


@people_app.command()
def status(ctx: typer.Context) -> None:
    """Show local People cache stats (no network)."""
    c: PeopleContext = ctx.obj
    store = PeopleStore(path=c.people_store_path)
    payload = {"ok": True, "command": "people_status", "data": {"stats": store.stats()}, "errors": []}
    _emit_people(c.format, payload, json_indent=c.json_indent)


@people_app.command()
def sync(
    ctx: typer.Context,
    page_size: int = typer.Option(100, "--page-size"),
    max_pages: int = typer.Option(3, "--max-pages"),
    reset: bool = typer.Option(
        False,
        "--reset/--no-reset",
        help="Reset (delete) the local people store before syncing (useful after changing scopes/sources).",
    ),
    include_other_contacts: bool = typer.Option(
        False,
        "--include-other-contacts/--no-include-other-contacts",
        help="Also sync Google 'Other contacts' (auto-saved recipients). Requires contacts.other.readonly scope.",
    ),
) -> None:
    """Sync Google Contacts into the local People store (People API)."""
    c: PeopleContext = ctx.obj
    scopes = ["https://www.googleapis.com/auth/contacts.readonly"]
    if include_other_contacts:
        scopes.append("https://www.googleapis.com/auth/contacts.other.readonly")
    if c.include_calendar_scope:
        scopes.insert(0, "https://www.googleapis.com/auth/calendar")
    creds = load_credentials(scopes=scopes, credentials_path=c.credentials_path, token_path=c.token_path)

    google_api_calls: list[dict[str, Any]] = []
    people = PeopleClient(credentials=creds, google_api_calls=google_api_calls)
    store = PeopleStore(path=c.people_store_path)
    if reset and store.path.exists():
        store.path.unlink()

    token: str | None = None
    total_contacts = 0
    total_other = 0
    pages = 0
    page_size = max(1, min(int(page_size), 200))
    max_pages = max(1, min(int(max_pages), 20))
    while pages < max_pages:
        resp = people.list_my_contacts(page_size=page_size, page_token=token)
        items = resp.get("people", [])
        if isinstance(items, list):
            store.upsert_many([p for p in items if isinstance(p, dict)])
            total_contacts += len([p for p in items if isinstance(p, dict)])
        token = resp.get("next_page_token") if isinstance(resp.get("next_page_token"), str) else None
        pages += 1
        if not token:
            break

    other_pages = 0
    other_errors: list[dict[str, Any]] = []
    if include_other_contacts:
        other_token: str | None = None
        while other_pages < max_pages:
            try:
                resp2 = people.list_other_contacts(page_size=page_size, page_token=other_token)
            except Exception as exc:  # noqa: BLE001
                other_errors.append({"type": exc.__class__.__name__, "message": str(exc)})
                break
            items2 = resp2.get("people", [])
            if isinstance(items2, list):
                store.upsert_many([p for p in items2 if isinstance(p, dict)])
                total_other += len([p for p in items2 if isinstance(p, dict)])
            other_token = resp2.get("next_page_token") if isinstance(resp2.get("next_page_token"), str) else None
            other_pages += 1
            if not other_token:
                break

    payload = {
        "ok": True if not other_errors else False,
        "command": "people_sync",
        "data": {
            "synced_contacts": total_contacts,
            "pages_contacts": pages,
            "synced_other_contacts": total_other,
            "pages_other_contacts": other_pages,
            "stats": store.stats(),
        },
        "errors": other_errors,
    }
    if c.trace_path:
        JsonlTraceWriter(c.trace_path).append(
            {
                "timestamp_ms": now_epoch_ms(),
                "command": "people_sync",
                "params": {"page_size": page_size, "max_pages": max_pages},
                "google_api_calls": google_api_calls,
                "result": payload,
            }
        )
    _emit_people(c.format, payload, json_indent=c.json_indent)


@people_app.command()
def search(
    ctx: typer.Context,
    query: str = typer.Argument(...),
    max_results: int = typer.Option(10, "--max-results"),
    domain_hint: str | None = typer.Option(None, "--domain-hint"),
    remote: bool = typer.Option(True, "--remote/--no-remote", help="Also query People API (searchContacts)."),
) -> None:
    """Search contacts by name/email (local cache + optional People API)."""
    c: PeopleContext = ctx.obj
    store = PeopleStore(path=c.people_store_path)
    max_results = max(1, min(int(max_results), 20))

    local = store.search(query_text=query, max_results=max_results, domain_hint=domain_hint)
    local_matches = local.get("matches", []) if isinstance(local.get("matches"), list) else []

    remote_matches: list[dict[str, Any]] = []
    google_api_calls: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []

    if remote:
        scopes = ["https://www.googleapis.com/auth/contacts.readonly"]
        if c.include_calendar_scope:
            scopes.insert(0, "https://www.googleapis.com/auth/calendar")
        creds = load_credentials(scopes=scopes, credentials_path=c.credentials_path, token_path=c.token_path)
        people = PeopleClient(credentials=creds, google_api_calls=google_api_calls)
        try:
            resp = people.search_contacts(query_text=query, page_size=max_results)
            remote_matches = resp.get("matches", []) if isinstance(resp.get("matches"), list) else []
            store.upsert_many([p for p in remote_matches if isinstance(p, dict)])
        except Exception as exc:  # noqa: BLE001
            errors.append({"type": exc.__class__.__name__, "message": str(exc)})

    merged_by_email: dict[str, dict[str, Any]] = {}
    for src in (local_matches, remote_matches):
        for p in src:
            if not isinstance(p, dict):
                continue
            email = p.get("email")
            if isinstance(email, str) and email:
                merged_by_email[email.lower()] = p
    merged = list(merged_by_email.values())[:max_results]

    payload = {
        "ok": len(errors) == 0,
        "command": "people_search",
        "data": {
            "query": query,
            "matches": merged,
            "match_count": len(merged),
            "local_match_count": len(local_matches) if isinstance(local_matches, list) else 0,
            "remote_match_count": len(remote_matches) if isinstance(remote_matches, list) else 0,
            "stats": store.stats(),
        },
        "errors": errors,
    }
    if c.trace_path:
        JsonlTraceWriter(c.trace_path).append(
            {
                "timestamp_ms": now_epoch_ms(),
                "command": "people_search",
                "params": {"query": query, "max_results": max_results, "domain_hint": domain_hint, "remote": remote},
                "google_api_calls": google_api_calls,
                "result": payload,
            }
        )
    _emit_people(c.format, payload, json_indent=c.json_indent)


@people_app.command("ingest-calendar")
def ingest_calendar(
    ctx: typer.Context,
    calendar_id: str = typer.Option(_env("CEO_GCAL_CALENDAR_ID") or "primary", "--calendar-id"),
    tz: str = typer.Option(_env("CEO_GCAL_TIME_ZONE") or "America/Los_Angeles", "--tz"),
    lookback_days: int = typer.Option(90, "--lookback-days"),
    page_size: int = typer.Option(250, "--page-size"),
    max_pages: int = typer.Option(10, "--max-pages"),
) -> None:
    """
    Deterministically ingest calendar attendees/organizers into the local People store.
    Updates `last_calendar_seen_at` (UTC Z) for emails observed on events in the lookback window.
    """
    c: PeopleContext = ctx.obj
    if not c.include_calendar_scope:
        raise typer.BadParameter("--include-calendar-scope is required for ingest-calendar")

    lookback_days = max(1, min(int(lookback_days), 3650))
    page_size = max(1, min(int(page_size), 2500))
    max_pages = max(1, min(int(max_pages), 50))

    scopes = [
        "https://www.googleapis.com/auth/calendar",
        "https://www.googleapis.com/auth/contacts.readonly",
    ]
    creds = load_credentials(scopes=scopes, credentials_path=c.credentials_path, token_path=c.token_path)

    google_api_calls: list[dict[str, Any]] = []
    gcal = GCalClient(credentials=creds, google_api_calls=google_api_calls)
    store = PeopleStore(path=c.people_store_path)

    now_utc = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    time_max = now_utc.isoformat().replace("+00:00", "Z")
    time_min = (now_utc - dt.timedelta(days=lookback_days)).isoformat().replace("+00:00", "Z")

    last_seen_by_email: dict[str, str] = {}
    event_count = 0

    token: str | None = None
    pages = 0
    while pages < max_pages:
        out = gcal.list_events(
            calendar_id=calendar_id,
            time_min_rfc3339=time_min,
            time_max_rfc3339=time_max,
            max_results=page_size,
            page_token=token,
        )
        events = out.get("events", [])
        if isinstance(events, list):
            for e in events:
                if not isinstance(e, dict):
                    continue
                event_count += 1
                start = e.get("start")
                if not isinstance(start, str) or not start.strip():
                    continue
                try:
                    seen_at = iso_to_utc_z(start, default_time_zone=tz)
                except Exception:  # noqa: BLE001
                    continue

                emails: list[str] = []
                organizer = e.get("organizer_email")
                if isinstance(organizer, str) and organizer.strip():
                    emails.append(organizer.strip())
                attendees = e.get("attendees")
                if isinstance(attendees, list):
                    for a in attendees:
                        if not isinstance(a, dict):
                            continue
                        em = a.get("email")
                        if isinstance(em, str) and em.strip():
                            emails.append(em.strip())

                for em in emails:
                    key = em.lower()
                    prev = last_seen_by_email.get(key)
                    if prev is None or seen_at > prev:
                        last_seen_by_email[key] = seen_at

        token = out.get("next_page_token") if isinstance(out.get("next_page_token"), str) else None
        pages += 1
        if not token:
            break

    upserts = []
    for email, seen_at in last_seen_by_email.items():
        upserts.append({"email": email, "source": "calendar_seen", "last_calendar_seen_at": seen_at})
    store.upsert_many(upserts)

    payload = {
        "ok": True,
        "command": "people_ingest_calendar",
        "data": {
            "calendar_id": calendar_id,
            "time_zone": tz,
            "lookback_days": lookback_days,
            "time_min_rfc3339": time_min,
            "time_max_rfc3339": time_max,
            "pages": pages,
            "events_scanned": event_count,
            "unique_emails_seen": len(last_seen_by_email),
            "stats": store.stats(),
        },
        "errors": [],
    }
    if c.trace_path:
        JsonlTraceWriter(c.trace_path).append(
            {
                "timestamp_ms": now_epoch_ms(),
                "command": "people_ingest_calendar",
                "params": {
                    "calendar_id": calendar_id,
                    "tz": tz,
                    "lookback_days": lookback_days,
                    "page_size": page_size,
                    "max_pages": max_pages,
                },
                "google_api_calls": google_api_calls,
                "result": payload,
            }
        )
    _emit_people(c.format, payload, json_indent=c.json_indent)


@people_segments_app.command("summary")
def segments_summary(
    ctx: typer.Context,
    domain: str = typer.Option("carbonrobotics.com", "--domain"),
    format: str | None = typer.Option(None, "--format", help="Output format (pretty or json)."),
    json_indent: int | None = typer.Option(None, "--json-indent", help="Indent JSON output (0 = compact)."),
) -> None:
    """Show segment counts derived from the local People store."""
    c: PeopleContext = ctx.obj
    store = PeopleStore(path=c.people_store_path)
    store_data = store.load()
    payload = {
        "ok": True,
        "command": "people_segments_summary",
        "data": {"domain": domain, "segments": segment_summary(store_data=store_data, domain=domain), "stats": store.stats()},
        "errors": [],
    }
    _emit_people(format or c.format, payload, json_indent=c.json_indent if json_indent is None else int(json_indent))


@people_segments_app.command("members")
def segments_members(
    ctx: typer.Context,
    segment: str = typer.Argument(...),
    domain: str = typer.Option("carbonrobotics.com", "--domain"),
    limit: int = typer.Option(50, "--limit"),
    format: str | None = typer.Option(None, "--format", help="Output format (pretty or json)."),
    json_indent: int | None = typer.Option(None, "--json-indent", help="Indent JSON output (0 = compact)."),
) -> None:
    """List members of a virtual segment derived from the local People store."""
    c: PeopleContext = ctx.obj
    store = PeopleStore(path=c.people_store_path)
    store_data = store.load()
    limit = max(1, min(int(limit), 500))
    try:
        seg = segment_members(store_data=store_data, segment=segment, domain=domain)
        members = seg.people[:limit]
        payload = {
            "ok": True,
            "command": "people_segments_members",
            "data": {
                "segment": seg.name,
                "domain": domain,
                "member_count": len(seg.people),
                "members": members,
                "stats": store.stats(),
            },
            "errors": [],
        }
    except Exception as exc:  # noqa: BLE001
        payload = {
            "ok": False,
            "command": "people_segments_members",
            "data": {"segment": segment, "domain": domain, "member_count": 0, "members": [], "stats": store.stats()},
            "errors": [{"type": exc.__class__.__name__, "message": str(exc)}],
        }
    _emit_people(format or c.format, payload, json_indent=c.json_indent if json_indent is None else int(json_indent))


def _load_system_append(path: Path | None) -> str:
    # This can be disabled via --no-system-append (handled by caller).
    if path is None:
        env_path = _env("CEO_GCAL_SYSTEM_APPEND_PATH")
        if env_path:
            path = Path(env_path)
    if path is None:
        default_path = Path("prompts") / "gcal_system_append.txt"
        if default_path.exists():
            path = default_path
    if path is None:
        return ""
    if not path.exists():
        raise typer.BadParameter(f"System append file not found: {path}")
    text = path.read_text(encoding="utf-8")
    return text.strip()

def _resolve_session_path(c: GcalContext) -> Path | None:
    if c.session_path is not None:
        return c.session_path
    session = c.session
    if session is None:
        env_session = _env("CEO_GCAL_SESSION")
        if env_session:
            session = env_session
    if not session:
        return None
    return Path(_env("CEO_GCAL_SESSION_PATH") or _default_session_path(profile=c.profile, session=session))


def _load_or_init_session(c: GcalContext) -> tuple[Path | None, ConversationState | None]:
    path = _resolve_session_path(c)
    if path is None:
        return None, None
    if c.session_reset and path.exists():
        path.unlink()
    state = load_conversation_state(path)
    return path, state


def _load_gmail_system_append(path: Path | None) -> str:
    if path is None:
        env_path = _env("CEO_GMAIL_SYSTEM_APPEND_PATH")
        if env_path:
            path = Path(env_path)
    if path is None:
        default_path = Path("prompts") / "gmail_system_append.txt"
        if default_path.exists():
            path = default_path
    if path is None:
        return ""
    if not path.exists():
        raise typer.BadParameter(f"System append file not found: {path}")
    return path.read_text(encoding="utf-8").strip()


def _resolve_gmail_session_path(c: GmailContext) -> Path | None:
    if c.session_path is not None:
        return c.session_path
    session = c.session
    if session is None:
        env_session = _env("CEO_GMAIL_SESSION")
        if env_session:
            session = env_session
    if not session:
        return None
    # Prevent collisions with Calendar sessions by prefixing the filename.
    name = f"gmail_{session}"
    return Path(_env("CEO_GMAIL_SESSION_PATH") or _default_session_path(profile=c.profile, session=name))


def _load_or_init_gmail_session(c: GmailContext) -> tuple[Path | None, ConversationState | None]:
    path = _resolve_gmail_session_path(c)
    if path is None:
        return None, None
    if c.session_reset and path.exists():
        path.unlink()
    state = load_conversation_state(path)
    return path, state


@gcal_app.command()
def ask(ctx: typer.Context, prompt: str = typer.Argument(...)) -> None:
    """One-shot LLM-assisted calendar query (read tools by default unless --yes for writes)."""
    c: GcalContext = ctx.obj
    api_key = _env("ANTHROPIC_API_KEY")
    if not api_key:
        raise typer.BadParameter("ANTHROPIC_API_KEY is required for LLM commands")

    scopes = ["https://www.googleapis.com/auth/calendar"]
    if c.people_enabled:
        scopes.append("https://www.googleapis.com/auth/contacts.readonly")
        if c.people_include_other_contacts:
            scopes.append("https://www.googleapis.com/auth/contacts.other.readonly")
    creds = load_credentials(scopes=scopes, credentials_path=c.credentials_path, token_path=c.token_path)

    session_path_final, state = _load_or_init_session(c)
    conversation_id = state.conversation_id if state else str(uuid.uuid4())
    turn_id = (state.turn_id + 1) if state else 1
    sys_prompt = _system_prompt(time_zone=c.time_zone, workday=c.workday, lunch=c.lunch, workweek_days=c.workweek_days)
    append = "" if c.no_system_append else _load_system_append(c.system_append_path)
    sys_prompt = append_system_prompt(sys_prompt, append)
    model = _env("CLAUDE_MODEL") or "claude-3-5-haiku-20241022"

    trace_writer = JsonlTraceWriter(c.trace_path) if c.trace_path else None

    def confirm(name: str, payload: dict[str, Any]) -> bool:
        return _confirm_write(name, payload, yes=c.yes)

    def confirm_batch(tool_uses: list[dict[str, Any]]) -> bool:
        return _confirm_write_batch(tool_uses, yes=c.yes)

    messages = state.messages if state else None
    user_input = prompt

    runtime_cfg = GcalAgentRuntimeConfig(
        default_calendar_id=c.calendar_id,
        default_time_zone=c.time_zone,
        people_store_path=c.people_store_path,
        profile=c.profile,
    )

    while True:
        result = run_gcal_agent_turn(
            api_key=api_key,
            credentials=creds,
            model=model,
            system_prompt=sys_prompt,
            user_input=user_input,
            messages=messages,
            auto_approve_writes=c.yes,
            confirm_write=confirm,
            confirm_write_batch=confirm_batch,
            runtime=runtime_cfg,
        )
        turn = result.turn
        messages = turn["messages"]
        google_api_calls = result.google_api_calls

        response_json = _build_chat_response(
            conversation_id=conversation_id,
            turn_id=turn_id,
            user_input=user_input,
            assistant_text=turn["assistant_text"],
            time_zone=c.time_zone,
            tool_calls=turn["tool_calls"],
            tool_results=turn["tool_results"],
        )
        if "turn_control" not in response_json.get("data", {}):
            response_json["data"]["turn_control"] = _infer_turn_control_from_text(turn["assistant_text"])

        if trace_writer:
            trace_writer.append(
                {
                    "conversation_id": conversation_id,
                    "turn_id": turn_id,
                    "timestamp_ms": now_epoch_ms(),
                    "user_input": user_input,
                    "claude_request": turn.get("claude_request"),
                    "claude_response_raw": turn.get("claude_responses_raw"),
                    "tool_calls": turn.get("tool_calls"),
                    "tool_results": turn.get("tool_results"),
                    "google_api_calls": google_api_calls,
                    "final_assistant_text": turn.get("assistant_text"),
                    "final_structured_summary": response_json,
                }
            )

        if session_path_final is not None:
            save_conversation_state(
                session_path_final,
                ConversationState(conversation_id=conversation_id, turn_id=turn_id, messages=messages),
            )

        _emit(c.format, response_json, json_indent=c.json_indent)

        is_interactive = sys.stdin.isatty() and c.format != "json"
        if not is_interactive:
            break

        turn_control = response_json.get("data", {}).get("turn_control")
        if not isinstance(turn_control, dict):
            break
        if turn_control.get("end_session") is True or turn_control.get("state") == "done":
            break

        follow_up = turn_control.get("follow_up_question")
        if isinstance(follow_up, str) and follow_up.strip():
            prompt_text = follow_up.strip()
        else:
            prompt_text = ""
        try:
            if prompt_text:
                ConsoleErr.print(prompt_text)
            elif not _assistant_already_asked_anything_else(response_json.get("assistant_text", "") or ""):
                ConsoleErr.print("Anything else?")
            user_input = typer.prompt("you")
        except (EOFError, KeyboardInterrupt):
            break
        if not user_input.strip():
            # Avoid sending empty messages to Claude; just reprompt.
            continue
        if _user_means_done(user_input):
            break
        turn_id += 1


@gcal_app.command()
def chat(ctx: typer.Context) -> None:
    """Interactive LLM-assisted calendar chat."""
    c: GcalContext = ctx.obj
    api_key = _env("ANTHROPIC_API_KEY")
    if not api_key:
        raise typer.BadParameter("ANTHROPIC_API_KEY is required for LLM commands")

    scopes = ["https://www.googleapis.com/auth/calendar"]
    if c.people_enabled:
        scopes.append("https://www.googleapis.com/auth/contacts.readonly")
        if c.people_include_other_contacts:
            scopes.append("https://www.googleapis.com/auth/contacts.other.readonly")
    creds = load_credentials(scopes=scopes, credentials_path=c.credentials_path, token_path=c.token_path)

    session_path_final, state = _load_or_init_session(c)
    conversation_id = state.conversation_id if state else str(uuid.uuid4())
    sys_prompt = _system_prompt(time_zone=c.time_zone, workday=c.workday, lunch=c.lunch, workweek_days=c.workweek_days)
    append = "" if c.no_system_append else _load_system_append(c.system_append_path)
    sys_prompt = append_system_prompt(sys_prompt, append)
    model = _env("CLAUDE_MODEL") or "claude-3-5-haiku-20241022"
    trace_writer = JsonlTraceWriter(c.trace_path) if c.trace_path else None

    messages: list[dict[str, Any]] = list(state.messages) if state else []
    turn_id = state.turn_id if state else 0

    ConsoleErr.print(f"conversation_id={conversation_id}")
    ConsoleErr.print("Type 'exit' to quit.")

    runtime_cfg = GcalAgentRuntimeConfig(
        default_calendar_id=c.calendar_id,
        default_time_zone=c.time_zone,
        people_store_path=c.people_store_path,
        profile=c.profile,
    )

    while True:
        try:
            user_input = typer.prompt("you")
        except (EOFError, KeyboardInterrupt):
            break
        if not user_input.strip():
            continue
        if user_input.strip().lower() in {"exit", "quit"}:
            break

        turn_id += 1

        def confirm(name: str, payload: dict[str, Any]) -> bool:
            return _confirm_write(name, payload, yes=c.yes)

        def confirm_batch(tool_uses: list[dict[str, Any]]) -> bool:
            return _confirm_write_batch(tool_uses, yes=c.yes)

        result = run_gcal_agent_turn(
            api_key=api_key,
            credentials=creds,
            model=model,
            system_prompt=sys_prompt,
            user_input=user_input,
            messages=messages,
            auto_approve_writes=c.yes,
            confirm_write=confirm,
            confirm_write_batch=confirm_batch,
            runtime=runtime_cfg,
        )
        turn = result.turn
        messages = turn["messages"]
        google_api_calls = result.google_api_calls

        response_json = _build_chat_response(
            conversation_id=conversation_id,
            turn_id=turn_id,
            user_input=user_input,
            assistant_text=turn["assistant_text"],
            time_zone=c.time_zone,
            tool_calls=turn["tool_calls"],
            tool_results=turn["tool_results"],
        )

        if trace_writer:
            trace_writer.append(
                {
                    "conversation_id": conversation_id,
                    "turn_id": turn_id,
                    "timestamp_ms": now_epoch_ms(),
                    "user_input": user_input,
                    "claude_request": turn.get("claude_request"),
                    "claude_response_raw": turn.get("claude_responses_raw"),
                    "tool_calls": turn.get("tool_calls"),
                    "tool_results": turn.get("tool_results"),
                    "google_api_calls": google_api_calls,
                    "final_assistant_text": turn.get("assistant_text"),
                    "final_structured_summary": response_json,
                }
            )

        _emit(c.format, response_json, json_indent=c.json_indent)

        turn_control = response_json.get("data", {}).get("turn_control")
        if isinstance(turn_control, dict) and (turn_control.get("end_session") is True or turn_control.get("state") == "done"):
            break

    if session_path_final is not None:
        save_conversation_state(
            session_path_final, ConversationState(conversation_id=conversation_id, turn_id=turn_id, messages=messages)
        )


def _default_gcal_events_out_path(*, profile: str) -> Path:
    return Path(".secrets") / profile / "warehouse" / "gcal" / "events_v1.jsonl"


def _default_gcal_events_checkpoint_path(*, profile: str) -> Path:
    return Path(".secrets") / profile / "warehouse" / "gcal" / "checkpoints" / "events_checkpoint_v1.json"


def _parse_time_to_epoch_ms(value: str, *, time_zone: str) -> int | None:
    s = value.strip()
    if not s:
        return None
    tz = ZoneInfo(time_zone)

    if len(s) == 10 and s[4] == "-" and s[7] == "-":
        try:
            d = dt.datetime.fromisoformat(s)
        except ValueError:
            return None
        if d.tzinfo is None:
            d = d.replace(tzinfo=tz)
        return int(d.timestamp() * 1000)

    try:
        dtv = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dtv.tzinfo is None:
        dtv = dtv.replace(tzinfo=tz)
    return int(dtv.astimezone(dt.timezone.utc).timestamp() * 1000)


@gcal_ingest_app.command("events")
def gcal_ingest_events(
    ctx: typer.Context,
    out: Path | None = typer.Option(None, "--out", help="Output JSONL path (defaults under .secrets/<profile>/warehouse/...)"),
    checkpoint_path: Path | None = typer.Option(None, "--checkpoint-path"),
    resume: bool = typer.Option(True, "--resume/--no-resume"),
    dedupe: bool = typer.Option(True, "--dedupe/--no-dedupe"),
    max_events: int = typer.Option(5000, "--max-events"),
    page_size: int = typer.Option(250, "--page-size"),
    q: str | None = typer.Option(None, "--q", help="Calendar free-text search (server-side)"),
    time_min: str | None = typer.Option(None, "--time-min", help="RFC3339 (defaults to now - lookback-days)"),
    time_max: str | None = typer.Option(None, "--time-max", help="RFC3339 (defaults to now + lookahead-days)"),
    lookback_days: int = typer.Option(730, "--lookback-days"),
    lookahead_days: int = typer.Option(30, "--lookahead-days"),
) -> None:
    """Backfill normalized Calendar events into JSONL with checkpointing."""
    c: GcalContext = ctx.obj
    out_path = out or _default_gcal_events_out_path(profile=c.profile)
    ckpt_path = checkpoint_path or _default_gcal_events_checkpoint_path(profile=c.profile)

    now_local = dt.datetime.now(tz=ZoneInfo(c.time_zone))
    if not time_min:
        time_min = (now_local - dt.timedelta(days=max(0, int(lookback_days)))).isoformat()
    if not time_max:
        time_max = (now_local + dt.timedelta(days=max(0, int(lookahead_days)))).isoformat()

    google_api_calls: list[dict[str, Any]] = []
    creds = load_credentials(
        scopes=["https://www.googleapis.com/auth/calendar"],
        credentials_path=c.credentials_path,
        token_path=c.token_path,
    )
    gcal = GCalClient(credentials=creds, google_api_calls=google_api_calls)

    existing_ids: set[str] = set()
    if dedupe:
        existing_ids = iter_existing_event_ids(out_path)

    page_token: str | None = None
    processed_so_far = 0
    if resume:
        ckpt = gcal_load_checkpoint(ckpt_path)
        if (
            ckpt is not None
            and ckpt.calendar_id == c.calendar_id
            and ckpt.time_min == time_min
            and ckpt.time_max == time_max
            and Path(ckpt.out_path) == out_path
            and ckpt.next_page_token
        ):
            page_token = ckpt.next_page_token
            processed_so_far = ckpt.processed

    fetched = 0
    skipped = 0
    page_size = max(1, min(int(page_size), 2500))
    max_events = max(1, min(int(max_events), 1_000_000))

    while fetched < max_events:
        out_page = gcal.list_events(
            calendar_id=c.calendar_id,
            time_min_rfc3339=time_min,
            time_max_rfc3339=time_max,
            q=q,
            max_results=min(page_size, max_events - fetched),
            page_token=page_token,
        )
        events = out_page.get("events", [])
        if not isinstance(events, list) or not events:
            page_token = None
            break

        records: list[dict[str, Any]] = []
        for e in events:
            if fetched >= max_events:
                break
            if not isinstance(e, dict):
                continue
            eid = e.get("id")
            if not isinstance(eid, str) or not eid:
                continue
            if dedupe and eid in existing_ids:
                skipped += 1
                continue
            start_s = e.get("start") if isinstance(e.get("start"), str) else None
            end_s = e.get("end") if isinstance(e.get("end"), str) else None
            tz_event = e.get("time_zone") if isinstance(e.get("time_zone"), str) else c.time_zone
            start_ms = _parse_time_to_epoch_ms(start_s, time_zone=tz_event) if isinstance(start_s, str) else None
            end_ms = _parse_time_to_epoch_ms(end_s, time_zone=tz_event) if isinstance(end_s, str) else None
            records.append(
                {
                    "schema_version": "gcal_event_v1",
                    "fetched_at_ms": now_epoch_ms(),
                    "calendar_id": c.calendar_id,
                    "time_min": time_min,
                    "time_max": time_max,
                    "event": e,
                    "start_ms": start_ms,
                    "end_ms": end_ms,
                }
            )
            existing_ids.add(eid)
            fetched += 1

        if records:
            gcal_append_jsonl(out_path, records)

        page_token = out_page.get("next_page_token") if isinstance(out_page.get("next_page_token"), str) else None
        processed_so_far += len(events)

        gcal_save_checkpoint(
            ckpt_path,
            gcal_new_checkpoint(
                calendar_id=c.calendar_id,
                time_min=time_min,
                time_max=time_max,
                out_path=out_path,
                next_page_token=page_token,
                processed=processed_so_far,
            ),
        )

        if not page_token:
            break

    payload = {
        "ok": True,
        "intent": "list_schedule",
        "time_zone": c.time_zone,
        "data": {
            "calendar_id": c.calendar_id,
            "q": q,
            "time_min": time_min,
            "time_max": time_max,
            "out_path": str(out_path),
            "checkpoint_path": str(ckpt_path),
            "resume": resume,
            "dedupe": dedupe,
            "page_size": page_size,
            "fetched": fetched,
            "skipped_existing": skipped,
            "processed_events_from_api": processed_so_far,
            "next_page_token": page_token,
        },
        "errors": [],
    }
    if c.trace_path:
        JsonlTraceWriter(c.trace_path).append(
            {
                "conversation_id": str(uuid.uuid4()),
                "turn_id": 1,
                "timestamp_ms": now_epoch_ms(),
                "user_input": {"command": "gcal.ingest.events", "calendar_id": c.calendar_id, "time_min": time_min, "time_max": time_max},
                "google_api_calls": google_api_calls,
                "final_structured_summary": payload,
            }
        )
    _emit(c.format, payload, json_indent=c.json_indent)


@gcal_ingest_app.command("people")
def gcal_ingest_people_from_warehouse(
    ctx: typer.Context,
    in_path: Path = typer.Argument(..., help="Input JSONL from `ceo gcal ingest events`"),
    max_records: int = typer.Option(1_000_000, "--max-records"),
) -> None:
    """Ingest calendar attendees from an events JSONL file into the local People store (no network)."""
    c: GcalContext = ctx.obj
    store = PeopleStore(path=c.people_store_path)
    if not in_path.exists():
        raise typer.BadParameter(f"Input file not found: {in_path}")

    max_records = max(1, min(int(max_records), 10_000_000))
    now_z = dt.datetime.now(tz=dt.timezone.utc).isoformat().replace("+00:00", "Z")

    upserts: list[dict[str, Any]] = []
    scanned = 0

    for raw_line in in_path.read_text(encoding="utf-8").splitlines():
        if scanned >= max_records:
            break
        line = raw_line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except Exception:  # noqa: BLE001
            continue
        if not isinstance(rec, dict):
            continue
        event = rec.get("event")
        if not isinstance(event, dict):
            continue

        start_s = event.get("start")
        tz_event = event.get("time_zone") if isinstance(event.get("time_zone"), str) else c.time_zone
        if not isinstance(start_s, str) or not start_s.strip():
            continue
        try:
            start_z = iso_to_utc_z(start_s, default_time_zone=tz_event)
        except Exception:  # noqa: BLE001
            continue

        attendees = event.get("attendees")
        if not isinstance(attendees, list):
            scanned += 1
            continue
        for a in attendees:
            if not isinstance(a, dict):
                continue
            email = a.get("email")
            if not isinstance(email, str) or not email.strip():
                continue
            p: dict[str, Any] = {"email": email.strip(), "source": "calendar_seen"}
            if start_z <= now_z:
                p["last_calendar_seen_at"] = start_z
            else:
                p["next_calendar_event_at"] = start_z
            upserts.append(p)

        scanned += 1
        if len(upserts) >= 1000:
            store.upsert_many(upserts)
            upserts = []

    if upserts:
        store.upsert_many(upserts)

    payload = {
        "ok": True,
        "intent": "unknown",
        "time_zone": c.time_zone,
        "data": {
            "input_path": str(in_path),
            "records_scanned": scanned,
            "people_store_path": str(c.people_store_path),
            "people_status": store.stats(),
        },
        "errors": [],
    }
    _emit(c.format, payload, json_indent=c.json_indent)


@gcal_warehouse_app.command("events-search")
def gcal_warehouse_events_search(
    ctx: typer.Context,
    query_text: str | None = typer.Argument(None),
    events_path: Path | None = typer.Option(None, "--events-path"),
    attendee_email: str | None = typer.Option(None, "--attendee"),
    organizer_email: str | None = typer.Option(None, "--organizer"),
    after: str | None = typer.Option(None, "--after"),
    before: str | None = typer.Option(None, "--before"),
    limit: int = typer.Option(50, "--limit"),
) -> None:
    """Search local Calendar event warehouse (no network)."""
    c: GcalContext = ctx.obj
    ep = events_path or _default_gcal_events_out_path(profile=c.profile)
    out = gcal_warehouse_search_events(
        ep,
        query_text=query_text,
        attendee_email=attendee_email,
        organizer_email=organizer_email,
        after=after,
        before=before,
        time_zone=c.time_zone,
        limit=limit,
    )
    payload = {"ok": True, "intent": "list_schedule", "time_zone": c.time_zone, "data": out, "errors": []}
    _emit(c.format, payload, json_indent=c.json_indent)

@gcal_extract_app.command("facts")
def gcal_extract_facts(
    ctx: typer.Context,
    events_path: Path = typer.Argument(..., help="Input JSONL from `ceo gcal ingest events` (events_v1.jsonl)"),
    out: Path | None = typer.Option(None, "--out", help="Output JSONL path for facts (defaults under .secrets/<profile>/warehouse/facts/...)"),
    dedupe: bool = typer.Option(True, "--dedupe/--no-dedupe"),
    max_records: int = typer.Option(250_000, "--max-records"),
    max_facts: int = typer.Option(1_000_000, "--max-facts"),
) -> None:
    """
    Extract basic meeting facts (events + attendees) from Calendar events JSONL (deterministic, no network).

    Example:
      - `ceo gcal extract facts .secrets/default/warehouse/gcal/events_v1.jsonl`
    """
    c: GcalContext = ctx.obj
    if not events_path.exists():
        raise typer.BadParameter(f"Input file not found: {events_path}")

    out_path = out or _default_gcal_facts_out_path(profile=c.profile)
    max_records = max(1, min(int(max_records), 50_000_000))
    max_facts = max(1, min(int(max_facts), 50_000_000))

    existing: set[str] = set()
    if dedupe:
        existing = facts_iter_existing_ids(out_path)

    emitted = 0
    buffered: list[dict[str, Any]] = []
    skipped_existing = 0

    for fact in extract_facts_from_gcal_events(events_path=events_path, max_records=max_records, max_facts=max_facts):
        if dedupe and fact.id in existing:
            skipped_existing += 1
            continue
        existing.add(fact.id)
        buffered.append(fact.to_dict())
        emitted += 1
        if len(buffered) >= 2000:
            facts_append_jsonl(out_path, buffered)
            buffered = []
        if emitted >= max_facts:
            break

    if buffered:
        facts_append_jsonl(out_path, buffered)

    payload = {
        "ok": True,
        "intent": "unknown",
        "time_zone": c.time_zone,
        "data": {
            "input_path": str(events_path),
            "out_path": str(out_path),
            "dedupe": dedupe,
            "max_records": max_records,
            "max_facts": max_facts,
            "facts_emitted": emitted,
            "facts_skipped_existing": skipped_existing,
        },
        "errors": [],
    }
    _emit(c.format, payload, json_indent=c.json_indent)


events_app = typer.Typer(no_args_is_help=True)
gcal_app.add_typer(events_app, name="events")


@events_app.command("list")
def events_list(
    ctx: typer.Context,
    date: str = typer.Option(None, "--date", help="YYYY-MM-DD (uses --tz)"),
    time_min: str = typer.Option(None, "--time-min", help="RFC3339"),
    time_max: str = typer.Option(None, "--time-max", help="RFC3339"),
    q: str | None = typer.Option(None, "--q"),
    max_results: int | None = typer.Option(None, "--max-results"),
) -> None:
    """
    List events in a time window (deterministic).

    Examples:
      - Today: `ceo gcal events list --date 2026-01-05`
      - This afternoon: `ceo gcal events list --time-min 2026-01-05T12:00:00-08:00 --time-max 2026-01-05T18:00:00-08:00`
    """
    c: GcalContext = ctx.obj
    if date:
        time_min, time_max = _rfc3339_for_date(date_s=date, time_zone=c.time_zone)
    if not time_min or not time_max:
        raise typer.BadParameter("Provide --date OR both --time-min and --time-max")

    google_api_calls: list[dict[str, Any]] = []
    creds = load_credentials(
        scopes=["https://www.googleapis.com/auth/calendar"],
        credentials_path=c.credentials_path,
        token_path=c.token_path,
    )
    gcal = GCalClient(credentials=creds, google_api_calls=google_api_calls)
    out = gcal.list_events(calendar_id=c.calendar_id, time_min_rfc3339=time_min, time_max_rfc3339=time_max, q=q, max_results=max_results)
    payload = {
        "ok": True,
        "intent": "list_schedule",
        "time_zone": c.time_zone,
        "data": {"events": out.get("events", []), "time_min_rfc3339": time_min, "time_max_rfc3339": time_max},
        "errors": [],
    }
    if c.trace_path:
        JsonlTraceWriter(c.trace_path).append(
            {
                "conversation_id": str(uuid.uuid4()),
                "turn_id": 1,
                "timestamp_ms": now_epoch_ms(),
                "user_input": {"command": "events.list", "date": date, "time_min": time_min, "time_max": time_max, "q": q},
                "google_api_calls": google_api_calls,
                "final_structured_summary": payload,
            }
        )
    _emit(c.format, payload, json_indent=c.json_indent)


@events_app.command("get")
def events_get(ctx: typer.Context, id: str = typer.Option(..., "--id")) -> None:
    """
    Get a single event by id (deterministic).

    Example:
      - `ceo gcal events get --id <event_id>`
    """
    c: GcalContext = ctx.obj
    google_api_calls: list[dict[str, Any]] = []
    creds = load_credentials(
        scopes=["https://www.googleapis.com/auth/calendar"],
        credentials_path=c.credentials_path,
        token_path=c.token_path,
    )
    gcal = GCalClient(credentials=creds, google_api_calls=google_api_calls)
    out = gcal.get_event(calendar_id=c.calendar_id, event_id=id)
    payload = {"ok": True, "intent": "list_schedule", "time_zone": c.time_zone, "data": out, "errors": []}
    if c.trace_path:
        JsonlTraceWriter(c.trace_path).append(
            {
                "conversation_id": str(uuid.uuid4()),
                "turn_id": 1,
                "timestamp_ms": now_epoch_ms(),
                "user_input": {"command": "events.get", "id": id},
                "google_api_calls": google_api_calls,
                "final_structured_summary": payload,
            }
        )
    _emit(c.format, payload, json_indent=c.json_indent)


def _parse_setters(values: list[str]) -> dict[str, Any]:
    patch: dict[str, Any] = {}
    for item in values:
        if "=" not in item:
            raise typer.BadParameter("--set expects key=value")
        k, v = item.split("=", 1)
        key = k.strip()
        value: Any = v.strip()
        if (value.startswith("{") and value.endswith("}")) or (value.startswith("[") and value.endswith("]")):
            try:
                value = json.loads(value)
            except json.JSONDecodeError:
                pass
        parts = key.split(".")
        cur = patch
        for p in parts[:-1]:
            if p not in cur or not isinstance(cur[p], dict):
                cur[p] = {}
            cur = cur[p]
        cur[parts[-1]] = value
    return patch


@events_app.command("create")
def events_create(
    ctx: typer.Context,
    summary: str = typer.Option(..., "--summary"),
    start: str = typer.Option(..., "--start", help="RFC3339"),
    end: str = typer.Option(..., "--end", help="RFC3339"),
    attendee: list[str] = typer.Option(None, "--attendee"),
    notify: str | None = typer.Option(None, "--notify"),
    add_google_meet: bool = typer.Option(False, "--add-google-meet"),
) -> None:
    """
    Create a calendar event (deterministic, write-gated).

    Example:
      - `ceo gcal --yes events create --summary "Test Meeting" --start 2026-01-05T11:00:00-08:00 --end 2026-01-05T11:15:00-08:00 --attendee bryson96790@gmail.com --add-google-meet`
    """
    c: GcalContext = ctx.obj
    if not _confirm_write("gcal_create_event", {"summary": summary, "start": start, "end": end}, yes=c.yes):
        raise typer.Exit(code=2)

    google_api_calls: list[dict[str, Any]] = []
    creds = load_credentials(
        scopes=["https://www.googleapis.com/auth/calendar"],
        credentials_path=c.credentials_path,
        token_path=c.token_path,
    )
    gcal = GCalClient(credentials=creds, google_api_calls=google_api_calls)
    out = gcal.create_event(
        calendar_id=c.calendar_id,
        summary=summary,
        start_rfc3339=start,
        end_rfc3339=end,
        time_zone=c.time_zone,
        attendees=attendee or None,
        add_google_meet=add_google_meet,
        notify=notify,
    )
    payload = {"ok": True, "intent": "create_event", "time_zone": c.time_zone, "data": out, "errors": []}
    if c.trace_path:
        JsonlTraceWriter(c.trace_path).append(
            {
                "conversation_id": str(uuid.uuid4()),
                "turn_id": 1,
                "timestamp_ms": now_epoch_ms(),
                "user_input": {"command": "events.create", "summary": summary, "start": start, "end": end},
                "google_api_calls": google_api_calls,
                "final_structured_summary": payload,
            }
        )
    _emit(c.format, payload, json_indent=c.json_indent)


@events_app.command("patch")
def events_patch(
    ctx: typer.Context,
    id: str = typer.Option(..., "--id"),
    set_values: list[str] = typer.Option(..., "--set"),
    notify: str | None = typer.Option(None, "--notify"),
) -> None:
    """
    Patch (update) an event by id (deterministic, write-gated).

    Examples:
      - Change title: `ceo gcal --yes events patch --id <event_id> --set summary="New title"`
      - Change times:
        `ceo gcal --yes events patch --id <event_id> --set start.dateTime=2026-01-05T12:00:00-08:00 --set end.dateTime=2026-01-05T12:15:00-08:00`
    """
    c: GcalContext = ctx.obj
    patch = _parse_setters(set_values)
    if not _confirm_write("gcal_patch_event", {"event_id": id, "patch": patch}, yes=c.yes):
        raise typer.Exit(code=2)

    google_api_calls: list[dict[str, Any]] = []
    creds = load_credentials(
        scopes=["https://www.googleapis.com/auth/calendar"],
        credentials_path=c.credentials_path,
        token_path=c.token_path,
    )
    gcal = GCalClient(credentials=creds, google_api_calls=google_api_calls)
    out = gcal.patch_event(calendar_id=c.calendar_id, event_id=id, patch=patch, notify=notify)
    payload = {"ok": True, "intent": "update_event", "time_zone": c.time_zone, "data": out, "errors": []}
    if c.trace_path:
        JsonlTraceWriter(c.trace_path).append(
            {
                "conversation_id": str(uuid.uuid4()),
                "turn_id": 1,
                "timestamp_ms": now_epoch_ms(),
                "user_input": {"command": "events.patch", "id": id, "patch": patch},
                "google_api_calls": google_api_calls,
                "final_structured_summary": payload,
            }
        )
    _emit(c.format, payload, json_indent=c.json_indent)


@events_app.command("delete")
def events_delete(
    ctx: typer.Context,
    id: str = typer.Option(..., "--id"),
    notify: str | None = typer.Option(None, "--notify"),
) -> None:
    """
    Delete an event by id (deterministic, write-gated).

    Example:
      - `ceo gcal --yes events delete --id <event_id> --notify all`
    """
    c: GcalContext = ctx.obj
    if not _confirm_write("gcal_delete_event", {"event_id": id}, yes=c.yes):
        raise typer.Exit(code=2)

    google_api_calls: list[dict[str, Any]] = []
    creds = load_credentials(
        scopes=["https://www.googleapis.com/auth/calendar"],
        credentials_path=c.credentials_path,
        token_path=c.token_path,
    )
    gcal = GCalClient(credentials=creds, google_api_calls=google_api_calls)
    out = gcal.delete_event(calendar_id=c.calendar_id, event_id=id, notify=notify)
    payload = {"ok": True, "intent": "delete_event", "time_zone": c.time_zone, "data": out, "errors": []}
    if c.trace_path:
        JsonlTraceWriter(c.trace_path).append(
            {
                "conversation_id": str(uuid.uuid4()),
                "turn_id": 1,
                "timestamp_ms": now_epoch_ms(),
                "user_input": {"command": "events.delete", "id": id},
                "google_api_calls": google_api_calls,
                "final_structured_summary": payload,
            }
        )
    _emit(c.format, payload, json_indent=c.json_indent)


@gcal_app.command("freebusy")
def freebusy(
    ctx: typer.Context,
    start: str = typer.Option(..., "--start", help="RFC3339"),
    end: str = typer.Option(..., "--end", help="RFC3339"),
) -> None:
    c: GcalContext = ctx.obj
    google_api_calls: list[dict[str, Any]] = []
    creds = load_credentials(
        scopes=["https://www.googleapis.com/auth/calendar"],
        credentials_path=c.credentials_path,
        token_path=c.token_path,
    )
    gcal = GCalClient(credentials=creds, google_api_calls=google_api_calls)
    out = gcal.freebusy_query(time_min_rfc3339=start, time_max_rfc3339=end, items=[{"id": c.calendar_id}], time_zone=c.time_zone)
    payload = {"ok": True, "intent": "freebusy", "time_zone": c.time_zone, "data": out, "errors": []}
    if c.trace_path:
        JsonlTraceWriter(c.trace_path).append(
            {
                "conversation_id": str(uuid.uuid4()),
                "turn_id": 1,
                "timestamp_ms": now_epoch_ms(),
                "user_input": {"command": "freebusy", "start": start, "end": end},
                "google_api_calls": google_api_calls,
                "final_structured_summary": payload,
            }
        )
    _emit(c.format, payload, json_indent=c.json_indent)


@gcal_app.command("suggest-slots")
def suggest_slots_cmd(
    ctx: typer.Context,
    duration: int = typer.Option(..., "--duration", help="Minutes"),
    window_start: str = typer.Option(..., "--window-start", help="RFC3339"),
    window_end: str = typer.Option(..., "--window-end", help="RFC3339"),
    max_suggestions: int = typer.Option(5, "--max-suggestions"),
    buffer_minutes: int = typer.Option(0, "--buffer-minutes"),
) -> None:
    c: GcalContext = ctx.obj
    google_api_calls: list[dict[str, Any]] = []
    creds = load_credentials(
        scopes=["https://www.googleapis.com/auth/calendar"],
        credentials_path=c.credentials_path,
        token_path=c.token_path,
    )
    gcal = GCalClient(credentials=creds, google_api_calls=google_api_calls)
    freebusy_resp = gcal.freebusy_query(
        time_min_rfc3339=window_start,
        time_max_rfc3339=window_end,
        items=[{"id": c.calendar_id}],
        time_zone=c.time_zone,
    )
    calendars = freebusy_resp.get("calendars", {}) if isinstance(freebusy_resp.get("calendars"), dict) else {}
    busy = calendars.get(c.calendar_id, {}).get("busy", []) if isinstance(calendars.get(c.calendar_id), dict) else []

    from ceo_test_modules.gcal.scheduling import suggest_slots as suggest_slots_local

    out_slots = suggest_slots_local(
        busy=list(busy) if isinstance(busy, list) else [],
        window_start_rfc3339=window_start,
        window_end_rfc3339=window_end,
        duration_minutes=duration,
        time_zone=c.time_zone,
        workday_start=c.workday[0],
        workday_end=c.workday[1],
        lunch_start=c.lunch[0],
        lunch_end=c.lunch[1],
        workweek_days=c.workweek_days,
        buffer_minutes=buffer_minutes,
        max_suggestions=max_suggestions,
    )
    payload = {"ok": True, "intent": "suggest_slots", "time_zone": c.time_zone, "data": out_slots, "errors": []}
    if c.trace_path:
        JsonlTraceWriter(c.trace_path).append(
            {
                "conversation_id": str(uuid.uuid4()),
                "turn_id": 1,
                "timestamp_ms": now_epoch_ms(),
                "user_input": {"command": "suggest-slots", "duration": duration, "window_start": window_start, "window_end": window_end},
                "google_api_calls": google_api_calls,
                "final_structured_summary": payload,
            }
        )
    _emit(c.format, payload, json_indent=c.json_indent)


def _gmail_system_prompt(*, time_zone: str) -> str:
    return build_gmail_base_system_prompt(time_zone=time_zone)


@gmail_labels_app.command("list")
def gmail_labels_list(ctx: typer.Context) -> None:
    """List Gmail labels (deterministic)."""
    c: GmailContext = ctx.obj
    scopes = ["https://www.googleapis.com/auth/gmail.modify", "https://www.googleapis.com/auth/gmail.send"]
    if c.people_enabled:
        scopes.append("https://www.googleapis.com/auth/contacts.readonly")
        if c.people_include_other_contacts:
            scopes.append("https://www.googleapis.com/auth/contacts.other.readonly")
    creds = load_credentials(scopes=scopes, credentials_path=c.credentials_path, token_path=c.token_path)
    google_api_calls: list[dict[str, Any]] = []
    gmail = GmailClient(credentials=creds, google_api_calls=google_api_calls, user_id=c.user_id)
    out = gmail.list_labels()
    payload = {"ok": True, "intent": "label", "time_zone": c.time_zone, "data": out, "errors": []}
    if c.trace_path:
        JsonlTraceWriter(c.trace_path).append(
            {
                "conversation_id": str(uuid.uuid4()),
                "turn_id": 1,
                "timestamp_ms": now_epoch_ms(),
                "user_input": {"command": "gmail.labels.list"},
                "google_api_calls": google_api_calls,
                "final_structured_summary": payload,
            }
        )
    _emit_gmail(c.format, payload, json_indent=c.json_indent)


@gmail_threads_app.command("search")
def gmail_threads_search(
    ctx: typer.Context,
    query: str = typer.Argument(..., help="Gmail query, e.g. 'newer_than:7d is:unread'"),
    max_results: int = typer.Option(20, "--max-results"),
) -> None:
    """
    Search Gmail threads (deterministic).

    Examples:
      - Unread last 7d: `ceo gmail threads search "newer_than:7d is:unread" --max-results 20`
      - From a domain:  `ceo gmail threads search "from:@enterprise.com newer_than:30d" --max-results 20`
    """
    c: GmailContext = ctx.obj
    scopes = ["https://www.googleapis.com/auth/gmail.modify", "https://www.googleapis.com/auth/gmail.send"]
    if c.people_enabled:
        scopes.append("https://www.googleapis.com/auth/contacts.readonly")
        if c.people_include_other_contacts:
            scopes.append("https://www.googleapis.com/auth/contacts.other.readonly")
    creds = load_credentials(scopes=scopes, credentials_path=c.credentials_path, token_path=c.token_path)
    google_api_calls: list[dict[str, Any]] = []
    gmail = GmailClient(credentials=creds, google_api_calls=google_api_calls, user_id=c.user_id)
    out = gmail.search_threads(query=query, max_results=max_results)
    payload = {"ok": True, "intent": "search", "time_zone": c.time_zone, "data": out, "errors": []}
    if c.trace_path:
        JsonlTraceWriter(c.trace_path).append(
            {
                "conversation_id": str(uuid.uuid4()),
                "turn_id": 1,
                "timestamp_ms": now_epoch_ms(),
                "user_input": {"command": "gmail.threads.search", "query": query, "max_results": max_results},
                "google_api_calls": google_api_calls,
                "final_structured_summary": payload,
            }
        )
    _emit_gmail(c.format, payload, json_indent=c.json_indent)


@gmail_threads_app.command("get")
def gmail_threads_get(ctx: typer.Context, thread_id: str = typer.Argument(...)) -> None:
    """
    Fetch a Gmail thread (deterministic).

    Example:
      - `ceo gmail threads get <thread_id>`
    """
    c: GmailContext = ctx.obj
    scopes = ["https://www.googleapis.com/auth/gmail.modify", "https://www.googleapis.com/auth/gmail.send"]
    if c.people_enabled:
        scopes.append("https://www.googleapis.com/auth/contacts.readonly")
        if c.people_include_other_contacts:
            scopes.append("https://www.googleapis.com/auth/contacts.other.readonly")
    creds = load_credentials(scopes=scopes, credentials_path=c.credentials_path, token_path=c.token_path)
    google_api_calls: list[dict[str, Any]] = []
    gmail = GmailClient(credentials=creds, google_api_calls=google_api_calls, user_id=c.user_id)
    out = gmail.get_thread(thread_id=thread_id)
    payload = {"ok": True, "intent": "read_thread", "time_zone": c.time_zone, "data": out, "errors": []}
    if c.trace_path:
        JsonlTraceWriter(c.trace_path).append(
            {
                "conversation_id": str(uuid.uuid4()),
                "turn_id": 1,
                "timestamp_ms": now_epoch_ms(),
                "user_input": {"command": "gmail.threads.get", "thread_id": thread_id},
                "google_api_calls": google_api_calls,
                "final_structured_summary": payload,
            }
        )
    _emit_gmail(c.format, payload, json_indent=c.json_indent)


@gmail_threads_app.command("trash")
def gmail_threads_trash(ctx: typer.Context, thread_id: str = typer.Argument(...)) -> None:
    """
    Move a Gmail thread to trash (deterministic, write-gated).

    Example:
      - `ceo gmail --yes threads trash <thread_id>`
    """
    c: GmailContext = ctx.obj
    if not _confirm_write("gmail_trash_thread", {"thread_id": thread_id}, yes=c.yes):
        raise typer.BadParameter("Not approved")
    scopes = ["https://www.googleapis.com/auth/gmail.modify", "https://www.googleapis.com/auth/gmail.send"]
    if c.people_enabled:
        scopes.append("https://www.googleapis.com/auth/contacts.readonly")
        if c.people_include_other_contacts:
            scopes.append("https://www.googleapis.com/auth/contacts.other.readonly")
    creds = load_credentials(scopes=scopes, credentials_path=c.credentials_path, token_path=c.token_path)
    google_api_calls: list[dict[str, Any]] = []
    gmail = GmailClient(credentials=creds, google_api_calls=google_api_calls, user_id=c.user_id)
    out = gmail.trash_thread(thread_id=thread_id)
    payload = {"ok": True, "intent": "label", "time_zone": c.time_zone, "data": out, "errors": []}
    if c.trace_path:
        JsonlTraceWriter(c.trace_path).append(
            {
                "conversation_id": str(uuid.uuid4()),
                "turn_id": 1,
                "timestamp_ms": now_epoch_ms(),
                "user_input": {"command": "gmail.threads.trash", "thread_id": thread_id},
                "google_api_calls": google_api_calls,
                "final_structured_summary": payload,
            }
        )
    _emit_gmail(c.format, payload, json_indent=c.json_indent)


@gmail_threads_app.command("labels")
def gmail_threads_labels(
    ctx: typer.Context,
    thread_id: str = typer.Argument(...),
    add: list[str] = typer.Option(None, "--add", help="Label IDs to add (e.g., STARRED)"),
    remove: list[str] = typer.Option(None, "--remove", help="Label IDs to remove (e.g., UNREAD, INBOX)"),
) -> None:
    """
    Modify labels on a thread (deterministic, write-gated).

    Examples:
      - Mark read: `ceo gmail --yes threads labels <thread_id> --remove UNREAD`
      - Archive:   `ceo gmail --yes threads labels <thread_id> --remove INBOX`
      - Star:      `ceo gmail --yes threads labels <thread_id> --add STARRED`
    """
    c: GmailContext = ctx.obj
    if not _confirm_write("gmail_modify_thread_labels", {"thread_id": thread_id, "add": add, "remove": remove}, yes=c.yes):
        raise typer.BadParameter("Not approved")

    scopes = ["https://www.googleapis.com/auth/gmail.modify", "https://www.googleapis.com/auth/gmail.send"]
    if c.people_enabled:
        scopes.append("https://www.googleapis.com/auth/contacts.readonly")
        if c.people_include_other_contacts:
            scopes.append("https://www.googleapis.com/auth/contacts.other.readonly")
    creds = load_credentials(scopes=scopes, credentials_path=c.credentials_path, token_path=c.token_path)

    google_api_calls: list[dict[str, Any]] = []
    gmail = GmailClient(credentials=creds, google_api_calls=google_api_calls, user_id=c.user_id)
    out = gmail.modify_thread_labels(thread_id=thread_id, add_label_ids=add or None, remove_label_ids=remove or None)
    payload = {"ok": True, "intent": "label", "time_zone": c.time_zone, "data": out, "errors": []}
    if c.trace_path:
        JsonlTraceWriter(c.trace_path).append(
            {
                "conversation_id": str(uuid.uuid4()),
                "turn_id": 1,
                "timestamp_ms": now_epoch_ms(),
                "user_input": {"command": "gmail.threads.labels", "thread_id": thread_id, "add": add, "remove": remove},
                "google_api_calls": google_api_calls,
                "final_structured_summary": payload,
            }
        )
    _emit_gmail(c.format, payload, json_indent=c.json_indent)


@gmail_drafts_app.command("create")
def gmail_drafts_create(
    ctx: typer.Context,
    to: list[str] = typer.Option(..., "--to"),
    subject: str = typer.Option(..., "--subject"),
    body_text: str | None = typer.Option(None, "--body-text"),
    body_html: str | None = typer.Option(None, "--body-html"),
    cc: list[str] = typer.Option(None, "--cc"),
    bcc: list[str] = typer.Option(None, "--bcc"),
    thread_id: str | None = typer.Option(None, "--thread-id"),
    in_reply_to: str | None = typer.Option(None, "--in-reply-to"),
    references: list[str] = typer.Option(None, "--references"),
) -> None:
    """
    Create a Gmail draft (deterministic, write-gated).

    Example:
      - `ceo gmail --yes drafts create --to bryson96790@gmail.com --subject "Test" --body-text "Hello..."`
    """
    c: GmailContext = ctx.obj
    if not _confirm_write(
        "gmail_create_draft",
        {"to": to, "cc": cc, "bcc": bcc, "subject": subject, "thread_id": thread_id},
        yes=c.yes,
    ):
        raise typer.BadParameter("Not approved")

    scopes = ["https://www.googleapis.com/auth/gmail.modify", "https://www.googleapis.com/auth/gmail.send"]
    if c.people_enabled:
        scopes.append("https://www.googleapis.com/auth/contacts.readonly")
        if c.people_include_other_contacts:
            scopes.append("https://www.googleapis.com/auth/contacts.other.readonly")
    creds = load_credentials(scopes=scopes, credentials_path=c.credentials_path, token_path=c.token_path)

    google_api_calls: list[dict[str, Any]] = []
    gmail = GmailClient(credentials=creds, google_api_calls=google_api_calls, user_id=c.user_id)
    out = gmail.create_draft(
        to=to,
        subject=subject,
        body_text=body_text,
        body_html=body_html,
        cc=cc or None,
        bcc=bcc or None,
        thread_id=thread_id,
        in_reply_to=in_reply_to,
        references=references or None,
    )
    payload = {"ok": True, "intent": "draft_email", "time_zone": c.time_zone, "data": out, "errors": []}
    if c.trace_path:
        JsonlTraceWriter(c.trace_path).append(
            {
                "conversation_id": str(uuid.uuid4()),
                "turn_id": 1,
                "timestamp_ms": now_epoch_ms(),
                "user_input": {"command": "gmail.drafts.create", "to": to, "subject": subject},
                "google_api_calls": google_api_calls,
                "final_structured_summary": payload,
            }
        )
    _emit_gmail(c.format, payload, json_indent=c.json_indent)

@gmail_drafts_app.command("reply")
def gmail_drafts_reply(
    ctx: typer.Context,
    thread_id: str = typer.Argument(...),
    body_text: str | None = typer.Option(None, "--body-text"),
    body_file: Path | None = typer.Option(None, "--body-file", help="Read body text from a file"),
    subject: str | None = typer.Option(None, "--subject", help="Override subject; otherwise uses thread subject"),
    to: list[str] | None = typer.Option(None, "--to", help="Override recipient(s) instead of inferring from thread"),
    cc: list[str] | None = typer.Option(None, "--cc"),
    reply_all: bool = typer.Option(False, "--reply-all/--no-reply-all"),
    self_email: str = typer.Option(_env("CEO_SELF_EMAIL") or "bryson@carbonrobotics.com", "--self-email"),
    allow_non_test_recipients: bool = typer.Option(
        False,
        "--allow-non-test-recipients/--no-allow-non-test-recipients",
        help="Safety switch: by default, blocks recipients other than the two test emails.",
    ),
) -> None:
    """
    Create a reply draft in an existing thread with correct threading headers (deterministic, write-gated).

    Examples:
      - Simple reply: `ceo gmail --yes drafts reply <thread_id> --body-text "Thanks — received."`
      - Reply-all (still write-gated): `ceo gmail --yes drafts reply <thread_id> --reply-all --body-text "Thanks all."`

    Safety:
      - By default, blocks recipients other than the two test emails; override with `--allow-non-test-recipients`.
    """
    c: GmailContext = ctx.obj
    if body_file is not None:
        if not body_file.exists():
            raise typer.BadParameter(f"Body file not found: {body_file}")
        body_text = body_file.read_text(encoding="utf-8")
    body_text = (body_text or "").strip()
    if not body_text:
        raise typer.BadParameter("Provide --body-text or --body-file")

    scopes = ["https://www.googleapis.com/auth/gmail.modify", "https://www.googleapis.com/auth/gmail.send"]
    if c.people_enabled:
        scopes.append("https://www.googleapis.com/auth/contacts.readonly")
        if c.people_include_other_contacts:
            scopes.append("https://www.googleapis.com/auth/contacts.other.readonly")
    creds = load_credentials(scopes=scopes, credentials_path=c.credentials_path, token_path=c.token_path)

    google_api_calls: list[dict[str, Any]] = []
    gmail = GmailClient(credentials=creds, google_api_calls=google_api_calls, user_id=c.user_id)

    default_headers = ["From", "To", "Cc", "Bcc", "Subject", "Date", "Message-Id", "In-Reply-To", "References", "Reply-To"]
    thread_out = gmail.get_thread(thread_id=thread_id, format="metadata", metadata_headers=default_headers)
    thread = thread_out.get("thread") if isinstance(thread_out, dict) else None
    thread2 = thread if isinstance(thread, dict) else {}
    messages = thread2.get("messages") if isinstance(thread2.get("messages"), list) else []
    if not messages:
        raise typer.BadParameter(f"No messages found for thread_id={thread_id}")

    latest: dict[str, Any] | None = None
    latest_ms = -1
    for m in messages:
        if not isinstance(m, dict):
            continue
        ms = m.get("internal_date_ms") if isinstance(m.get("internal_date_ms"), int) else 0
        if ms >= latest_ms:
            latest_ms = ms
            latest = m
    latest = latest or {}
    hdrs = latest.get("headers") if isinstance(latest.get("headers"), dict) else {}

    plan = build_reply_plan(
        thread_id=thread_id,
        latest_message_headers=hdrs,
        self_email=self_email,
        reply_all=bool(reply_all),
        subject_override=subject,
    )

    to_final = normalize_emails(to if isinstance(to, list) and to else plan.to)
    cc_final = normalize_emails(cc if isinstance(cc, list) and cc else plan.cc)
    if not to_final:
        raise typer.BadParameter("Could not infer recipient; pass --to explicitly")
    try:
        enforce_test_recipients(to_final + cc_final, allow_non_test=bool(allow_non_test_recipients))
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc

    if not _confirm_write(
        "gmail_create_draft",
        {"to": to_final, "cc": cc_final, "subject": plan.subject, "thread_id": thread_id},
        yes=c.yes,
    ):
        raise typer.BadParameter("Not approved")

    out = gmail.create_draft(
        to=to_final,
        cc=cc_final or None,
        subject=plan.subject,
        body_text=body_text,
        thread_id=thread_id,
        in_reply_to=plan.in_reply_to,
        references=plan.references or None,
    )

    payload = {
        "ok": True,
        "intent": "draft_email",
        "time_zone": c.time_zone,
        "data": {"plan": plan.to_dict(), "draft": out},
        "errors": [],
    }
    if c.trace_path:
        JsonlTraceWriter(c.trace_path).append(
            {
                "conversation_id": str(uuid.uuid4()),
                "turn_id": 1,
                "timestamp_ms": now_epoch_ms(),
                "user_input": {"command": "gmail.drafts.reply", "thread_id": thread_id},
                "google_api_calls": google_api_calls,
                "final_structured_summary": payload,
            }
        )
    _emit_gmail(c.format, payload, json_indent=c.json_indent)


@gmail_drafts_app.command("send")
def gmail_drafts_send(ctx: typer.Context, draft_id: str = typer.Argument(...)) -> None:
    """
    Send a Gmail draft (deterministic, write-gated).

    Example:
      - `ceo gmail --yes drafts send <draft_id>`
    """
    c: GmailContext = ctx.obj
    if not _confirm_write("gmail_send_draft", {"draft_id": draft_id}, yes=c.yes):
        raise typer.BadParameter("Not approved")

    scopes = ["https://www.googleapis.com/auth/gmail.modify", "https://www.googleapis.com/auth/gmail.send"]
    if c.people_enabled:
        scopes.append("https://www.googleapis.com/auth/contacts.readonly")
        if c.people_include_other_contacts:
            scopes.append("https://www.googleapis.com/auth/contacts.other.readonly")
    creds = load_credentials(scopes=scopes, credentials_path=c.credentials_path, token_path=c.token_path)

    google_api_calls: list[dict[str, Any]] = []
    gmail = GmailClient(credentials=creds, google_api_calls=google_api_calls, user_id=c.user_id)
    out = gmail.send_draft(draft_id=draft_id)
    payload = {"ok": True, "intent": "send_email", "time_zone": c.time_zone, "data": out, "errors": []}
    if c.trace_path:
        JsonlTraceWriter(c.trace_path).append(
            {
                "conversation_id": str(uuid.uuid4()),
                "turn_id": 1,
                "timestamp_ms": now_epoch_ms(),
                "user_input": {"command": "gmail.drafts.send", "draft_id": draft_id},
                "google_api_calls": google_api_calls,
                "final_structured_summary": payload,
            }
        )
    _emit_gmail(c.format, payload, json_indent=c.json_indent)


@gmail_attachments_app.command("list")
def gmail_attachments_list(ctx: typer.Context, message_id: str = typer.Argument(...)) -> None:
    """
    List attachments on a Gmail message (deterministic).

    Example:
      - `ceo gmail attachments list <message_id>`
    """
    c: GmailContext = ctx.obj
    scopes = ["https://www.googleapis.com/auth/gmail.modify", "https://www.googleapis.com/auth/gmail.send"]
    if c.people_enabled:
        scopes.append("https://www.googleapis.com/auth/contacts.readonly")
        if c.people_include_other_contacts:
            scopes.append("https://www.googleapis.com/auth/contacts.other.readonly")
    creds = load_credentials(scopes=scopes, credentials_path=c.credentials_path, token_path=c.token_path)

    google_api_calls: list[dict[str, Any]] = []
    gmail = GmailClient(credentials=creds, google_api_calls=google_api_calls, user_id=c.user_id)
    msg = gmail.get_message(message_id=message_id, format="full")
    m = msg.get("message") if isinstance(msg, dict) else None
    m2 = m if isinstance(m, dict) else {}
    attachments = [a.to_dict() for a in list_attachments_from_normalized_message(m2)]
    payload = {
        "ok": True,
        "intent": "read_thread",
        "time_zone": c.time_zone,
        "data": {"message_id": message_id, "thread_id": m2.get("thread_id"), "attachments": attachments},
        "errors": [],
    }
    if c.trace_path:
        JsonlTraceWriter(c.trace_path).append(
            {
                "conversation_id": str(uuid.uuid4()),
                "turn_id": 1,
                "timestamp_ms": now_epoch_ms(),
                "user_input": {"command": "gmail.attachments.list", "message_id": message_id},
                "google_api_calls": google_api_calls,
                "final_structured_summary": payload,
            }
        )
    _emit_gmail(c.format, payload, json_indent=c.json_indent)


@gmail_attachments_app.command("download")
def gmail_attachments_download(
    ctx: typer.Context,
    message_id: str = typer.Argument(...),
    out_dir: Path | None = typer.Option(None, "--out-dir"),
    manifest_path: Path | None = typer.Option(None, "--manifest-path"),
    max_total_bytes: int = typer.Option(50_000_000, "--max-total-bytes"),
    max_attachment_bytes: int = typer.Option(25_000_000, "--max-attachment-bytes"),
    overwrite: bool = typer.Option(False, "--overwrite/--no-overwrite"),
    dry_run: bool = typer.Option(False, "--dry-run"),
) -> None:
    """
    Download attachments for a message into the local warehouse (deterministic).

    Examples:
      - Dry-run: `ceo gmail attachments download <message_id> --dry-run`
      - Download: `ceo gmail attachments download <message_id>`
    """
    c: GmailContext = ctx.obj
    scopes = ["https://www.googleapis.com/auth/gmail.modify", "https://www.googleapis.com/auth/gmail.send"]
    if c.people_enabled:
        scopes.append("https://www.googleapis.com/auth/contacts.readonly")
        if c.people_include_other_contacts:
            scopes.append("https://www.googleapis.com/auth/contacts.other.readonly")
    creds = load_credentials(scopes=scopes, credentials_path=c.credentials_path, token_path=c.token_path)

    google_api_calls: list[dict[str, Any]] = []
    gmail = GmailClient(credentials=creds, google_api_calls=google_api_calls, user_id=c.user_id)
    msg = gmail.get_message(message_id=message_id, format="full")
    m = msg.get("message") if isinstance(msg, dict) else None
    m2 = m if isinstance(m, dict) else {}
    thread_id = m2.get("thread_id") if isinstance(m2.get("thread_id"), str) else None
    attachments = list_attachments_from_normalized_message(m2)

    out_base = out_dir or _default_gmail_attachments_dir(profile=c.profile, message_id=message_id)
    manifest = manifest_path or _default_gmail_attachments_manifest_path(profile=c.profile)

    max_total_bytes = max(0, min(int(max_total_bytes), 2_000_000_000))
    max_attachment_bytes = max(0, min(int(max_attachment_bytes), 2_000_000_000))

    import hashlib
    import base64

    downloaded: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    total = 0

    for a in attachments:
        if a.size is not None and a.size > max_attachment_bytes:
            skipped.append({"filename": a.filename, "reason": "too_large", "size": a.size})
            continue
        if max_total_bytes and total >= max_total_bytes:
            skipped.append({"filename": a.filename, "reason": "max_total_reached"})
            break

        safe_name = sanitize_filename(a.filename)
        dest = out_base / safe_name
        if dest.exists() and not overwrite:
            skipped.append({"filename": a.filename, "reason": "exists", "path": str(dest)})
            continue

        if dry_run:
            downloaded.append({"filename": a.filename, "attachment_id": a.attachment_id, "path": str(dest), "dry_run": True})
            continue

        blob = gmail.get_attachment(message_id=message_id, attachment_id=a.attachment_id)
        data = blob.get("data")
        if not isinstance(data, str) or not data.strip():
            skipped.append({"filename": a.filename, "reason": "no_data"})
            continue
        raw = base64.urlsafe_b64decode((data + "=" * (-len(data) % 4)).encode("ascii"))
        if max_attachment_bytes and len(raw) > max_attachment_bytes:
            skipped.append({"filename": a.filename, "reason": "too_large_decoded", "size": len(raw)})
            continue
        if max_total_bytes and (total + len(raw)) > max_total_bytes:
            skipped.append({"filename": a.filename, "reason": "max_total_reached"})
            break

        written = write_attachment_raw_bytes(dest, raw)
        total += written
        sha256 = hashlib.sha256(raw).hexdigest()

        rec = {
            "schema_version": "gmail_attachment_v1",
            "fetched_at_ms": now_epoch_ms(),
            "message_id": message_id,
            "thread_id": thread_id,
            "attachment_id": a.attachment_id,
            "filename": a.filename,
            "saved_filename": safe_name,
            "mime_type": a.mime_type,
            "size": written,
            "sha256": sha256,
            "path": str(dest),
        }
        downloaded.append(rec)

    if downloaded and not dry_run:
        append_jsonl(manifest, downloaded)

    payload = {
        "ok": True,
        "intent": "unknown",
        "time_zone": c.time_zone,
        "data": {
            "message_id": message_id,
            "thread_id": thread_id,
            "out_dir": str(out_base),
            "manifest_path": str(manifest),
            "attachment_count": len(attachments),
            "downloaded_count": len([r for r in downloaded if isinstance(r, dict) and not r.get("dry_run")]),
            "skipped_count": len(skipped),
            "total_bytes_written": total,
            "downloaded": downloaded[:50],
            "skipped": skipped[:50],
        },
        "errors": [],
    }
    if c.trace_path:
        JsonlTraceWriter(c.trace_path).append(
            {
                "conversation_id": str(uuid.uuid4()),
                "turn_id": 1,
                "timestamp_ms": now_epoch_ms(),
                "user_input": {"command": "gmail.attachments.download", "message_id": message_id},
                "google_api_calls": google_api_calls,
                "final_structured_summary": payload,
            }
        )
    _emit_gmail(c.format, payload, json_indent=c.json_indent)


@gmail_attachments_app.command("extract-text")
def gmail_attachments_extract_text(
    ctx: typer.Context,
    message_id: str = typer.Argument(...),
    manifest_path: Path | None = typer.Option(None, "--manifest-path", help="attachments_manifest_v1.jsonl (defaults under warehouse)"),
    messages_path: Path | None = typer.Option(None, "--messages-path", help="messages_metadata_v1.jsonl (defaults under warehouse)"),
    out: Path | None = typer.Option(None, "--out", help="Output JSONL path for extracted attachment text"),
    chunks_out: Path | None = typer.Option(None, "--chunks-out", help="Chunks JSONL path to append extracted attachment text chunks"),
    max_chars: int = typer.Option(200_000, "--max-chars", help="Max extracted characters per attachment"),
    max_chars_per_chunk: int = typer.Option(4000, "--max-chars-per-chunk"),
    max_attachments: int = typer.Option(50, "--max-attachments"),
    dedupe: bool = typer.Option(True, "--dedupe/--no-dedupe"),
) -> None:
    """
    Extract text from *already-downloaded* attachments for a message (deterministic, no network).

    Typical flow:
      - `ceo gmail attachments download <message_id>`
      - `ceo gmail attachments extract-text <message_id>`
      - `ceo gmail warehouse chunks-search "keyword" --has-attachments --limit 20`

    - Reads `attachments_manifest_v1.jsonl` to locate files on disk.
    - Writes extracted text records to `attachment_text_v1.jsonl`.
    - Appends derived chunks into `chunks_v2.jsonl` for local search.
    """
    c: GmailContext = ctx.obj
    manifest = manifest_path or _default_gmail_attachments_manifest_path(profile=c.profile)
    if not manifest.exists():
        raise typer.BadParameter(f"Attachment manifest not found: {manifest}")

    messages_meta_path = messages_path or _default_gmail_messages_out_path(profile=c.profile)
    out_path = out or _default_gmail_attachment_text_out_path(profile=c.profile)
    chunks_path = chunks_out or _default_gmail_chunks_out_path(profile=c.profile)

    max_chars = max(0, min(int(max_chars), 5_000_000))
    max_chars_per_chunk = max(1, min(int(max_chars_per_chunk), 200_000))
    max_attachments = max(1, min(int(max_attachments), 10_000))

    msg_meta = load_gmail_message_metadata(messages_path=messages_meta_path, message_id=message_id)
    thread_id = msg_meta.get("thread_id") if isinstance(msg_meta, dict) and isinstance(msg_meta.get("thread_id"), str) else None
    headers = msg_meta.get("headers") if isinstance(msg_meta, dict) and isinstance(msg_meta.get("headers"), dict) else {}
    internal_date_ms = msg_meta.get("internal_date_ms") if isinstance(msg_meta, dict) and isinstance(msg_meta.get("internal_date_ms"), int) else None
    query = msg_meta.get("query") if isinstance(msg_meta, dict) and isinstance(msg_meta.get("query"), str) else None

    manifest_recs = iter_attachment_manifest_records(manifest_path=manifest, message_id=message_id)
    candidates: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str]] = set()
    for r in manifest_recs:
        sha = r.get("sha256") if isinstance(r.get("sha256"), str) else ""
        p = r.get("path") if isinstance(r.get("path"), str) else ""
        if not sha or not p:
            continue
        key = (sha, p)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        candidates.append(r)
        if len(candidates) >= max_attachments:
            break

    existing_text_ids: set[str] = set()
    existing_chunk_ids: set[str] = set()
    if dedupe:
        existing_text_ids = iter_existing_message_ids(out_path)
        existing_chunk_ids = iter_existing_message_ids(chunks_path)

    extracted_records: list[dict[str, Any]] = []
    emitted_chunks: list[dict[str, Any]] = []
    extracted_summaries: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    skipped_existing = 0
    chunks_skipped_existing = 0

    for r in candidates:
        sha256 = r.get("sha256") if isinstance(r.get("sha256"), str) else None
        path_s = r.get("path") if isinstance(r.get("path"), str) else None
        if not sha256 or not path_s:
            continue
        ap = Path(path_s)
        mime_type = r.get("mime_type") if isinstance(r.get("mime_type"), str) else None

        extraction = extract_text_from_file(path=ap, mime_type=mime_type, max_chars=max_chars)
        if not extraction.ok or not isinstance(extraction.text, str) or not extraction.text.strip():
            skipped.append(
                {
                    "sha256": sha256,
                    "filename": r.get("filename"),
                    "mime_type": mime_type,
                    "path": path_s,
                    "reason": extraction.error or "no_text",
                }
            )
            continue

        rec_id = f"{message_id}:{sha256}"
        if dedupe and rec_id in existing_text_ids:
            skipped_existing += 1
            continue

        rec = {
            "schema_version": "gmail_attachment_text_v1",
            "id": rec_id,
            "fetched_at_ms": now_epoch_ms(),
            "message_id": message_id,
            "thread_id": thread_id,
            "query": query,
            "internal_date_ms": internal_date_ms,
            "message_headers": headers,
            "sha256": sha256,
            "filename": r.get("filename"),
            "saved_filename": r.get("saved_filename"),
            "mime_type": mime_type,
            "size": r.get("size"),
            "path": path_s,
            "extractor": extraction.extractor,
            "truncated": extraction.truncated,
            "text": extraction.text,
            "extraction": extraction.to_dict(),
            "evidence": [{"kind": "attachment_manifest", "uri": str(manifest), "sha256": sha256, "path": path_s}],
        }
        extracted_records.append(rec)
        existing_text_ids.add(rec_id)
        extracted_summaries.append(
            {
                "id": rec_id,
                "filename": r.get("filename"),
                "mime_type": mime_type,
                "extractor": extraction.extractor,
                "chars": len(extraction.text),
                "truncated": extraction.truncated,
            }
        )

        chunks = build_chunks_from_gmail_attachment_text_record(rec, max_chars_per_chunk=max_chars_per_chunk)
        for ch in chunks:
            cid = ch.get("id")
            if not isinstance(cid, str) or not cid:
                continue
            if dedupe and cid in existing_chunk_ids:
                chunks_skipped_existing += 1
                continue
            ch["fetched_at_ms"] = now_epoch_ms()
            emitted_chunks.append(ch)
            existing_chunk_ids.add(cid)

        if len(extracted_records) >= 200:
            append_jsonl(out_path, extracted_records)
            extracted_records = []
        if len(emitted_chunks) >= 2000:
            append_jsonl(chunks_path, emitted_chunks)
            emitted_chunks = []

    if extracted_records:
        append_jsonl(out_path, extracted_records)
    if emitted_chunks:
        append_jsonl(chunks_path, emitted_chunks)

    payload = {
        "ok": True,
        "intent": "unknown",
        "time_zone": c.time_zone,
        "data": {
            "message_id": message_id,
            "thread_id": thread_id,
            "manifest_path": str(manifest),
            "messages_path": str(messages_meta_path),
            "out_path": str(out_path),
            "chunks_out": str(chunks_path),
            "dedupe": dedupe,
            "max_chars": max_chars,
            "max_chars_per_chunk": max_chars_per_chunk,
            "candidates": len(candidates),
            "extracted": extracted_summaries[:50],
            "extracted_count": len(extracted_summaries),
            "skipped_existing": skipped_existing,
            "chunks_skipped_existing": chunks_skipped_existing,
            "skipped": skipped[:50],
        },
        "errors": [],
    }
    _emit_gmail(c.format, payload, json_indent=c.json_indent)


def _default_gmail_ingest_out_path(*, profile: str) -> Path:
    return Path(".secrets") / profile / "warehouse" / "gmail" / "messages_metadata_v1.jsonl"


def _default_gmail_ingest_checkpoint_path(*, profile: str) -> Path:
    return Path(".secrets") / profile / "warehouse" / "gmail" / "checkpoints" / "messages_checkpoint_v1.json"


def _default_gmail_bodies_out_path(*, profile: str) -> Path:
    return Path(".secrets") / profile / "warehouse" / "gmail" / "message_bodies_v1.jsonl"


def _default_gmail_bodies_checkpoint_path(*, profile: str) -> Path:
    return Path(".secrets") / profile / "warehouse" / "gmail" / "checkpoints" / "bodies_checkpoint_v1.json"

def _default_gmail_chunks_out_path(*, profile: str) -> Path:
    return Path(".secrets") / profile / "warehouse" / "gmail" / "chunks_v2.jsonl"


def _default_gmail_chunks_search_path(*, profile: str) -> Path:
    """
    Prefer the latest chunks file if present, but fall back to older versions.
    """
    v2 = Path(".secrets") / profile / "warehouse" / "gmail" / "chunks_v2.jsonl"
    if v2.exists():
        return v2
    v1 = Path(".secrets") / profile / "warehouse" / "gmail" / "chunks_v1.jsonl"
    return v1

def _default_gmail_messages_out_path(*, profile: str) -> Path:
    return Path(".secrets") / profile / "warehouse" / "gmail" / "messages_metadata_v1.jsonl"

def _default_gmail_attachments_dir(*, profile: str, message_id: str) -> Path:
    return Path(".secrets") / profile / "warehouse" / "gmail" / "attachments" / message_id


def _default_gmail_attachments_manifest_path(*, profile: str) -> Path:
    return Path(".secrets") / profile / "warehouse" / "gmail" / "attachments_manifest_v1.jsonl"

def _default_gmail_attachment_text_out_path(*, profile: str) -> Path:
    return Path(".secrets") / profile / "warehouse" / "gmail" / "attachment_text_v1.jsonl"


@gmail_ingest_app.command("messages")
def gmail_ingest_messages(
    ctx: typer.Context,
    query: str = typer.Argument(..., help="Gmail search query, e.g. 'newer_than:730d' or 'after:2024/01/01 before:2026/01/01'"),
    out: Path | None = typer.Option(None, "--out", help="Output JSONL path (defaults under .secrets/<profile>/warehouse/...)"),
    checkpoint_path: Path | None = typer.Option(None, "--checkpoint-path", help="Checkpoint JSON path (defaults under .secrets/<profile>/warehouse/...)"),
    resume: bool = typer.Option(True, "--resume/--no-resume", help="Resume from checkpoint if it matches query+out"),
    dedupe: bool = typer.Option(True, "--dedupe/--no-dedupe", help="Skip message ids already present in output JSONL"),
    max_messages: int = typer.Option(5000, "--max-messages", help="Stop after ingesting this many new messages"),
    page_size: int = typer.Option(200, "--page-size", help="Gmail list page size (max 500)"),
    include_spam_trash: bool = typer.Option(False, "--include-spam-trash/--no-include-spam-trash"),
) -> None:
    """
    Deterministically backfill Gmail message *metadata* into a local JSONL file.

    Output lines contain stable normalized schema suitable for later chunking / embedding / extraction.
    """
    c: GmailContext = ctx.obj
    out_path = out or _default_gmail_ingest_out_path(profile=c.profile)
    ckpt_path = checkpoint_path or _default_gmail_ingest_checkpoint_path(profile=c.profile)

    scopes = ["https://www.googleapis.com/auth/gmail.modify", "https://www.googleapis.com/auth/gmail.send"]
    if c.people_enabled:
        scopes.append("https://www.googleapis.com/auth/contacts.readonly")
        if c.people_include_other_contacts:
            scopes.append("https://www.googleapis.com/auth/contacts.other.readonly")
    creds = load_credentials(scopes=scopes, credentials_path=c.credentials_path, token_path=c.token_path)

    google_api_calls: list[dict[str, Any]] = []
    gmail = GmailClient(credentials=creds, google_api_calls=google_api_calls, user_id=c.user_id)

    existing_ids: set[str] = set()
    if dedupe:
        existing_ids = iter_existing_message_ids(out_path)

    page_token: str | None = None
    processed_so_far = 0
    if resume:
        ckpt = load_checkpoint(ckpt_path)
        if ckpt is not None and ckpt.query == query and Path(ckpt.out_path) == out_path and ckpt.next_page_token:
            page_token = ckpt.next_page_token
            processed_so_far = ckpt.processed

    fetched = 0
    skipped = 0
    page_size = max(1, min(int(page_size), 500))
    max_messages = max(1, min(int(max_messages), 1_000_000))

    default_headers = ["From", "To", "Cc", "Bcc", "Subject", "Date", "Message-Id", "In-Reply-To", "References"]

    while fetched < max_messages:
        listed = gmail.search_messages(
            query=query,
            max_results=min(page_size, max_messages - fetched),
            page_token=page_token,
            include_spam_trash=include_spam_trash,
        )
        msgs = listed.get("messages", [])
        if not isinstance(msgs, list) or not msgs:
            page_token = None
            break

        records: list[dict[str, Any]] = []
        for m in msgs:
            if fetched >= max_messages:
                break
            if not isinstance(m, dict):
                continue
            mid = m.get("id")
            if not isinstance(mid, str) or not mid:
                continue
            if dedupe and mid in existing_ids:
                skipped += 1
                continue

            out = gmail.get_message(message_id=mid, format="metadata", metadata_headers=default_headers)
            message = out.get("message")
            if not isinstance(message, dict):
                continue

            record = {
                "schema_version": "gmail_message_metadata_v1",
                "fetched_at_ms": now_epoch_ms(),
                "query": query,
                "message": message,
            }
            records.append(record)
            existing_ids.add(mid)
            fetched += 1

        if records:
            append_jsonl(out_path, records)

        page_token = listed.get("next_page_token") if isinstance(listed.get("next_page_token"), str) else None
        processed_so_far += len(msgs)

        save_checkpoint(
            ckpt_path,
            new_checkpoint(query=query, out_path=out_path, next_page_token=page_token, processed=processed_so_far),
        )

        if not page_token:
            break

    payload = {
        "ok": True,
        "intent": "search",
        "time_zone": c.time_zone,
        "data": {
            "query": query,
            "out_path": str(out_path),
            "checkpoint_path": str(ckpt_path),
            "resume": resume,
            "dedupe": dedupe,
            "page_size": page_size,
            "include_spam_trash": include_spam_trash,
            "fetched": fetched,
            "skipped_existing": skipped,
            "processed_messages_from_api": processed_so_far,
            "next_page_token": page_token,
        },
        "errors": [],
    }

    if c.trace_path:
        JsonlTraceWriter(c.trace_path).append(
            {
                "conversation_id": str(uuid.uuid4()),
                "turn_id": 1,
                "timestamp_ms": now_epoch_ms(),
                "user_input": {"command": "gmail.ingest.messages", "query": query},
                "google_api_calls": google_api_calls,
                "final_structured_summary": payload,
            }
        )
    _emit_gmail(c.format, payload, json_indent=c.json_indent)


@gmail_ingest_app.command("bodies")
def gmail_ingest_bodies(
    ctx: typer.Context,
    query: str = typer.Argument(..., help="Gmail search query, e.g. 'newer_than:30d'"),
    out: Path | None = typer.Option(None, "--out", help="Output JSONL path for extracted bodies"),
    checkpoint_path: Path | None = typer.Option(None, "--checkpoint-path"),
    resume: bool = typer.Option(True, "--resume/--no-resume"),
    dedupe: bool = typer.Option(True, "--dedupe/--no-dedupe"),
    max_messages: int = typer.Option(2000, "--max-messages"),
    page_size: int = typer.Option(100, "--page-size"),
    include_spam_trash: bool = typer.Option(False, "--include-spam-trash/--no-include-spam-trash"),
    max_chars: int = typer.Option(50_000, "--max-chars", help="Max characters per body (plain/html)"),
) -> None:
    """Backfill Gmail message bodies into JSONL (size-limited, deterministic)."""
    c: GmailContext = ctx.obj
    out_path = out or _default_gmail_bodies_out_path(profile=c.profile)
    ckpt_path = checkpoint_path or _default_gmail_bodies_checkpoint_path(profile=c.profile)

    scopes = ["https://www.googleapis.com/auth/gmail.modify", "https://www.googleapis.com/auth/gmail.send"]
    if c.people_enabled:
        scopes.append("https://www.googleapis.com/auth/contacts.readonly")
        if c.people_include_other_contacts:
            scopes.append("https://www.googleapis.com/auth/contacts.other.readonly")
    creds = load_credentials(scopes=scopes, credentials_path=c.credentials_path, token_path=c.token_path)

    google_api_calls: list[dict[str, Any]] = []
    gmail = GmailClient(credentials=creds, google_api_calls=google_api_calls, user_id=c.user_id)

    existing_ids: set[str] = set()
    if dedupe:
        existing_ids = iter_existing_message_ids(out_path)

    page_token: str | None = None
    processed_so_far = 0
    if resume:
        ckpt = load_checkpoint(ckpt_path)
        if ckpt is not None and ckpt.query == query and Path(ckpt.out_path) == out_path and ckpt.next_page_token:
            page_token = ckpt.next_page_token
            processed_so_far = ckpt.processed

    fetched = 0
    skipped = 0
    page_size = max(1, min(int(page_size), 500))
    max_messages = max(1, min(int(max_messages), 1_000_000))
    max_chars = max(0, min(int(max_chars), 2_000_000))

    default_headers = ["From", "To", "Cc", "Bcc", "Subject", "Date", "Message-Id", "In-Reply-To", "References"]

    while fetched < max_messages:
        listed = gmail.search_messages(
            query=query,
            max_results=min(page_size, max_messages - fetched),
            page_token=page_token,
            include_spam_trash=include_spam_trash,
        )
        msgs = listed.get("messages", [])
        if not isinstance(msgs, list) or not msgs:
            page_token = None
            break

        records: list[dict[str, Any]] = []
        for m in msgs:
            if fetched >= max_messages:
                break
            if not isinstance(m, dict):
                continue
            mid = m.get("id")
            if not isinstance(mid, str) or not mid:
                continue
            if dedupe and mid in existing_ids:
                skipped += 1
                continue

            raw = gmail.get_message_raw(message_id=mid, format="full")
            meta_out = gmail.get_message(message_id=mid, format="metadata", metadata_headers=default_headers)
            meta = meta_out.get("message") if isinstance(meta_out, dict) else None
            if not isinstance(meta, dict):
                meta = {"id": mid, "thread_id": m.get("thread_id")}

            body = extract_message_bodies(raw, max_chars=max_chars)
            records.append(
                {
                    "schema_version": "gmail_message_body_v1",
                    "fetched_at_ms": now_epoch_ms(),
                    "query": query,
                    "id": mid,
                    "thread_id": raw.get("threadId") if isinstance(raw.get("threadId"), str) else None,
                    "message": meta,
                    "body": body,
                }
            )
            existing_ids.add(mid)
            fetched += 1

        if records:
            append_jsonl(out_path, records)

        page_token = listed.get("next_page_token") if isinstance(listed.get("next_page_token"), str) else None
        processed_so_far += len(msgs)

        save_checkpoint(
            ckpt_path,
            new_checkpoint(query=query, out_path=out_path, next_page_token=page_token, processed=processed_so_far),
        )

        if not page_token:
            break

    payload = {
        "ok": True,
        "intent": "search",
        "time_zone": c.time_zone,
        "data": {
            "query": query,
            "out_path": str(out_path),
            "checkpoint_path": str(ckpt_path),
            "resume": resume,
            "dedupe": dedupe,
            "page_size": page_size,
            "include_spam_trash": include_spam_trash,
            "max_chars": max_chars,
            "fetched": fetched,
            "skipped_existing": skipped,
            "processed_messages_from_api": processed_so_far,
            "next_page_token": page_token,
        },
        "errors": [],
    }

    if c.trace_path:
        JsonlTraceWriter(c.trace_path).append(
            {
                "conversation_id": str(uuid.uuid4()),
                "turn_id": 1,
                "timestamp_ms": now_epoch_ms(),
                "user_input": {"command": "gmail.ingest.bodies", "query": query},
                "google_api_calls": google_api_calls,
                "final_structured_summary": payload,
            }
        )
    _emit_gmail(c.format, payload, json_indent=c.json_indent)


def _parse_email_addresses(header_value: str) -> list[tuple[str | None, str]]:
    # Returns (display_name, email) tuples.
    from email.utils import getaddresses

    pairs: list[tuple[str | None, str]] = []
    for name, addr in getaddresses([header_value]):
        email = (addr or "").strip()
        if not email:
            continue
        display = (name or "").strip()
        pairs.append((display if display else None, email))
    return pairs


@gmail_ingest_app.command("people")
def gmail_ingest_people(
    ctx: typer.Context,
    in_path: Path = typer.Argument(..., help="Input JSONL from `ceo gmail ingest messages` or `ceo gmail ingest bodies`"),
    max_records: int = typer.Option(1000000, "--max-records"),
) -> None:
    """Ingest correspondents from Gmail JSONL into the local People store (deterministic, no network)."""
    c: GmailContext = ctx.obj
    store = PeopleStore(path=c.people_store_path)

    if not in_path.exists():
        raise typer.BadParameter(f"Input file not found: {in_path}")

    max_records = max(1, min(int(max_records), 10_000_000))
    upserts: list[dict[str, Any]] = []
    scanned = 0

    import datetime as dt

    for raw_line in in_path.read_text(encoding="utf-8").splitlines():
        if scanned >= max_records:
            break
        line = raw_line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except Exception:  # noqa: BLE001
            continue
        if not isinstance(rec, dict):
            continue

        msg = rec.get("message")
        if not isinstance(msg, dict):
            continue
        headers = msg.get("headers")
        if not isinstance(headers, dict):
            continue

        internal_date_ms = msg.get("internal_date_ms")
        last_seen_iso: str | None = None
        if isinstance(internal_date_ms, int) and internal_date_ms > 0:
            last_seen_iso = dt.datetime.fromtimestamp(internal_date_ms / 1000, tz=dt.timezone.utc).isoformat().replace("+00:00", "Z")

        for key in ("from", "to", "cc", "bcc", "reply_to"):
            v = headers.get(key)
            if not isinstance(v, str) or not v.strip():
                continue
            for display_name, email in _parse_email_addresses(v):
                p: dict[str, Any] = {"email": email, "source": "gmail_seen"}
                if display_name:
                    p["display_name"] = display_name
                if last_seen_iso:
                    p["last_email_seen_at"] = last_seen_iso
                upserts.append(p)

        scanned += 1

        if len(upserts) >= 1000:
            store.upsert_many(upserts)
            upserts = []

    if upserts:
        store.upsert_many(upserts)

    payload = {
        "ok": True,
        "intent": "unknown",
        "time_zone": c.time_zone,
        "data": {
            "input_path": str(in_path),
            "records_scanned": scanned,
            "people_store_path": str(c.people_store_path),
            "stats": store.stats(),
        },
        "errors": [],
    }
    _emit_gmail(c.format, payload, json_indent=c.json_indent)

@gmail_extract_app.command("chunks")
def gmail_extract_chunks(
    ctx: typer.Context,
    in_path: Path = typer.Argument(..., help="Input JSONL from `ceo gmail ingest bodies`"),
    out: Path | None = typer.Option(None, "--out", help="Output JSONL path for chunks"),
    dedupe: bool = typer.Option(True, "--dedupe/--no-dedupe"),
    max_records: int = typer.Option(250_000, "--max-records", help="Max input JSONL records to scan"),
    max_chunks: int = typer.Option(1_000_000, "--max-chunks", help="Max chunks to emit"),
    max_chars_per_chunk: int = typer.Option(4000, "--max-chars-per-chunk"),
) -> None:
    """Chunk size-limited Gmail bodies JSONL for later embedding/extraction (deterministic, no network)."""
    c: GmailContext = ctx.obj
    out_path = out or _default_gmail_chunks_out_path(profile=c.profile)

    if not in_path.exists():
        raise typer.BadParameter(f"Input file not found: {in_path}")

    max_records = max(1, min(int(max_records), 10_000_000))
    max_chunks = max(1, min(int(max_chunks), 50_000_000))
    max_chars_per_chunk = max(1, min(int(max_chars_per_chunk), 200_000))

    existing_ids: set[str] = set()
    if dedupe:
        existing_ids = iter_existing_message_ids(out_path)

    scanned = 0
    emitted = 0
    skipped_existing = 0
    emitted_records: list[dict[str, Any]] = []

    for rec in iter_jsonl_dicts(in_path):
        if scanned >= max_records or emitted >= max_chunks:
            break
        scanned += 1

        chunks = build_chunks_from_gmail_body_record(rec, max_chars_per_chunk=max_chars_per_chunk)
        for chunk in chunks:
            if emitted >= max_chunks:
                break
            cid = chunk.get("id")
            if not isinstance(cid, str) or not cid:
                continue
            if dedupe and cid in existing_ids:
                skipped_existing += 1
                continue
            chunk["fetched_at_ms"] = now_epoch_ms()
            emitted_records.append(chunk)
            existing_ids.add(cid)
            emitted += 1

        if len(emitted_records) >= 2000:
            append_jsonl(out_path, emitted_records)
            emitted_records = []

    if emitted_records:
        append_jsonl(out_path, emitted_records)

    payload = {
        "ok": True,
        "intent": "unknown",
        "time_zone": c.time_zone,
        "data": {
            "input_path": str(in_path),
            "out_path": str(out_path),
            "dedupe": dedupe,
            "max_records": max_records,
            "max_chunks": max_chunks,
            "max_chars_per_chunk": max_chars_per_chunk,
            "records_scanned": scanned,
            "chunks_emitted": emitted,
            "chunks_skipped_existing": skipped_existing,
        },
        "errors": [],
    }
    _emit_gmail(c.format, payload, json_indent=c.json_indent)

@gmail_extract_app.command("facts")
def gmail_extract_facts(
    ctx: typer.Context,
    chunks_path: Path = typer.Argument(..., help="Input JSONL from `ceo gmail extract chunks` (typically chunks_v2.jsonl)"),
    out: Path | None = typer.Option(None, "--out", help="Output JSONL path for facts (defaults under .secrets/<profile>/warehouse/facts/...)"),
    dedupe: bool = typer.Option(True, "--dedupe/--no-dedupe"),
    max_records: int = typer.Option(250_000, "--max-records"),
    max_facts: int = typer.Option(1_000_000, "--max-facts"),
) -> None:
    """
    Extract basic mention facts (emails/urls/domains) from Gmail chunks (deterministic, no network).

    Example:
      - `ceo gmail extract facts .secrets/default/warehouse/gmail/chunks_v2.jsonl`
    """
    c: GmailContext = ctx.obj
    if not chunks_path.exists():
        raise typer.BadParameter(f"Input file not found: {chunks_path}")

    out_path = out or _default_gmail_facts_out_path(profile=c.profile)
    max_records = max(1, min(int(max_records), 50_000_000))
    max_facts = max(1, min(int(max_facts), 50_000_000))

    existing: set[str] = set()
    if dedupe:
        existing = facts_iter_existing_ids(out_path)

    emitted = 0
    scanned = 0
    buffered: list[dict[str, Any]] = []
    skipped_existing = 0

    for fact in extract_facts_from_gmail_chunks(chunks_path=chunks_path, max_records=max_records, max_facts=max_facts):
        scanned += 1
        if dedupe and fact.id in existing:
            skipped_existing += 1
            continue
        existing.add(fact.id)
        buffered.append(fact.to_dict())
        emitted += 1
        if len(buffered) >= 2000:
            facts_append_jsonl(out_path, buffered)
            buffered = []
        if emitted >= max_facts:
            break

    if buffered:
        facts_append_jsonl(out_path, buffered)

    payload = {
        "ok": True,
        "intent": "unknown",
        "time_zone": c.time_zone,
        "data": {
            "input_path": str(chunks_path),
            "out_path": str(out_path),
            "dedupe": dedupe,
            "max_records": max_records,
            "max_facts": max_facts,
            "facts_emitted": emitted,
            "facts_skipped_existing": skipped_existing,
        },
        "errors": [],
    }
    _emit_gmail(c.format, payload, json_indent=c.json_indent)


@gmail_warehouse_app.command("chunks-search")
def gmail_warehouse_chunks_search(
    ctx: typer.Context,
    query_text: str | None = typer.Argument(None, help="Substring search over chunk text/subject/from."),
    chunks_path: Path | None = typer.Option(None, "--chunks-path", help="Chunks JSONL (defaults under .secrets/<profile>/warehouse/...)"),
    limit: int = typer.Option(50, "--limit"),
    after: str | None = typer.Option(None, "--after", help="Filter: after this date/datetime (YYYY-MM-DD or RFC3339)"),
    before: str | None = typer.Option(None, "--before", help="Filter: before this date/datetime (YYYY-MM-DD or RFC3339)"),
    from_email: str | None = typer.Option(None, "--from-email"),
    from_domain: str | None = typer.Option(None, "--from-domain"),
    to_email: str | None = typer.Option(None, "--to-email"),
    to_domain: str | None = typer.Option(None, "--to-domain"),
    subject_contains: str | None = typer.Option(None, "--subject-contains"),
    has_attachments: bool | None = typer.Option(None, "--has-attachments/--no-has-attachments"),
) -> None:
    """Deterministically search local Gmail chunks (no network)."""
    c: GmailContext = ctx.obj
    chunks = chunks_path or _default_gmail_chunks_search_path(profile=c.profile)
    out = gmail_warehouse_search_chunks(
        chunks,
        query_text=query_text,
        from_email=from_email,
        from_domain=from_domain,
        to_email=to_email,
        to_domain=to_domain,
        subject_contains=subject_contains,
        has_attachments=has_attachments,
        after=after,
        before=before,
        time_zone=c.time_zone,
        limit=limit,
    )
    payload = {"ok": True, "intent": "search", "time_zone": c.time_zone, "data": out, "errors": []}
    _emit_gmail(c.format, payload, json_indent=c.json_indent)


@gmail_warehouse_app.command("threads-summary")
def gmail_warehouse_threads_summary_cmd(
    ctx: typer.Context,
    chunks_path: Path | None = typer.Option(None, "--chunks-path"),
    after: str | None = typer.Option(None, "--after"),
    before: str | None = typer.Option(None, "--before"),
    limit: int = typer.Option(50, "--limit"),
) -> None:
    """Summarize threads using local chunk warehouse (no network)."""
    c: GmailContext = ctx.obj
    chunks = chunks_path or _default_gmail_chunks_search_path(profile=c.profile)
    out = gmail_warehouse_threads_summary(chunks, after=after, before=before, time_zone=c.time_zone, limit=limit)
    payload = {"ok": True, "intent": "search", "time_zone": c.time_zone, "data": out, "errors": []}
    _emit_gmail(c.format, payload, json_indent=c.json_indent)


@gmail_warehouse_app.command("thread-brief")
def gmail_warehouse_thread_brief_cmd(
    ctx: typer.Context,
    thread_id: str = typer.Argument(...),
    messages_path: Path | None = typer.Option(None, "--messages-path", help="messages_metadata_v1.jsonl (defaults under warehouse)"),
) -> None:
    """Build a compact deterministic view of a thread (no network)."""
    c: GmailContext = ctx.obj
    mp = messages_path or _default_gmail_messages_out_path(profile=c.profile)
    out = gmail_warehouse_thread_brief(mp, thread_id=thread_id)
    payload = {"ok": True, "intent": "read_thread", "time_zone": c.time_zone, "data": out, "errors": []}
    _emit_gmail(c.format, payload, json_indent=c.json_indent)


@gmail_app.command("ask")
def gmail_ask(ctx: typer.Context, prompt: str = typer.Argument(...)) -> None:
    """One-shot LLM-assisted Gmail query (write actions require confirmation unless --yes)."""
    c: GmailContext = ctx.obj
    api_key = _env("ANTHROPIC_API_KEY")
    if not api_key:
        raise typer.BadParameter("ANTHROPIC_API_KEY is required for LLM commands")

    scopes = ["https://www.googleapis.com/auth/gmail.modify", "https://www.googleapis.com/auth/gmail.send"]
    if c.people_enabled:
        scopes.append("https://www.googleapis.com/auth/contacts.readonly")
        if c.people_include_other_contacts:
            scopes.append("https://www.googleapis.com/auth/contacts.other.readonly")
    creds = load_credentials(scopes=scopes, credentials_path=c.credentials_path, token_path=c.token_path)

    session_path_final, state = _load_or_init_gmail_session(c)
    conversation_id = state.conversation_id if state else str(uuid.uuid4())
    turn_id = (state.turn_id + 1) if state else 1

    sys_prompt = _gmail_system_prompt(time_zone=c.time_zone)
    append = "" if c.no_system_append else _load_gmail_system_append(c.system_append_path)
    sys_prompt = append_gmail_system_prompt(sys_prompt, append)
    model = _env("CLAUDE_MODEL") or "claude-3-5-haiku-20241022"

    trace_writer = JsonlTraceWriter(c.trace_path) if c.trace_path else None

    def confirm(name: str, payload: dict[str, Any]) -> bool:
        return _confirm_write(name, payload, yes=c.yes)

    def confirm_batch(tool_uses: list[dict[str, Any]]) -> bool:
        return _confirm_write_batch(tool_uses, yes=c.yes)

    messages = state.messages if state else None
    user_input = prompt

    runtime_cfg = GmailAgentRuntimeConfig(time_zone=c.time_zone, user_id=c.user_id, people_store_path=c.people_store_path, profile=c.profile)

    while True:
        result = run_gmail_agent_turn(
            api_key=api_key,
            credentials=creds,
            model=model,
            system_prompt=sys_prompt,
            user_input=user_input,
            messages=messages,
            auto_approve_writes=c.yes,
            confirm_write=confirm,
            confirm_write_batch=confirm_batch,
            runtime=runtime_cfg,
        )
        turn = result.turn
        messages = turn["messages"]
        google_api_calls = result.google_api_calls

        response_json = _build_gmail_chat_response(
            conversation_id=conversation_id,
            turn_id=turn_id,
            user_input=user_input,
            assistant_text=turn["assistant_text"],
            time_zone=c.time_zone,
            tool_calls=turn["tool_calls"],
            tool_results=turn["tool_results"],
        )
        if "turn_control" not in response_json.get("data", {}):
            response_json["data"]["turn_control"] = _infer_turn_control_from_text(turn["assistant_text"])
        if "turn_control" not in response_json.get("data", {}):
            response_json["data"]["turn_control"] = _infer_turn_control_from_text(turn["assistant_text"])

        if trace_writer:
            trace_writer.append(
                {
                    "conversation_id": conversation_id,
                    "turn_id": turn_id,
                    "timestamp_ms": now_epoch_ms(),
                    "user_input": user_input,
                    "claude_request": turn.get("claude_request"),
                    "claude_response_raw": turn.get("claude_responses_raw"),
                    "tool_calls": turn.get("tool_calls"),
                    "tool_results": turn.get("tool_results"),
                    "google_api_calls": google_api_calls,
                    "final_assistant_text": turn.get("assistant_text"),
                    "final_structured_summary": response_json,
                }
            )

        if session_path_final is not None:
            save_conversation_state(
                session_path_final,
                ConversationState(conversation_id=conversation_id, turn_id=turn_id, messages=messages),
            )

        _emit_gmail(c.format, response_json, json_indent=c.json_indent)

        turn_control = response_json.get("data", {}).get("turn_control")
        if isinstance(turn_control, dict) and (turn_control.get("end_session") is True or turn_control.get("state") == "done"):
            break

        is_interactive = sys.stdin.isatty() and c.format != "json"
        if not is_interactive:
            break

        turn_control = response_json.get("data", {}).get("turn_control")
        if not isinstance(turn_control, dict):
            break
        if turn_control.get("end_session") is True or turn_control.get("state") == "done":
            break

        follow_up = turn_control.get("follow_up_question")
        prompt_text = follow_up.strip() if isinstance(follow_up, str) and follow_up.strip() else ""
        try:
            if prompt_text:
                ConsoleErr.print(prompt_text)
            elif not _assistant_already_asked_anything_else(response_json.get("assistant_text", "") or ""):
                ConsoleErr.print("Anything else?")
            user_input = typer.prompt("you")
        except (EOFError, KeyboardInterrupt):
            break
        if not user_input.strip():
            continue
        if _user_means_done(user_input):
            break
        turn_id += 1


@gmail_app.command("chat")
def gmail_chat(ctx: typer.Context) -> None:
    """Interactive LLM-assisted Gmail chat."""
    c: GmailContext = ctx.obj
    api_key = _env("ANTHROPIC_API_KEY")
    if not api_key:
        raise typer.BadParameter("ANTHROPIC_API_KEY is required for LLM commands")

    scopes = ["https://www.googleapis.com/auth/gmail.modify", "https://www.googleapis.com/auth/gmail.send"]
    if c.people_enabled:
        scopes.append("https://www.googleapis.com/auth/contacts.readonly")
        if c.people_include_other_contacts:
            scopes.append("https://www.googleapis.com/auth/contacts.other.readonly")
    creds = load_credentials(scopes=scopes, credentials_path=c.credentials_path, token_path=c.token_path)

    session_path_final, state = _load_or_init_gmail_session(c)
    conversation_id = state.conversation_id if state else str(uuid.uuid4())
    sys_prompt = _gmail_system_prompt(time_zone=c.time_zone)
    append = "" if c.no_system_append else _load_gmail_system_append(c.system_append_path)
    sys_prompt = append_gmail_system_prompt(sys_prompt, append)
    model = _env("CLAUDE_MODEL") or "claude-3-5-haiku-20241022"
    trace_writer = JsonlTraceWriter(c.trace_path) if c.trace_path else None

    messages: list[dict[str, Any]] = list(state.messages) if state else []
    turn_id = state.turn_id if state else 0

    ConsoleErr.print(f"conversation_id={conversation_id}")
    ConsoleErr.print("Type 'exit' to quit.")

    runtime_cfg = GmailAgentRuntimeConfig(time_zone=c.time_zone, user_id=c.user_id, people_store_path=c.people_store_path)

    while True:
        try:
            user_input = typer.prompt("you")
        except (EOFError, KeyboardInterrupt):
            break
        if not user_input.strip():
            continue
        if user_input.strip().lower() in {"exit", "quit"}:
            break

        turn_id += 1

        def confirm(name: str, payload: dict[str, Any]) -> bool:
            return _confirm_write(name, payload, yes=c.yes)

        def confirm_batch(tool_uses: list[dict[str, Any]]) -> bool:
            return _confirm_write_batch(tool_uses, yes=c.yes)

        result = run_gmail_agent_turn(
            api_key=api_key,
            credentials=creds,
            model=model,
            system_prompt=sys_prompt,
            user_input=user_input,
            messages=messages,
            auto_approve_writes=c.yes,
            confirm_write=confirm,
            confirm_write_batch=confirm_batch,
            runtime=runtime_cfg,
        )
        turn = result.turn
        messages = turn["messages"]
        google_api_calls = result.google_api_calls

        response_json = _build_gmail_chat_response(
            conversation_id=conversation_id,
            turn_id=turn_id,
            user_input=user_input,
            assistant_text=turn["assistant_text"],
            time_zone=c.time_zone,
            tool_calls=turn["tool_calls"],
            tool_results=turn["tool_results"],
        )

        if trace_writer:
            trace_writer.append(
                {
                    "conversation_id": conversation_id,
                    "turn_id": turn_id,
                    "timestamp_ms": now_epoch_ms(),
                    "user_input": user_input,
                    "claude_request": turn.get("claude_request"),
                    "claude_response_raw": turn.get("claude_responses_raw"),
                    "tool_calls": turn.get("tool_calls"),
                    "tool_results": turn.get("tool_results"),
                    "google_api_calls": google_api_calls,
                    "final_assistant_text": turn.get("assistant_text"),
                    "final_structured_summary": response_json,
                }
            )

        if session_path_final is not None:
            save_conversation_state(
                session_path_final,
                ConversationState(conversation_id=conversation_id, turn_id=turn_id, messages=messages),
            )

        _emit_gmail(c.format, response_json, json_indent=c.json_indent)
