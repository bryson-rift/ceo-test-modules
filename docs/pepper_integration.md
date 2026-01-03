# Pepper Integration Contract (Design Notes)

This repo (`ceo-test-modules`) is a proof harness for a specialized **Google Calendar Agent** that produces stable JSON outputs and uses deterministic, typed tools for Google Calendar (and optionally Google People Contacts).

The intended production pattern is:
- **Pepper (CEO assistant)** stays thin and keeps its own context small.
- Pepper delegates calendar work to this module **in-process** (Python import), not via subprocess, so we can keep deterministic outputs and consistent traces.

## The Integration Seam

Primary entrypoint:
- `src/ceo_test_modules/gcal_agent/runner.py:run_gcal_agent_turn`

Inputs Pepper supplies per turn:
- `user_input`: the CEO’s message for calendar operations
- `messages`: the calendar-agent’s own message history (separate from Pepper’s)
- `system_prompt`: calendar-agent base prompt + appendix preferences (Pepper decides which appendix)
- `credentials`: Google OAuth credentials (Desktop OAuth)
- `runtime`: defaults like `default_calendar_id`, `default_time_zone`, and `people_store_path`
- confirmation policy:
  - `auto_approve_writes=False` for normal interactive use (Pepper should gate)
  - `confirm_write` / `confirm_write_batch` to enforce explicit approval before write tools execute

Output:
- `turn` (dict) including:
  - `assistant_text` (human-facing)
  - `messages` (updated calendar-agent message history)
  - `tool_calls`, `tool_results`
  - `claude_request`, `claude_responses_raw` (trace)
- `google_api_calls` (sanitized metadata about Calendar/People API calls)

## Session / Multi-turn Model

Key rule: Pepper maintains **two parallel contexts**:
- Pepper conversation (CEO <-> Pepper)
- Calendar agent conversation (CEO-calendar intent <-> Calendar agent)

Pepper should:
- keep calendar-agent `messages` in a separate state object keyed by `conversation_id`
- pass only calendar-relevant turns to the calendar agent to avoid context bloat
- treat calendar agent output as structured data to log/store (e.g., Zep memory graph), not as Pepper’s own reasoning

This matches the CLI behavior:
- `ceo gcal ask` can do follow-ups within the same command (2–8 turns)
- `--session <name>` persists the calendar-agent message history across separate `ask` invocations

## Safety / Approval Gating

The calendar agent enforces:
- explicit confirmation before any write tool call, unless `auto_approve_writes=True`
- batch confirmation when multiple writes happen in one turn

Pepper should:
- ask the CEO for confirmation in Pepper’s UX
- only call the calendar agent with `auto_approve_writes=True` after the CEO approves the plan

## Stable Outputs

The calendar agent uses stable JSON tool outputs and the CLI wraps them into a stable response contract.

For production use, prefer treating the **tool results** as canonical truth:
- event objects are normalized (stable schema)
- success/failure lives in tool results (`is_error`) and CLI response `ok`

## People / Contacts

We support People API as **opt-in** and **non-admin**:
- only searches the authenticated user’s Contacts (“My Contacts”)
- plus a local cache that harvests emails observed on calendar events

Pepper can:
- call `people_sync_contacts` periodically to seed the store
- rely on `people_search` for name→email resolution in short interactions

## Why This Should Not Be a Subprocess

Using the module directly (import) gives:
- structured access to `turn.messages` (session continuity)
- easy sharing of Google credentials and config
- consistent JSON traces and error handling

## Dev-Time Workflow Helpers (Optional)

In the orchestrator repo, `.claude/commands` and `.claude/skills` are best used for developer automation (smoke checks, demos).
Runtime behavior should use the Python seam above.

