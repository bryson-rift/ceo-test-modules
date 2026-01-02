ceo-test-modules

Google Calendar (v0) CLI + Claude tool-use template for deterministic, traceable Calendar API usage.

**Setup**
- Put your Google OAuth desktop app credentials at `credentials.json` (repo-local).
- Install deps: `uv sync --all-extras`
- Export Claude key (for LLM commands): `export ANTHROPIC_API_KEY=...`
- Optionally pin model: `export CLAUDE_MODEL=...`

**Token storage**
- Default: `./.secrets/<profile>/token.json` (gitignored)
- Override: `--token-path ...` or `CEO_GCAL_TOKEN_PATH=...`

**Examples**
- Run the CLI (recommended with uv): `uv run ceo --help`
- List events: `uv run ceo gcal --format json events list --date 2026-01-03`
- Chat (LLM): `uv run ceo gcal --trace ./traces/gcal.jsonl chat`
- Ask (LLM): `uv run ceo gcal --trace ./traces/gcal.jsonl ask "what does my calendar look like for tomorrow?"`
- Pretty output for humans (default in TTY): `uv run ceo gcal ask "what does my calendar look like for tomorrow?"`
- Indented JSON: `uv run ceo gcal --format json --json-indent 2 ask "do i have any meetings tomorrow?"`
- Append CEO/company preferences: `uv run ceo gcal --system-append prompts/gcal_system_append.txt ask "schedule a 30 minute meeting next week"`
- Persist follow-ups (same session across multiple `ask` runs):
  - `uv run ceo gcal --session default ask "create a meeting after test meeting 1 tomorrow called test meeting 2"`
  - `uv run ceo gcal --session default ask "30 minutes"`
  - Reset: `uv run ceo gcal --session default --session-reset ask "hi"`

If you prefer activating the venv:
- `source .venv/bin/activate` then run `ceo ...`
