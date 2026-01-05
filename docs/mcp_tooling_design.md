# MCP Tooling Design (for CEO Assistant Integration)

The CEO assistant should *not* ingest raw email/calendar data directly into its context window. Instead it should call **typed tools** (via MCP) that:
- retrieve the minimum necessary evidence
- perform deterministic actions safely (CRUD + label changes)
- return stable, machine-readable outputs with evidence pointers

## Recommended MCP Server Layout

Keep modules mostly standalone, but expose a consistent “shape”:

- `ceo_gmail` MCP server
  - Gmail read/search tools
  - Gmail write tools (draft/send/labels/trash) with write gating
  - Attachment tools (list/download/extract text)
  - Warehouse search tools (chunks/thread briefs)

- `ceo_gcal` MCP server
  - Calendar read/search tools
  - Calendar write tools (create/update/delete events) with write gating
  - Warehouse search tools (events)

- `ceo_people` MCP server
  - Google People sync tools (contacts + other contacts)
  - Local PeopleStore query tools (resolve name → email; segments)

This repo already has the internal primitives; MCP is a packaging layer around the same typed functions.

## Tool Contract (Inputs/Outputs)

All tools should return:
- `ok: bool`
- `data: object` (typed; includes IDs and structured fields)
- `evidence: object[]` (pointers used to justify results)
- `warnings: string[]` (optional)
- `error: {code, message, details}?` (optional)

### Evidence Pointers
Use a consistent evidence structure:
```json
{
  "kind": "gmail_thread|gmail_message|gcal_event|warehouse_record|attachment_manifest",
  "id": "…",
  "uri": ".secrets/default/warehouse/…",
  "note": "human-readable justification"
}
```

The CEO assistant can store only `evidence[]` + summarized conclusions into memory (Zep later), instead of raw bodies.

## Write Gating Pattern (Safety)

Write tools must support:
- `dry_run: bool` (default `true` when invoked from an LLM planner)
- returning proposed `write_actions[]` (what would be mutated)
- requiring explicit approval before execution

Suggested approval flow:
1) Planner calls write tool with `dry_run=true` → returns `write_actions[]`.
2) CEO assistant presents a concise confirmation UI (“send draft?”, “create event?”).
3) On approval, re-call with `dry_run=false` (and optionally an `approval_token`).

This is compatible with the current CLI write confirmation behavior.

## Prompting & Agent Selection (Role-Based)

Use small, purpose-built prompts rather than one giant prompt:

- **Router (Haiku)**: classify intent; pick module(s); decide if a write is needed.
- **Retriever (Haiku)**: run searches; pull minimal evidence; stop early.
- **Scheduler (Sonnet/Opus)**: handle meeting creation/rescheduling; resolve people; choose times; propose write actions.
- **Drafter (Sonnet/Opus)**: compose emails; follow tone/style constraints; avoid hallucinating facts; cite evidence.
- **Extractor (Sonnet/Opus)**: convert threads/attachments into structured facts (entities, tasks, deadlines).

Routing rule of thumb:
- If the task is “find / list / summarize” → Haiku + deterministic tools + short synthesis.
- If the task is “decide / negotiate / draft / infer intent across many threads” → Sonnet/Opus.

## Typed Workflows (Composed Capabilities)

The CEO assistant should treat these as “macros” composed of MCP tools:

1) **Schedule-from-email**
   - `gmail_threads_search` → `gmail_threads_get` → extract constraints
   - `people_resolve` for participants
   - `gcal_find_time` (future) → `gcal_create_event(dry_run)` → approve → execute
   - `gmail_create_draft(dry_run)` for confirmation email → approve → send

2) **Nudge unaccepted attendees**
   - `gcal_events_needing_response` (future) → for each event:
   - `gmail_create_draft(dry_run)` with meeting details → approve → send

3) **Attachment intake**
   - `gmail_attachments_list` → `gmail_attachments_download`
   - `gmail_attachments_extract_text` (future)
   - `gmail_extract_chunks` to add to chunk warehouse

4) **Project dossier**
   - `gmail_warehouse_chunks_search` + `gmail_warehouse_thread_brief`
   - `gcal_warehouse_events_search`
   - Synthesis → structured “dossier” object (facts + evidence)

5) **Facts extraction (foundational)**
   - `gmail_extract_facts` from local `chunks_v2.jsonl`
   - `gcal_extract_facts` from local `events_v1.jsonl`
   - Emits append-only `fact_v1` records with evidence pointers (later ingested into memory/graph)

## Operational Concerns

### Token & Scope Isolation
Avoid OAuth scope collisions across modules by using per-module token paths:
- Calendar token: `.secrets/<profile>/gcal_token.json`
- Gmail token: `.secrets/<profile>/gmail_token.json`

### Tracing
Every tool call should emit trace events suitable for:
- debugging (inputs, outputs, latency)
- audit (write actions, approvals)
- evaluation (what evidence was used)

### Data Minimization
Default retrieval returns:
- headers/snippets
- message IDs / thread IDs
- selective body extracts only when needed
so higher-level agents don’t balloon context windows.
