# CLI Guide (Human-Friendly)

This guide is for using `ceo-test-modules` without needing to remember long flags.

There are two ways to use the system:
- **Natural language (recommended for most humans):** `ceo gcal ask ...`, `ceo gmail ask ...`
- **Deterministic commands (recommended for testing + reliability):** `ceo gcal events ...`, `ceo gmail threads/drafts/attachments ...`

## 1) One-Time Setup (Make Commands Short)

### Use `uv run` (recommended)
Run everything like:
- `uv run ceo ...`

If you hate typing `uv run`, add a shell alias:
- `alias ceo="uv run ceo"`

### Put defaults in `.env`
Copy `.env.sample` → `.env` and set:
- `CEO_GCAL_TOKEN_PATH=.secrets/default/gcal_token.json`
- `CEO_GMAIL_TOKEN_PATH=.secrets/default/gmail_token.json`
- `CEO_SELF_EMAIL=bryson@carbonrobotics.com`

This removes the need to remember token flags and reduces scope-collision issues.

## 2) Safety Model (How Writes Work)

- Reads/search/summaries run immediately.
- Writes (send email, create/update/delete event, label changes) require confirmation unless you pass `--yes`.
- Prefer **two-phase usage** for new workflows:
  1) Plan/dry-run (no writes)
  2) Re-run with `--yes` once the plan looks right

## 3) Key CLI Pattern (Most Common Mistake)

**Module flags come before subcommands.**

- Good: `uv run ceo gmail --format json threads search "newer_than:7d is:unread"`
- Bad: `uv run ceo gmail threads search "..." --format json`

Same for `--trace`, `--tz`, `--profile`, `--yes`, `--token-path`, etc.

## 4) Google Calendar (GCal) — Common Human Tasks

### A) “What’s my schedule … ?” (Natural language)
Use this when you want “this afternoon / tomorrow / next Friday” style queries:
- `uv run ceo gcal ask "what does my calendar look like this afternoon?"`
- `uv run ceo gcal ask "what do I have tomorrow?"`
- `uv run ceo gcal ask "what does next week look like?"`
- `uv run ceo gcal ask "do i have anything friday afternoon?"`

Tip: add tracing for debugging:
- `uv run ceo gcal --trace ./traces/gcal.jsonl ask "what does my calendar look like tomorrow?"`

### B) List events for an exact window (Deterministic)
Use this when you want repeatable, exact output:
- Today (by date): `uv run ceo gcal events list --date 2026-01-05`
- Exact window: `uv run ceo gcal events list --time-min 2026-01-05T13:00:00-08:00 --time-max 2026-01-05T18:00:00-08:00`

### C) Create an event (Deterministic)
- `uv run ceo gcal events create --summary "Test Meeting" --start 2026-01-05T11:00:00-08:00 --end 2026-01-05T11:15:00-08:00 --attendee bryson96790@gmail.com --add-google-meet`

### D) Update an event (Deterministic)
- Get: `uv run ceo gcal events get --id <event_id>`
- Patch common fields:
  - Change title: `uv run ceo gcal events patch --id <event_id> --set summary="New title"`
  - Change description: `uv run ceo gcal events patch --id <event_id> --set description="Notes..."`
  - Change times: `uv run ceo gcal events patch --id <event_id> --set start.dateTime=2026-01-05T12:00:00-08:00 --set end.dateTime=2026-01-05T12:15:00-08:00`

### E) Delete an event (Deterministic)
- `uv run ceo gcal events delete --id <event_id> --notify all`

### F) Add attendees from contacts (Recommended flow)
If you don’t want to type emails:
1) Sync local People cache:
   - `uv run ceo people sync --trace ./traces/people_sync.jsonl`
2) Search by name:
   - `uv run ceo people search "Bryson Corey"`
3) Use the resolved email:
   - Deterministic: pass `--attendee <email>`
   - Natural language: `uv run ceo gcal ask "schedule a meeting with Bryson Corey using his personal email"`

Note: for “Other contacts” resolution (auto-saved recipients), keep the default enabled or set:
- `CEO_PEOPLE_INCLUDE_OTHER_CONTACTS=1`

## 5) Gmail — Common Human Tasks

### A) Summarize unread email (Natural language)
- `uv run ceo gmail ask "summarize unread email from the last 2 days and propose replies"`

### B) Search + inspect (Deterministic)
- Search threads: `uv run ceo gmail threads search "newer_than:7d is:unread" --max-results 20`
- Get a thread: `uv run ceo gmail threads get <thread_id>`

### C) Draft + send a new email (Deterministic)
- Create draft: `uv run ceo gmail --yes drafts create --to bryson96790@gmail.com --subject "Test" --body-text "Hello..."`
- Send draft: `uv run ceo gmail --yes drafts send <draft_id>`

### D) Draft a reply *in-thread* (Deterministic)
This preserves `thread_id` + threading headers (`In-Reply-To` / `References`):
- `uv run ceo gmail --yes drafts reply <thread_id> --body-text "Thanks — received."`

Safety: by default, this blocks recipients other than:
- `bryson@carbonrobotics.com`
- `bryson96790@gmail.com`

To override (not recommended during early testing):
- `--allow-non-test-recipients`

### E) Mark read / archive (Deterministic)
- Mark read + archive: `uv run ceo gmail --yes threads labels <thread_id> --remove UNREAD --remove INBOX`

### F) Attachments (Deterministic)
- List attachments on a message: `uv run ceo gmail attachments list <message_id>`
- Download attachments: `uv run ceo gmail attachments download <message_id>`
- Extract attachment text into warehouse + append searchable chunks:
  - `uv run ceo gmail attachments extract-text <message_id>`
- Search extracted attachment text via local chunk search:
  - `uv run ceo gmail warehouse chunks-search "Invoice" --has-attachments --limit 20`

## 6) Workflows (Cross-Module Macros)

These are CLI-first “CEO assistant” behaviors composed from typed Gmail + GCal calls.

### A) Schedule-from-email (plan first, then execute)
Plan only (no writes):
- `uv run ceo workflow schedule-from-email <thread_id> --attendee bryson96790@gmail.com --plan-only`

Execute (creates event + sends confirmation email; write-gated):
- `uv run ceo workflow --yes schedule-from-email <thread_id> --attendee bryson96790@gmail.com --send-email`

Optional: draft confirmation *as a reply* in the source thread:
- `uv run ceo workflow --yes schedule-from-email <thread_id> --confirm-in-thread --send-email`

Optional: use Claude to extract meeting preferences from the email body (best-effort):
- `uv run ceo workflow schedule-from-email <thread_id> --use-llm --plan-only`

### B) Nudge attendance (idempotent via cooldown log)
- `uv run ceo workflow nudge-attendance --attendee bryson96790@gmail.com --only-needs-action --cooldown-hours 24 --send-email --yes`

## 7) Offline “Facts” (Foundational Memory Feed)

Facts are append-only, deterministic JSONL records intended as a stable substrate for later Zep/graph ingestion.

- Gmail facts (emails/urls/domains mentioned):
  - `uv run ceo gmail extract facts .secrets/default/warehouse/gmail/chunks_v2.jsonl`
- Calendar facts (meetings + attendees):
  - `uv run ceo gcal extract facts .secrets/default/warehouse/gcal/events_v1.jsonl`

Outputs default to:
- `./.secrets/<profile>/warehouse/facts/gmail_facts_v1.jsonl`
- `./.secrets/<profile>/warehouse/facts/gcal_facts_v1.jsonl`

