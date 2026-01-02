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

from ceo_test_modules.claude.client import ClaudeMessagesClient, ClaudeSettings, run_turn
from ceo_test_modules.gcal.auth import load_credentials
from ceo_test_modules.gcal.api import GCalClient
from ceo_test_modules.gcal.tools import ToolRuntime
from ceo_test_modules.util.session import ConversationState, load_conversation_state, save_conversation_state
from ceo_test_modules.util.trace import JsonlTraceWriter, now_epoch_ms


app = typer.Typer(no_args_is_help=True)
gcal_app = typer.Typer(no_args_is_help=True)
app.add_typer(gcal_app, name="gcal")


ConsoleErr = Console(stderr=True)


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

    header = Table(show_header=False, box=None)
    header.add_row("ok", str(ok))
    header.add_row("intent", str(intent))
    header.add_row("time_zone", str(tz))
    console.print(header)

    if isinstance(assistant, str) and assistant.strip():
        console.print()
        console.print(assistant.strip())

    data = payload.get("data") or {}
    if not isinstance(data, dict):
        return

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

    turn_control = data.get("turn_control")
    if isinstance(turn_control, dict):
        if turn_control.get("state") == "needs_input" and isinstance(turn_control.get("follow_up_question"), str):
            console.print()
            console.print(f"Follow-up needed: {turn_control['follow_up_question']}")


def _intent_from_tools(tool_calls: list[dict[str, Any]]) -> str:
    names = [c.get("name") for c in tool_calls if isinstance(c.get("name"), str)]
    if any(n in ("gcal_delete_event", "gcal_batch_delete_events") for n in names):
        return "delete_event"
    if "gcal_patch_event" in names:
        return "update_event"
    if "gcal_create_event" in names:
        return "create_event"
    if "gcal_suggest_slots" in names:
        return "suggest_slots"
    if any(n in ("gcal_list_events", "gcal_get_event", "gcal_search_events") for n in names):
        return "list_schedule"
    return "unknown"


def _build_chat_response(
    *,
    conversation_id: str,
    turn_id: int,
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

    for call in tool_calls:
        tool_use_id = call.get("tool_use_id")
        actions.append(
            {
                "type": "tool_call",
                "tool": call.get("name"),
                "input": call.get("input"),
                "result_ref": result_ref_by_tool_use_id.get(tool_use_id, None),
            }
        )

    for tr in tool_results:
        out = tr.get("output")
        if tr.get("is_error") is True and isinstance(out, dict):
            errors.append(out.get("error") if isinstance(out.get("error"), dict) else {"message": "tool_error"})
            continue
        if not isinstance(out, dict):
            continue

        if isinstance(out.get("events"), list):
            data["events"] = out["events"]
        if isinstance(out.get("matches"), list):
            if not data["events"]:
                data["events"] = out["matches"]
            data["match_count"] = out.get("match_count")
        if isinstance(out.get("event"), dict):
            data["events"] = [out["event"]]
        if isinstance(out.get("suggested_slots"), list):
            data["suggested_slots"] = out["suggested_slots"]
        if isinstance(out.get("created_event"), dict):
            data["created_event"] = out["created_event"]
        if isinstance(out.get("before"), dict) and isinstance(out.get("after"), dict):
            data["updated_event_before"] = out["before"]
            data["updated_event_after"] = out["after"]
        if out.get("deleted") is True and isinstance(out.get("event_id"), str):
            data.setdefault("deleted", []).append({"id": out["event_id"]})
        if isinstance(out.get("results"), list) and isinstance(out.get("summary"), dict):
            data["batch_delete"] = {"results": out["results"], "summary": out["summary"]}
        if tr.get("name") == "gcal_turn_control":
            data["turn_control"] = out

    return {
        "ok": len(errors) == 0,
        "conversation_id": conversation_id,
        "turn_id": turn_id,
        "intent": _intent_from_tools(tool_calls),
        "assistant_text": assistant_text,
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

def _default_session_path(*, profile: str, session: str) -> Path:
    return Path(".secrets") / profile / "sessions" / f"{session}.json"


def _confirm_write(tool_name: str, tool_input: dict[str, Any], *, yes: bool) -> bool:
    if yes:
        return True
    if not sys.stdin.isatty():
        return False
    ConsoleErr.print(f"[yellow]Write action requested:[/yellow] {tool_name}")
    ConsoleErr.print(_safe_json(tool_input))
    return typer.confirm("Proceed?", default=False)


def _system_prompt(*, time_zone: str, workday: tuple[str, str], lunch: tuple[str, str], workweek_days: list[str]) -> str:
    wd_start, wd_end = workday
    l_start, l_end = lunch
    now_local = dt.datetime.now(tz=ZoneInfo(time_zone)).isoformat()
    today_local = now_local.split("T", 1)[0]
    return "\n".join(
        [
            "You are an expert executive assistant for Google Calendar operations.",
            "Never hallucinate events; always call tools to read real calendar data before summarizing.",
            f"All times must be interpreted and expressed in timezone: {time_zone}.",
            f"Current local date/time context: now={now_local} today={today_local}.",
            "Interpret relative dates (today/tomorrow/next week) using the provided current local date/time context; do not ask the user for today's date.",
            "Before any write action (create/update/delete), you must ask for explicit confirmation from the user.",
            f"Workweek days: {', '.join(workweek_days)}.",
            f"Workday: {wd_start}-{wd_end}.",
            f"Lunch break (avoid scheduling): {l_start}-{l_end}.",
            "When scheduling, propose 3-5 options that avoid conflicts within the workday window.",
            "Return plain text to the user (no markdown tables).",
            "At the end of EVERY turn, call the tool `gcal_turn_control` with structured turn state:",
            "- state=needs_input if you need the user to answer a question (include follow_up_question).",
            "- state=ready if you completed the user's request and ask 'Anything else I can help with?'.",
            "- state=done only if the user explicitly says they are done (e.g., 'no', 'all set').",
            "- end_session=true only when state=done.",
        ]
    )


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
    system_append_path: Path | None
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
    system_append: Path | None = typer.Option(
        None,
        "--system-append",
        help="Path to a text file appended to the built-in system prompt (CEO prefs, company context, style).",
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
    token_path_final = token_path or Path(_env("CEO_GCAL_TOKEN_PATH") or _default_token_path(profile=profile))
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
        system_append_path=system_append,
        session=session,
        session_path=session_path,
        session_reset=session_reset,
    )


def _load_system_append(path: Path | None) -> str:
    if path is None:
        env_path = _env("CEO_GCAL_SYSTEM_APPEND_PATH")
        if env_path:
            path = Path(env_path)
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


@gcal_app.command()
def ask(ctx: typer.Context, prompt: str = typer.Argument(...)) -> None:
    """One-shot LLM-assisted calendar query (read tools by default unless --yes for writes)."""
    c: GcalContext = ctx.obj
    api_key = _env("ANTHROPIC_API_KEY")
    if not api_key:
        raise typer.BadParameter("ANTHROPIC_API_KEY is required for LLM commands")

    creds = load_credentials(
        scopes=["https://www.googleapis.com/auth/calendar"],
        credentials_path=c.credentials_path,
        token_path=c.token_path,
    )

    session_path_final, state = _load_or_init_session(c)
    conversation_id = state.conversation_id if state else str(uuid.uuid4())
    turn_id = (state.turn_id + 1) if state else 1
    sys_prompt = _system_prompt(time_zone=c.time_zone, workday=c.workday, lunch=c.lunch, workweek_days=c.workweek_days)
    append = _load_system_append(c.system_append_path)
    if append:
        sys_prompt = sys_prompt + "\n\n" + "Additional context and preferences:\n" + append

    claude = ClaudeMessagesClient(api_key=api_key)
    settings = ClaudeSettings(model=_env("CLAUDE_MODEL") or "claude-3-5-haiku-20241022")

    trace_writer = JsonlTraceWriter(c.trace_path) if c.trace_path else None

    def confirm(name: str, payload: dict[str, Any]) -> bool:
        return _confirm_write(name, payload, yes=c.yes)

    messages = state.messages if state else None
    user_input = prompt

    while True:
        google_api_calls: list[dict[str, Any]] = []
        tool_rt = ToolRuntime(
            credentials=creds,
            google_api_calls=google_api_calls,
            default_calendar_id=c.calendar_id,
            default_time_zone=c.time_zone,
        )

        turn = run_turn(
            claude=claude,
            settings=settings,
            system_prompt=sys_prompt,
            user_input=user_input,
            messages=messages,
            tool_runtime=tool_rt,
            auto_approve_writes=c.yes,
            confirm_write=confirm,
        )
        messages = turn["messages"]

        response_json = _build_chat_response(
            conversation_id=conversation_id,
            turn_id=turn_id,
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
        prompt_text = follow_up if isinstance(follow_up, str) and follow_up.strip() else "Anything else?"
        try:
            ConsoleErr.print(prompt_text)
            user_input = typer.prompt("you")
        except (EOFError, KeyboardInterrupt):
            break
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

    creds = load_credentials(
        scopes=["https://www.googleapis.com/auth/calendar"],
        credentials_path=c.credentials_path,
        token_path=c.token_path,
    )

    session_path_final, state = _load_or_init_session(c)
    conversation_id = state.conversation_id if state else str(uuid.uuid4())
    sys_prompt = _system_prompt(time_zone=c.time_zone, workday=c.workday, lunch=c.lunch, workweek_days=c.workweek_days)
    append = _load_system_append(c.system_append_path)
    if append:
        sys_prompt = sys_prompt + "\n\n" + "Additional context and preferences:\n" + append
    claude = ClaudeMessagesClient(api_key=api_key)
    settings = ClaudeSettings(model=_env("CLAUDE_MODEL") or "claude-3-5-haiku-20241022")
    trace_writer = JsonlTraceWriter(c.trace_path) if c.trace_path else None

    messages: list[dict[str, Any]] = list(state.messages) if state else []
    turn_id = state.turn_id if state else 0

    ConsoleErr.print(f"conversation_id={conversation_id}")
    ConsoleErr.print("Type 'exit' to quit.")
    while True:
        try:
            user_input = typer.prompt("you")
        except (EOFError, KeyboardInterrupt):
            break
        if user_input.strip().lower() in {"exit", "quit"}:
            break

        turn_id += 1
        google_api_calls: list[dict[str, Any]] = []
        tool_rt = ToolRuntime(credentials=creds, google_api_calls=google_api_calls, default_calendar_id=c.calendar_id, default_time_zone=c.time_zone)

        def confirm(name: str, payload: dict[str, Any]) -> bool:
            return _confirm_write(name, payload, yes=c.yes)

        turn = run_turn(
            claude=claude,
            settings=settings,
            system_prompt=sys_prompt,
            user_input=user_input,
            messages=messages,
            tool_runtime=tool_rt,
            auto_approve_writes=c.yes,
            confirm_write=confirm,
        )
        messages = turn["messages"]

        response_json = _build_chat_response(
            conversation_id=conversation_id,
            turn_id=turn_id,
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
