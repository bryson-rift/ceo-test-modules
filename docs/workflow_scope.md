# Workflow Build Scope (Foundational, Low Tech Debt)

This scope focuses on proving complex workflows via CLI and later exposing them as MCP tools, without prematurely committing to a vector DB or Zep schema.

## Phase 0 (Now): Prove “Tool Reliability”

**Already implemented**
- Gmail: deterministic read/search, drafts + send, label modifications, trash, attachments download, warehouse chunk search.
- Calendar: deterministic read/list/search, event create/update/delete (via agent tool-use), warehouse events search + backfill.
- Warehouse: JSONL ingest + chunk extraction with dedupe/checkpointing.
- Guardrails: test-mode recipients constrained to `bryson@carbonrobotics.com` and `bryson96790@gmail.com` in default prompts.

**Hardening goals**
- Ensure every write tool:
  - supports dry-run planning
  - returns stable IDs (`thread_id`, `message_id`, `event_id`)
  - is easy to validate deterministically after execution

## Phase 1: “Executive Assistant” Composed Workflows (CLI-first)

### A) Schedule-from-email (typed macro)
Deliver:
- Deterministic helper: parse a thread into meeting constraints (participants, time window, duration, title candidates).
- Deterministic helper: create an event draft payload (`gcal_create_event_draft`) without writing.
- Agent workflow: propose draft → user approves → create event → send confirmation email.

CLI target:
- `ceo workflow schedule-from-email <thread_id> --duration 30m --title "..."`

### B) Reply-in-thread (deterministic draft builder)
Deliver:
- Create a reply draft in an existing thread (preserve `References` / `In-Reply-To`).
- Optional quote trimming rules.

CLI target:
- `ceo gmail drafts reply <thread_id> --body-file reply.md`

### C) Attendance nudges (calendar → gmail)
Deliver:
- Deterministically list events where attendee status is `needsAction` (using calendar event data).
- Draft + send nudges with write gating.

CLI target:
- `ceo workflow nudge-attendance --lookahead-days 7 --attendee bryson96790@gmail.com`

### D) Attachment text extraction (deterministic)
Deliver:
- Local extraction for a small set of types (start with `text/plain`, `text/csv`, maybe PDF if dependency is acceptable).
- Store extracted text to JSONL and chunk it like email bodies.

CLI target:
- `ceo gmail attachments extract-text <message_id>`

## Phase 2: “Structured Extraction” for Memory (JSONL, schema-first)

Deliver:
- A versioned `facts_v1.jsonl` format for:
  - people/org entities (email → person; domain → org)
  - commitments (who owes what by when)
  - meetings (subject/time/attendees) extracted from email threads
  - documents/attachments (what, who sent, related thread/event)
- Extraction should be **idempotent** and reference source evidence (`thread_id`, `message_id`, manifest ids).

CLI target:
- `ceo gmail extract facts .secrets/default/warehouse/gmail/chunks_v2.jsonl --out facts_v1.jsonl`

## Prompt Pack (Role Templates)

Add a small set of prompts that can be swapped by the orchestrator:
- Router prompt (select module/tools)
- Gmail triage prompt
- Gmail drafting prompt (tone/constraints)
- Scheduler prompt (meeting negotiation and conflict handling)
- Extractor prompt (structured facts with evidence)

Model guidance:
- Haiku: routing, short tool loops, summaries.
- Sonnet/Opus: drafting, multi-thread reasoning, structured extraction proposals.

