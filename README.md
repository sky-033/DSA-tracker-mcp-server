# DSA Practice Tracker (MCP Server)

An async MCP server built with Python, **FastMCP**, `aiosqlite`, and `httpx.AsyncClient` to help CSE students track DSA problem solving, spaced-repetition revisions (1, 7, and 21 days), weak topics, and timed mock interview sets.

## Architecture

```
MCP Client (Claude, Cursor, MCP Inspector, etc.)
   │
   ▼  MCP (stdio)
server.py      # Tools, Resources, Prompts
   │
   ▼
services.py    # Spaced-repetition rules, weak-topic ranking, mock set builder
   │
   ├── db.py         # Async SQLite queries (problems, attempts, reviews)
   └── leetcode.py   # Optional LeetCode GraphQL importer
```

## Database Schema

- `problems (id, title, url UNIQUE, topic, difficulty)`
- `attempts (id, problem_id, solved_on, needed_help, minutes, notes)`
- `reviews  (problem_id, next_due, stage)`

### Spaced Repetition Rule
- First attempt: `stage = 0`, `next_due = solved_on + 1 day`.
- Repeat attempt **without help**: advances stage `0 -> 1` (+7 days), `1 -> 2` (+21 days), `2 -> 3` (mastered, `next_due = NULL`).
- Repeat attempt **with help**: resets to `stage = 0` (+1 day).

## MCP Interface

### Tools
- `log_problem(title, url, topic, difficulty, needed_help=False, minutes=None, notes="", solved_on=None)`
- `due_for_revision(as_of=None, topic=None, limit=20)`
- `weak_topics(min_attempts=1, limit=10)`
- `mock_set(count=5, target_minutes=None, as_of=None, difficulty=None)`
- `import_leetcode_submissions(username, limit=20, fetch_metadata=True)`

### Resources
- `dsa://progress` — read-only JSON summary of overall progress
- `dsa://problems/{problem_id}` — read-only JSON problem detail, review state, and attempt history

### Prompts
- `plan_todays_revision` — builds a daily revision plan from due problems and weak topics
- `run_mock_interview(count=4, target_minutes=60)` — starts a timed mock interview session

## Setup & Usage

```bash
uv sync
```

Run the server directly:

```bash
uv run python server.py
```

Test interactively with the MCP Inspector:

```bash
uv run mcp dev server.py
```

Run the unit tests:

```bash
uv run pytest
```

Set `DSA_TRACKER_DB_PATH` if you want to store the SQLite database at a custom path (defaults to `dsa_tracker.db` next to `db.py`).

## Deploy to fastmcp.cloud

1. Push this project to a GitHub repository.
2. In **fastmcp.cloud**, connect that repository.
3. Set the entrypoint to:

   ```text
   server:mcp
   ```

4. FastMCP Cloud will detect dependencies from `pyproject.toml` (`uv.lock` is also supported).

> Note: Cloud containers typically have ephemeral disks, so a local SQLite file (`dsa_tracker.db`) will reset across redeploys/restarts. For persistent multi-user cloud data, swap SQLite for a hosted database (e.g. Turso/libSQL or Postgres).
