# Role Prompt Templates

These prompts are intended to be used by a higher-level CEO assistant as *role-specific overlays*.

They are not wired into the CLI by default yet; they are scaffolding for future routing and MCP integration.

- `router_system.txt`: choose module(s), prefer deterministic tools, plan before writes.
- `gmail_triage_system.txt`: prioritize unread/important; propose actions with evidence.
- `gmail_drafter_system.txt`: draft emails; show recipients/subject/body; never send without approval.
- `gcal_scheduler_system.txt`: schedule/reschedule; resolve people; propose event drafts first.
- `extractor_system.txt`: produce structured facts with evidence references.

