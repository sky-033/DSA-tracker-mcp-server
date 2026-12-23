"""Async SQLite persistence layer for the DSA Practice Tracker."""

from __future__ import annotations

import os
import tempfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import aiosqlite

DEFAULT_DB_PATH = Path(__file__).with_name("dsa_tracker.db")

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS problems (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    url TEXT NOT NULL UNIQUE,
    topic TEXT NOT NULL,
    difficulty TEXT NOT NULL CHECK (difficulty IN ('easy', 'medium', 'hard'))
);

CREATE TABLE IF NOT EXISTS attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    problem_id INTEGER NOT NULL,
    solved_on TEXT NOT NULL,
    needed_help INTEGER NOT NULL DEFAULT 0 CHECK (needed_help IN (0, 1)),
    minutes INTEGER,
    notes TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (problem_id) REFERENCES problems(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS reviews (
    problem_id INTEGER PRIMARY KEY,
    next_due TEXT,
    stage INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (problem_id) REFERENCES problems(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_problems_topic ON problems(topic);
CREATE INDEX IF NOT EXISTS idx_attempts_problem_id ON attempts(problem_id);
CREATE INDEX IF NOT EXISTS idx_reviews_next_due ON reviews(next_due);
"""


def _is_writable_dir(directory: Path) -> bool:
    """Return True if a directory exists (or can be created) and is writable."""
    try:
        directory.mkdir(parents=True, exist_ok=True)
        probe = directory / ".dsa_tracker_write_test"
        probe.touch(exist_ok=True)
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def resolve_db_path(db_path: str | Path | None = None) -> Path:
    """Resolve the database file path from explicit arg, env var, or writable default."""
    if db_path is not None:
        return Path(db_path)
    env_path = os.getenv("DSA_TRACKER_DB_PATH")
    if env_path:
        return Path(env_path)
    if _is_writable_dir(DEFAULT_DB_PATH.parent):
        return DEFAULT_DB_PATH
    return Path(tempfile.gettempdir()) / "dsa_tracker.db"


@asynccontextmanager
async def get_connection(
    db_path: str | Path | None = None,
) -> AsyncIterator[aiosqlite.Connection]:
    """Open an async SQLite connection with foreign keys and dict-like row access."""
    path = resolve_db_path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = await aiosqlite.connect(str(path))
    try:
        conn.row_factory = aiosqlite.Row
        await conn.execute("PRAGMA foreign_keys = ON;")
        yield conn
    finally:
        await conn.close()


async def init_db(db_path: str | Path | None = None) -> Path:
    """Initialize database schema if it does not already exist."""
    path = resolve_db_path(db_path)
    async with get_connection(path) as conn:
        await conn.executescript(SCHEMA_SQL)
        await conn.commit()
    return path


def _row_to_dict(row: aiosqlite.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


async def upsert_problem(
    conn: aiosqlite.Connection,
    title: str,
    url: str,
    topic: str,
    difficulty: str,
) -> dict[str, Any]:
    """Insert a problem or update its metadata when the URL already exists."""
    await conn.execute(
        """
        INSERT INTO problems (title, url, topic, difficulty)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(url) DO UPDATE SET
            title = excluded.title,
            topic = excluded.topic,
            difficulty = excluded.difficulty
        """,
        (title, url, topic, difficulty),
    )
    async with conn.execute("SELECT * FROM problems WHERE url = ?", (url,)) as cursor:
        row = await cursor.fetchone()
    return dict(row)


async def get_problem_by_id(
    conn: aiosqlite.Connection,
    problem_id: int,
) -> dict[str, Any] | None:
    async with conn.execute("SELECT * FROM problems WHERE id = ?", (problem_id,)) as cursor:
        row = await cursor.fetchone()
    return _row_to_dict(row)


async def get_problem_by_url(
    conn: aiosqlite.Connection,
    url: str,
) -> dict[str, Any] | None:
    async with conn.execute("SELECT * FROM problems WHERE url = ?", (url,)) as cursor:
        row = await cursor.fetchone()
    return _row_to_dict(row)


async def insert_attempt(
    conn: aiosqlite.Connection,
    problem_id: int,
    solved_on: str,
    needed_help: bool,
    minutes: int | None,
    notes: str,
) -> dict[str, Any]:
    cursor = await conn.execute(
        """
        INSERT INTO attempts (problem_id, solved_on, needed_help, minutes, notes)
        VALUES (?, ?, ?, ?, ?)
        """,
        (problem_id, solved_on, int(bool(needed_help)), minutes, notes),
    )
    attempt_id = cursor.lastrowid
    await cursor.close()
    async with conn.execute("SELECT * FROM attempts WHERE id = ?", (attempt_id,)) as cur:
        row = await cur.fetchone()
    return dict(row)


async def get_attempts_for_problem(
    conn: aiosqlite.Connection,
    problem_id: int,
) -> list[dict[str, Any]]:
    async with conn.execute(
        """
        SELECT * FROM attempts
        WHERE problem_id = ?
        ORDER BY solved_on DESC, id DESC
        """,
        (problem_id,),
    ) as cursor:
        rows = await cursor.fetchall()
    return [dict(r) for r in rows]


async def get_review(
    conn: aiosqlite.Connection,
    problem_id: int,
) -> dict[str, Any] | None:
    async with conn.execute("SELECT * FROM reviews WHERE problem_id = ?", (problem_id,)) as cursor:
        row = await cursor.fetchone()
    return _row_to_dict(row)


async def upsert_review(
    conn: aiosqlite.Connection,
    problem_id: int,
    next_due: str | None,
    stage: int,
) -> dict[str, Any]:
    await conn.execute(
        """
        INSERT INTO reviews (problem_id, next_due, stage)
        VALUES (?, ?, ?)
        ON CONFLICT(problem_id) DO UPDATE SET
            next_due = excluded.next_due,
            stage = excluded.stage
        """,
        (problem_id, next_due, stage),
    )
    async with conn.execute("SELECT * FROM reviews WHERE problem_id = ?", (problem_id,)) as cursor:
        row = await cursor.fetchone()
    return dict(row)


async def list_due_reviews(
    conn: aiosqlite.Connection,
    as_of: str,
    topic: str | None = None,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Return problems whose review next_due date is on or before as_of."""
    params: list[Any] = [as_of]
    topic_clause = ""
    if topic:
        topic_clause = "AND p.topic = ?"
        params.append(topic)
    params.append(limit)

    async with conn.execute(
        f"""
        SELECT
            p.id,
            p.title,
            p.url,
            p.topic,
            p.difficulty,
            r.next_due,
            r.stage,
            MAX(a.solved_on) AS last_solved_on,
            COUNT(a.id) AS attempt_count,
            SUM(a.needed_help) AS stuck_count,
            AVG(a.minutes) AS avg_minutes
        FROM problems p
        JOIN reviews r ON r.problem_id = p.id
        LEFT JOIN attempts a ON a.problem_id = p.id
        WHERE r.next_due IS NOT NULL
          AND r.next_due <= ?
          {topic_clause}
        GROUP BY p.id
        ORDER BY r.next_due ASC, r.stage ASC, p.id ASC
        LIMIT ?
        """,
        params,
    ) as cursor:
        rows = await cursor.fetchall()
    return [dict(r) for r in rows]


async def list_all_problems_with_reviews(
    conn: aiosqlite.Connection,
    difficulty: str | None = None,
) -> list[dict[str, Any]]:
    params: list[Any] = []
    where_clause = ""
    if difficulty:
        where_clause = "WHERE p.difficulty = ?"
        params.append(difficulty)

    async with conn.execute(
        f"""
        SELECT
            p.id,
            p.title,
            p.url,
            p.topic,
            p.difficulty,
            r.next_due,
            r.stage,
            MAX(a.solved_on) AS last_solved_on,
            COUNT(a.id) AS attempt_count,
            SUM(a.needed_help) AS stuck_count,
            AVG(a.minutes) AS avg_minutes
        FROM problems p
        LEFT JOIN reviews r ON r.problem_id = p.id
        LEFT JOIN attempts a ON a.problem_id = p.id
        {where_clause}
        GROUP BY p.id
        ORDER BY COALESCE(MAX(a.solved_on), '') ASC, p.id ASC
        """,
        params,
    ) as cursor:
        rows = await cursor.fetchall()
    return [dict(r) for r in rows]


async def list_topic_stats(conn: aiosqlite.Connection) -> list[dict[str, Any]]:
    async with conn.execute(
        """
        SELECT
            p.topic,
            COUNT(DISTINCT p.id) AS unique_problems,
            COUNT(a.id) AS total_attempts,
            COALESCE(SUM(a.needed_help), 0) AS stuck_attempts,
            AVG(a.minutes) AS avg_minutes
        FROM problems p
        JOIN attempts a ON a.problem_id = p.id
        GROUP BY p.topic
        ORDER BY p.topic ASC
        """
    ) as cursor:
        rows = await cursor.fetchall()
    return [dict(r) for r in rows]


async def get_progress_summary(
    conn: aiosqlite.Connection,
    as_of: str,
) -> dict[str, Any]:
    async with conn.execute(
        """
        SELECT
            (SELECT COUNT(*) FROM problems) AS total_problems,
            (SELECT COUNT(*) FROM attempts) AS total_attempts,
            (SELECT COALESCE(SUM(needed_help), 0) FROM attempts) AS total_stuck_attempts,
            (SELECT COUNT(*) FROM reviews WHERE next_due IS NULL) AS mastered_problems,
            (SELECT COUNT(*) FROM reviews WHERE next_due IS NOT NULL AND next_due <= ?) AS due_now
        """,
        (as_of,),
    ) as cursor:
        totals = await cursor.fetchone()

    async with conn.execute(
        """
        SELECT difficulty, COUNT(*) AS count
        FROM problems
        GROUP BY difficulty
        ORDER BY difficulty ASC
        """
    ) as cursor:
        by_difficulty_rows = await cursor.fetchall()

    async with conn.execute(
        """
        SELECT p.topic, COUNT(DISTINCT p.id) AS count, COUNT(a.id) AS attempts
        FROM problems p
        LEFT JOIN attempts a ON a.problem_id = p.id
        GROUP BY p.topic
        ORDER BY count DESC, p.topic ASC
        """
    ) as cursor:
        by_topic_rows = await cursor.fetchall()

    async with conn.execute(
        """
        SELECT
            a.id AS attempt_id,
            p.id AS problem_id,
            p.title,
            p.topic,
            p.difficulty,
            a.solved_on,
            a.needed_help,
            a.minutes
        FROM attempts a
        JOIN problems p ON p.id = a.problem_id
        ORDER BY a.solved_on DESC, a.id DESC
        LIMIT 10
        """
    ) as cursor:
        recent_rows = await cursor.fetchall()

    return {
        "as_of": as_of,
        "total_problems": totals["total_problems"],
        "total_attempts": totals["total_attempts"],
        "total_stuck_attempts": totals["total_stuck_attempts"],
        "mastered_problems": totals["mastered_problems"],
        "due_now": totals["due_now"],
        "by_difficulty": {row["difficulty"]: row["count"] for row in by_difficulty_rows},
        "by_topic": [dict(row) for row in by_topic_rows],
        "recent_attempts": [dict(row) for row in recent_rows],
    }
