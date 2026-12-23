# DSA Practice Tracker (MCP Server)

An async MCP server built with Python, **FastMCP**, `aiosqlite`, and `httpx.AsyncClient` to help CSE students track DSA problem solving, spaced-repetition revisions (1, 7, and 21 days), weak topics, and timed mock interview sets.

- **Live Server:** `https://convinced-cyan-harrier.fastmcp.app/mcp`
- **Repository:** https://github.com/sky-033/DSA-tracker-mcp-server

## Architecture

```text
MCP Client (Claude, Cursor, MCP Inspector, etc.)
   │
   ▼  MCP (stdio locally / Streamable HTTP on fastmcp.cloud)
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

### Database Path
- Override with the `DSA_TRACKER_DB_PATH` environment variable.
- By default, stores `dsa_tracker.db` next to `db.py`.
- On read-only cloud filesystems (such as `fastmcp.cloud`), automatically falls back to the writable system temp directory (e.g., `/tmp/dsa_tracker.db`).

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

## Connect to the Live Server

### Claude / Cursor / Compatible MCP Clients
```json
{
  "mcpServers": {
    "dsa-tracker": {
      "url": "https://convinced-cyan-harrier.fastmcp.app/mcp"
    }
  }
}
```

### Claude Desktop (via `mcp-remote`, no OAuth needed)
```json
{
  "mcpServers": {
    "dsa-tracker": {
      "command": "npx",
      "args": ["-y", "mcp-remote", "https://convinced-cyan-harrier.fastmcp.app/mcp"]
    }
  }
}
```

### Python (`fastmcp.Client`)
```python
import asyncio
from fastmcp import Client

async def main():
    async with Client("https://convinced-cyan-harrier.fastmcp.app/mcp") as client:
        tools = await client.list_tools()
        print([t.name for t in tools])

asyncio.run(main())
```

## Local Setup & Development

```bash
uv sync
```

Run the server locally:

```bash
uv run python server.py
```

Test interactively with the MCP Inspector:

```bash
uv run mcp dev server.py
```

Run the unit tests:

```bash
uv run pytest -v
```

## Deploy to fastmcp.cloud

1. Push this project to a GitHub repository.
2. In **fastmcp.cloud**, connect that repository.
3. Set the entrypoint to:

   ```text
   server:mcp
   ```

4. FastMCP Cloud detects dependencies from `pyproject.toml` (`uv.lock` is also supported).

> **Note:** Cloud containers use ephemeral storage, so the SQLite database in `/tmp/dsa_tracker.db` resets across redeploys/restarts. For persistent multi-user cloud data, swap `db.py` to a hosted database (e.g., Turso/libSQL or Postgres).
