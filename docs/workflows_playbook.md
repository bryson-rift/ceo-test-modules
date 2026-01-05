# Workflows Playbook (CLI + Future CEO Assistant)

This repo is building standalone, **human-testable CLI modules** (`ceo gcal`, `ceo gmail`, `ceo people`) that later become **low-level MCP tools** for a higher-level CEO assistant agent.

Core principles:
- **Deterministic first** for retrieval, CRUD, ingest, and state transitions (labels/events).
- **LLM second** for intent parsing, summarization, drafting, and multi-step planning.
- **Evidence always**: every output references `thread_id`/`message_id`/`event_id` and (when applicable) warehouse record(s).
- **Write-gated**: “send/trash/delete/modify” actions require explicit confirmation (or `--yes` in controlled test automation).

## Daily “Executive Assistant” Workflows

### 1) Morning Briefing (Email + Calendar)
Goal: produce a concise briefing without mutating state.

1) Refresh local data (deterministic; safe to repeat):
- Gmail metadata: `uv run ceo gmail ingest messages "newer_than:7d" --max-messages 2000`
- Gmail bodies (size-limited): `uv run ceo gmail ingest bodies "newer_than:7d" --max-messages 500 --max-chars 50000`
- Gmail chunks: `uv run ceo gmail extract chunks .secrets/default/warehouse/gmail/message_bodies_v1.jsonl`
- Calendar events: `uv run ceo gcal ingest events --lookback-days 14 --max-events 5000`

2) Summarize and surface priorities:
- Unread email triage (LLM): `uv run ceo gmail --trace ./traces/gmail.jsonl ask "summarize unread email from the last 2 days and propose replies"`
- Calendar overview (LLM): `uv run ceo gcal --trace ./traces/gcal.jsonl ask "what does my calendar look like for tomorrow?"`
- Local “no-network” topic scan:
  - Gmail chunks: `uv run ceo gmail warehouse chunks-search "carbon" --after 2025-01-01 --limit 20`
  - Calendar events: `uv run ceo gcal warehouse events-search "Interview" --after 2025-01-01 --limit 20`

Outputs must include:
- “Top items” with `thread_id` or `event_id`
- A short action list (“reply”, “schedule”, “archive”, “follow-up”)

### 2) Triage → Draft → Send (Email)
Goal: generate a reply draft, then send with explicit confirmation.

Deterministic grounding:
- Find threads: `uv run ceo gmail threads search "newer_than:7d is:unread" --max-results 20`
- Inspect a thread: `uv run ceo gmail threads get <thread_id>`
- Optional local brief: `uv run ceo gmail warehouse thread-brief <thread_id>`

Drafting (LLM or deterministic):
- LLM asks for missing fields, produces a draft: `uv run ceo gmail ask "draft a reply to thread <thread_id> confirming we received the message and will respond tomorrow"`
- Deterministic reply-in-thread draft: `uv run ceo gmail drafts reply <thread_id> --body-text "Thanks — we’ll reply tomorrow."`

Send (write-gated):
- If the agent created a draft, it should propose a `gmail_send_draft` write action and require confirmation.

Post-send validation:
- Re-fetch thread: `uv run ceo gmail threads get <thread_id>`
- Mark read / archive (write-gated): `uv run ceo gmail threads labels <thread_id> --remove UNREAD --remove INBOX --yes`

### 3) Schedule a Meeting from Natural Language (Calendar)
Goal: create an event with an attendee, then confirm it exists and can be found locally.

Create (LLM):
- `uv run ceo gcal --trace ./traces/gcal.jsonl ask "create a 15 minute meeting in 30 minutes with Bryson Corey using his personal email; title: Test Meeting"`

Validate (deterministic):
- Search upcoming: `uv run ceo gcal events list --date 2026-01-03`
- Backfill and search locally:
  - `uv run ceo gcal ingest events --lookback-days 7 --max-events 5000`
  - `uv run ceo gcal warehouse events-search "Test Meeting" --after 2025-01-01 --limit 20`

Clean-up (write-gated; for tests):
- If created only for validation, delete via the agent (or add a deterministic delete command later).

### 4) Attendance & Nudges (Calendar → Email)
Goal: detect meetings where key attendees haven’t accepted and send a nudge email.

Foundational data requirement:
- Calendar events must include attendees + response status in `events_v1.jsonl`.

Implemented workflow (typed macro, idempotent):
- `uv run ceo workflow nudge-attendance --attendee bryson96790@gmail.com --lookahead-days 7 --only-needs-action --cooldown-hours 24`

### 5) Attachment Handling (Download → Extract → Summarize)
Goal: capture attachment bytes locally, then extract a text representation for later search.

Deterministic (implemented):
- List: `uv run ceo gmail attachments list <message_id>`
- Download: `uv run ceo gmail attachments download <message_id>`
  - Writes bytes under `.secrets/<profile>/warehouse/gmail/attachments/...`
  - Appends a record to `.secrets/<profile>/warehouse/gmail/attachments_manifest_v1.jsonl`

Implemented:
- Extract text + append searchable chunks: `uv run ceo gmail attachments extract-text <message_id>`

Follow-on:
- Extract basic mention facts (emails/urls/domains) from chunks: `uv run ceo gmail extract facts .secrets/default/warehouse/gmail/chunks_v2.jsonl`
- Extract meeting facts from calendar events: `uv run ceo gcal extract facts .secrets/default/warehouse/gcal/events_v1.jsonl`

### 6) Build a “Project Dossier” (Email + Calendar + People)
Goal: compile what matters about a project/vendor without reading raw inbox in the CEO assistant’s context.

Inputs:
- A query string (“Project Titan”, vendor domain, or person name)

Deterministic retrieval:
- Gmail chunks search: `uv run ceo gmail warehouse chunks-search "Project Titan" --after 2025-01-01 --limit 50`
- Thread briefs for top thread_ids (no network): `uv run ceo gmail warehouse thread-brief <thread_id>`
- Calendar events search: `uv run ceo gcal warehouse events-search "Project Titan" --after 2025-01-01 --limit 50`

LLM synthesis:
- Produce a summary with:
  - key stakeholders (emails)
  - open questions / decisions
  - dates and deadlines
  - referenced documents (attachment filenames + manifest refs)

## “Stability Checks” (Repeatable Test Suite)
Use these to confirm tool stability after changes.

- Gmail: draft → send → verify reply → mark read → archive.
- Calendar: create event → patch → verify via list → backfill → search → delete.
- Attachments: list → download → verify manifest entry exists.
- Attachment text: extract-text → `warehouse chunks-search` hits PDF text.
- Facts: extract facts → confirms append-only JSONL writes.
- Warehouse: ingest → extract chunks → `warehouse chunks-search` returns expected rows.
