ceo-test-modules

Deterministic Google Calendar + Gmail CLI agents (typed tools + Claude tool-use) with traceable API calls.

## Docs

- CLI guide (human-friendly): `docs/cli_guide.md`
- Workflows playbook (how to operate + test): `docs/workflows_playbook.md`
- Workflow build scope (what to build next): `docs/workflow_scope.md`
- MCP/tooling design (how the CEO assistant should call modules): `docs/mcp_tooling_design.md`
- Pepper integration seam (design notes): `docs/pepper_integration.md`
- Calendar capabilities roadmap: `docs/gcal_capabilities.md`
- Role prompt templates (future routing): `prompts/roles/README.md`

## Roadmap (Next Features)

### Shared Agent Core
Goal: support multiple standalone “modules” (Calendar, Gmail, etc.) that share the same deterministic execution + tracing + approval patterns.

- Implemented: generic tool-use runner that accepts a tool registry (schemas + dispatch + write gating), used by both Calendar + Gmail.
- Standardize the response contract across modules (stable JSON + human `assistant_text`) and enforce “output integrity” so tool results can’t be dropped in user-facing output.
- Keep the existing “Pepper integration seam” pattern: `run_<module>_agent_turn(...)` returns `turn` + sanitized `google_api_calls` (or equivalent).

### Gmail Agent (v0)
Goal: a human-testable CLI module (`ceo gmail ...`) that is also usable as a low-level tool provider for the CEO assistant.

**Implemented (v0)**
- Read/query: list labels, search threads, fetch a thread, fetch a message (via tools).
- Compose/send: create draft, send draft, send message (all write-gated).
- Mailbox actions: modify thread labels (e.g., mark read/unread, archive), trash thread (write-gated).
- Triage grounding: deterministic `gmail_search_thread_summaries` tool to summarize using real From/Subject/Snippet metadata.
- Attachments (v0): list attachments for a message; download attachments to the local warehouse with a JSONL manifest.
- Warehouse querying (v0): search local chunks, summarize threads, and build deterministic thread briefs (no network).

**Next**
- Attachment text extraction (deterministic) for common types.
- More mailbox actions exposed as deterministic CLI commands (archive/unarchive, mark read/unread, star/unstar).
- Entity/fact extraction JSONL suitable for Zep graph ingestion.

**LLM workflows (prompt templates)**
- Triage mode: classify + summarize new/important threads, propose actions.
- Compose/reply mode: generate drafts with configurable tone and constraints; always show recipients + subject + body before sending.
- Executive “briefing” mode: daily/weekly summaries of email themes, pending replies, and follow-ups.

**Safety + approvals**
- Require explicit confirmation before sending emails or performing bulk mailbox actions (batch approval supported).
- Recipient safety: when a name is ambiguous, resolve via People/local cache and ask the user to choose before drafting/sending.
- Allow “dry-run” outputs that generate drafts but do not send.

**Memory integration hooks (for orchestrator)**
- Emit structured extraction payloads (entities, companies, commitments, dates, tasks) suitable for ingestion into a memory graph (e.g., Zep), without bloating the CEO assistant’s context window.

**OAuth scopes**
- Define separate scope profiles (read-only, compose-only, full) similar to Calendar.

**Setup**
- Put your Google OAuth desktop app credentials at `credentials.json` (repo-local).
- Install deps: `uv sync --all-extras`
- Export Claude key (for LLM commands): `export ANTHROPIC_API_KEY=...`
- Optionally pin model: `export CLAUDE_MODEL=...`

**Token storage**
- Default:
  - Calendar: `./.secrets/default/gcal_token.json` (gitignored; falls back to legacy `token.json` if present)
  - Gmail: `./.secrets/default/gmail_token.json` (gitignored; falls back to legacy `token.json` if present)
- Override:
  - Calendar: `--token-path ...` or `CEO_GCAL_TOKEN_PATH=...`
  - Gmail: `--token-path ...` or `CEO_GMAIL_TOKEN_PATH=...` (falls back to `CEO_GCAL_TOKEN_PATH`)

**Examples**
- Run the CLI (recommended with uv): `uv run ceo --help`
- List events: `uv run ceo gcal --format json events list --date 2026-01-03`
- Backfill calendar events to local JSONL (deterministic): `uv run ceo gcal ingest events --lookback-days 730 --max-events 5000`
- Search local calendar warehouse (no network): `uv run ceo gcal warehouse events-search "Project" --after 2025-01-01 --limit 20`
- Optional: ingest attendees from calendar warehouse into People store (no network): `uv run ceo gcal ingest people .secrets/default/warehouse/gcal/events_v1.jsonl`
- Chat (LLM): `uv run ceo gcal --trace ./traces/gcal.jsonl chat`
- Ask (LLM): `uv run ceo gcal --trace ./traces/gcal.jsonl ask "what does my calendar look like for tomorrow?"`
- Pretty output for humans (default in TTY): `uv run ceo gcal ask "what does my calendar look like for tomorrow?"`
- Indented JSON: `uv run ceo gcal --format json --json-indent 2 ask "do i have any meetings tomorrow?"`
- If you want the agent to resolve people from "Other contacts" too (auto-saved recipients), keep the default `--people-other-contacts` enabled; to disable: `uv run ceo gcal --no-people-other-contacts ask "..."` (may require deleting `token.json` when changing scopes).
- Default CEO/company preferences: `prompts/gcal_system_append.txt` is appended automatically (if present).
- Override preferences: `uv run ceo gcal --system-append prompts/gcal_system_append.sample.txt ask "schedule a 30 minute meeting next week"`
- Baseline testing (no appendix): `uv run ceo gcal --no-system-append ask "do i have any meetings tomorrow?"`
- Persist follow-ups (same session across multiple `ask` runs):
  - `uv run ceo gcal --session default ask "create a meeting after test meeting 1 tomorrow called test meeting 2"`
  - `uv run ceo gcal --session default ask "30 minutes"`
- Reset: `uv run ceo gcal --session default --session-reset ask "hi"`

**Gmail (v0)**
- First run will prompt OAuth consent for Gmail scopes (`gmail.modify` + `gmail.send`) if your token was previously Calendar-only.
- List labels (deterministic): `uv run ceo gmail labels list`
- Search threads (deterministic): `uv run ceo gmail threads search "newer_than:7d is:unread" --max-results 20`
- Get a thread (deterministic): `uv run ceo gmail threads get <thread_id>`
- Trash a thread (deterministic, write-gated): `uv run ceo gmail threads trash <thread_id>`
- Backfill message metadata to local JSONL (deterministic): `uv run ceo gmail ingest messages "newer_than:730d" --max-messages 5000`
- Backfill message bodies to local JSONL (deterministic, size-limited): `uv run ceo gmail ingest bodies "newer_than:30d" --max-messages 500 --max-chars 50000`
- Chunk ingested bodies for later embedding/extraction (deterministic, no network):
  - Default profile: `uv run ceo gmail extract chunks .secrets/default/warehouse/gmail/message_bodies_v1.jsonl`
  - Other profiles:
    - `PROFILE=your_profile_name`
    - `uv run ceo gmail --profile "$PROFILE" extract chunks ".secrets/$PROFILE/warehouse/gmail/message_bodies_v1.jsonl"`
- Search local Gmail chunks (no network): `uv run ceo gmail warehouse chunks-search "vendor" --after 2025-01-01 --limit 20`
- Summarize top threads from chunks (no network): `uv run ceo gmail warehouse threads-summary --after 2025-01-01 --limit 50`
- Thread brief from metadata warehouse (no network): `uv run ceo gmail warehouse thread-brief <thread_id>`
- List attachments for a message (deterministic): `uv run ceo gmail attachments list <message_id>`
- Download attachments for a message (deterministic): `uv run ceo gmail attachments download <message_id> --dry-run`
- Extract attachment text to local JSONL + append searchable chunks (deterministic, no network; requires downloaded attachments): `uv run ceo gmail attachments extract-text <message_id>`
- Reply draft in-thread (deterministic, write-gated): `uv run ceo gmail drafts reply <thread_id> --body-text "..."` (defaults block non-test recipients)
- Ask (LLM): `uv run ceo gmail --trace ./traces/gmail.jsonl ask "summarize unread email from the last 2 days and propose replies"`
- Chat (LLM): `uv run ceo gmail --trace ./traces/gmail.jsonl chat`
- Default CEO/company preferences: `prompts/gmail_system_append.txt` is appended automatically (if present).
- Override preferences: `uv run ceo gmail --system-append prompts/gmail_system_append.txt ask "draft a reply to the latest thread about <topic>"`

**Workflows (CLI-first macros)**
- Schedule-from-email (plans conflict-free slots; typed, write-gated): `uv run ceo workflow schedule-from-email <thread_id> --attendee bryson96790@gmail.com --plan-only`
- Schedule-from-email (execute): `uv run ceo workflow schedule-from-email <thread_id> --attendee bryson96790@gmail.com --in-minutes 30 --duration-minutes 15 --send-email --yes`
- Nudge attendance (typed, write-gated + idempotent cooldown): `uv run ceo workflow nudge-attendance --attendee bryson96790@gmail.com --lookahead-days 7 --only-needs-action --cooldown-hours 24`

**Facts (foundational, deterministic)**
- Gmail facts from chunks: `uv run ceo gmail extract facts .secrets/default/warehouse/gmail/chunks_v2.jsonl`
- Calendar facts from events: `uv run ceo gcal extract facts .secrets/default/warehouse/gcal/events_v1.jsonl`

### Warehouse (Foundational)
Goal: ingest historical Gmail/Calendar data deterministically into a local “warehouse” so we can later run extraction + search without bloating the CEO assistant’s context.

- Storage: `./.secrets/PROFILE_NAME/warehouse/MODULE_NAME/...` (gitignored; defaults to `default`)
- Format: append-only JSONL with a `schema_version` per line (versioned, easy to migrate)
- Reliability: checkpointing + optional dedupe so long backfills can resume safely
- Derived artifacts: keep raw-ish data (message metadata/bodies) separate from derived data (entity/fact extractions, vectors, graphs)

**People / Contacts (deterministic)**
These commands let you validate the Google People API and local cache without involving the LLM.
- Status (no network): `uv run ceo people status`
- Optional: ingest Gmail correspondents into the local People store (no network): `uv run ceo gmail ingest people .secrets/default/warehouse/gmail/messages_metadata_v1.jsonl`
- Sync Google "Contacts" (a.k.a. "My Contacts") into local cache: `uv run ceo people sync --trace ./traces/people_sync.jsonl`
- Sync Google "Other contacts" too (often the large list you see in the UI; requires extra scope + re-consent): `uv run ceo people sync --reset --include-other-contacts --max-pages 20 --page-size 200 --trace ./traces/people_sync.jsonl`
- Search contacts: `uv run ceo people search "Don Mennie" --format pretty`
- Ingest recent calendar attendees into signals (last seen): `uv run ceo people ingest-calendar --lookback-days 90 --calendar-id primary`
- Segment summary (virtual groups): `uv run ceo people segments summary --domain carbonrobotics.com`
- Segment summary as JSON: `uv run ceo people segments summary --domain carbonrobotics.com --format json --json-indent 2`
- Segment members: `uv run ceo people segments members carbon_employees --domain carbonrobotics.com --limit 50`
- Segment members as JSON: `uv run ceo people segments members recency_0_30d --limit 5 --format json`

Notes:
- The People cache is stored at `./.secrets/default/people.json` by default.
- If you previously consented without `contacts.other.readonly`, add that scope by deleting your token and re-running sync:
  - `rm .secrets/default/token.json` then re-run `uv run ceo people sync --include-other-contacts ...`
- `ceo people ...` defaults to including Calendar scope too so the same `token.json` works for both Calendar + People.
  - If you want People-only consent, use `--no-include-calendar-scope` (you may need to re-consent later for Calendar).

If you prefer activating the venv:
- `source .venv/bin/activate` then run `ceo ...`
