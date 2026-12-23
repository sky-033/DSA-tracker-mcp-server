"""Async business logic for spaced repetition, weak-topic ranking, and mock sets."""

from __future__ import annotations

import asyncio
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import db

REVIEW_INTERVALS_DAYS: tuple[int, ...] = (1, 7, 21)
VALID_DIFFICULTIES = ("easy", "medium", "hard")
DEFAULT_MINUTES_BY_DIFFICULTY = {
    "easy": 15,
    "medium": 25,
    "hard": 40,
}


def normalize_difficulty(difficulty: str) -> str:
    value = difficulty.strip().lower()
    if value not in VALID_DIFFICULTIES:
        allowed = ", ".join(VALID_DIFFICULTIES)
        raise ValueError(f"Invalid difficulty '{difficulty}'. Expected one of: {allowed}.")
    return value


def normalize_topic(topic: str) -> str:
    value = " ".join(topic.strip().lower().split())
    if not value:
        raise ValueError("Topic must not be empty.")
    return value


def parse_iso_date(value: str | None) -> date:
    if value is None or not value.strip():
        return date.today()
    return date.fromisoformat(value.strip())


def compute_next_review(
    current_stage: int | None,
    needed_help: bool,
    solved_on: date,
) -> tuple[int, str | None]:
    """Compute the next spaced-repetition (stage, next_due) using 1, 7, 21 days.

    - First attempt: stage 0, due in 1 day.
    - Subsequent attempt needing help: reset to stage 0, due in 1 day.
    - Subsequent attempt without help: advance stage (0->1: 7d, 1->2: 21d, 2->3: mastered).
    """
    if current_stage is None or needed_help:
        next_stage = 0
        next_due = (solved_on + timedelta(days=REVIEW_INTERVALS_DAYS[0])).isoformat()
        return next_stage, next_due

    next_stage = current_stage + 1
    if next_stage < len(REVIEW_INTERVALS_DAYS):
        next_due = (solved_on + timedelta(days=REVIEW_INTERVALS_DAYS[next_stage])).isoformat()
        return next_stage, next_due

    return len(REVIEW_INTERVALS_DAYS), None


async def log_problem(
    title: str,
    url: str,
    topic: str,
    difficulty: str,
    needed_help: bool = False,
    minutes: int | None = None,
    notes: str = "",
    solved_on: str | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Record a solved problem attempt and update its spaced-repetition schedule."""
    clean_title = title.strip()
    clean_url = url.strip()
    if not clean_title:
        raise ValueError("Title must not be empty.")
    if not clean_url:
        raise ValueError("URL must not be empty.")
    if minutes is not None and minutes < 0:
        raise ValueError("Minutes must be non-negative.")

    clean_topic = normalize_topic(topic)
    clean_difficulty = normalize_difficulty(difficulty)
    attempt_date = parse_iso_date(solved_on)

    await db.init_db(db_path)
    async with db.get_connection(db_path) as conn:
        existing_problem = await db.get_problem_by_url(conn, clean_url)
        existing_review = (
            await db.get_review(conn, existing_problem["id"])
            if existing_problem is not None
            else None
        )
        current_stage = existing_review["stage"] if existing_review is not None else None

        problem = await db.upsert_problem(
            conn,
            title=clean_title,
            url=clean_url,
            topic=clean_topic,
            difficulty=clean_difficulty,
        )
        attempt = await db.insert_attempt(
            conn,
            problem_id=problem["id"],
            solved_on=attempt_date.isoformat(),
            needed_help=needed_help,
            minutes=minutes,
            notes=notes.strip(),
        )
        new_stage, next_due = compute_next_review(current_stage, needed_help, attempt_date)
        review = await db.upsert_review(conn, problem["id"], next_due, new_stage)
        await conn.commit()

    return {
        "problem": problem,
        "attempt": {**attempt, "needed_help": bool(attempt["needed_help"])},
        "review": {
            **review,
            "mastered": review["next_due"] is None,
            "interval_days": (
                REVIEW_INTERVALS_DAYS[review["stage"]]
                if review["stage"] < len(REVIEW_INTERVALS_DAYS)
                else None
            ),
        },
        "is_new_problem": existing_problem is None,
    }


async def due_for_revision(
    as_of: str | None = None,
    topic: str | None = None,
    limit: int = 20,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Return problems due for spaced-repetition revision on or before as_of."""
    if limit <= 0:
        raise ValueError("limit must be positive.")

    target_date = parse_iso_date(as_of)
    clean_topic = normalize_topic(topic) if topic else None

    await db.init_db(db_path)
    async with db.get_connection(db_path) as conn:
        rows = await db.list_due_reviews(conn, target_date.isoformat(), topic=clean_topic, limit=limit)

    items = []
    for row in rows:
        due_date = date.fromisoformat(row["next_due"])
        overdue_days = max(0, (target_date - due_date).days)
        items.append(
            {
                "id": row["id"],
                "title": row["title"],
                "url": row["url"],
                "topic": row["topic"],
                "difficulty": row["difficulty"],
                "next_due": row["next_due"],
                "stage": row["stage"],
                "overdue_days": overdue_days,
                "last_solved_on": row["last_solved_on"],
                "attempt_count": row["attempt_count"],
                "stuck_count": row["stuck_count"] or 0,
                "avg_minutes": round(row["avg_minutes"], 1) if row["avg_minutes"] is not None else None,
            }
        )

    return {
        "as_of": target_date.isoformat(),
        "topic": clean_topic,
        "count": len(items),
        "problems": items,
    }


async def weak_topics(
    min_attempts: int = 1,
    limit: int = 10,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Rank topics by how often help was needed."""
    if min_attempts < 1:
        raise ValueError("min_attempts must be at least 1.")
    if limit <= 0:
        raise ValueError("limit must be positive.")

    await db.init_db(db_path)
    async with db.get_connection(db_path) as conn:
        rows = await db.list_topic_stats(conn)

    ranked = []
    for row in rows:
        total = row["total_attempts"]
        if total < min_attempts:
            continue
        stuck = row["stuck_attempts"] or 0
        help_rate = stuck / total if total else 0.0
        ranked.append(
            {
                "topic": row["topic"],
                "unique_problems": row["unique_problems"],
                "total_attempts": total,
                "stuck_attempts": stuck,
                "help_rate": round(help_rate, 3),
                "avg_minutes": round(row["avg_minutes"], 1) if row["avg_minutes"] is not None else None,
            }
        )

    ranked.sort(
        key=lambda item: (item["help_rate"], item["stuck_attempts"], item["total_attempts"]),
        reverse=True,
    )
    ranked = ranked[:limit]
    return {
        "count": len(ranked),
        "topics": ranked,
    }


def _estimate_minutes(problem: dict[str, Any]) -> int:
    avg_minutes = problem.get("avg_minutes")
    if avg_minutes is not None and avg_minutes > 0:
        return int(round(avg_minutes))
    return DEFAULT_MINUTES_BY_DIFFICULTY.get(problem["difficulty"], 25)


async def mock_set(
    count: int = 5,
    target_minutes: int | None = None,
    as_of: str | None = None,
    difficulty: str | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Select a mix of due/old problems and weak-area problems for a timed session."""
    if count <= 0:
        raise ValueError("count must be positive.")
    if target_minutes is not None and target_minutes <= 0:
        raise ValueError("target_minutes must be positive.")

    target_date = parse_iso_date(as_of)
    clean_difficulty = normalize_difficulty(difficulty) if difficulty else None

    await db.init_db(db_path)
    async with db.get_connection(db_path) as conn:
        all_problems, topic_stats = await asyncio.gather(
            db.list_all_problems_with_reviews(conn, difficulty=clean_difficulty),
            db.list_topic_stats(conn),
        )

    if not all_problems:
        return {
            "as_of": target_date.isoformat(),
            "count": 0,
            "estimated_total_minutes": 0,
            "target_minutes": target_minutes,
            "weak_topics_considered": [],
            "problems": [],
        }

    topic_help_rate: dict[str, float] = {}
    for row in topic_stats:
        total = row["total_attempts"]
        stuck = row["stuck_attempts"] or 0
        topic_help_rate[row["topic"]] = (stuck / total) if total else 0.0

    weak_topic_list = sorted(
        topic_help_rate.items(),
        key=lambda kv: kv[1],
        reverse=True,
    )
    top_weak_topics = [topic for topic, rate in weak_topic_list if rate > 0][:3]

    old_or_due = sorted(
        all_problems,
        key=lambda p: (
            0 if (p["next_due"] is not None and p["next_due"] <= target_date.isoformat()) else 1,
            p["next_due"] or "9999-12-31",
            p["last_solved_on"] or "",
            p["id"],
        ),
    )

    weak_area = sorted(
        all_problems,
        key=lambda p: (
            0 if p["topic"] in top_weak_topics else 1,
            -topic_help_rate.get(p["topic"], 0.0),
            -(p["stuck_count"] or 0),
            p["last_solved_on"] or "",
            p["id"],
        ),
    )

    selected: list[dict[str, Any]] = []
    seen_ids: set[int] = set()
    total_minutes = 0

    def try_add(problem: dict[str, Any], reason: str) -> bool:
        nonlocal total_minutes
        if problem["id"] in seen_ids or len(selected) >= count:
            return False
        est = _estimate_minutes(problem)
        if target_minutes is not None and selected and total_minutes + est > target_minutes:
            return False
        seen_ids.add(problem["id"])
        total_minutes += est
        selected.append(
            {
                "id": problem["id"],
                "title": problem["title"],
                "url": problem["url"],
                "topic": problem["topic"],
                "difficulty": problem["difficulty"],
                "reason": reason,
                "estimated_minutes": est,
                "next_due": problem["next_due"],
                "last_solved_on": problem["last_solved_on"],
                "stuck_count": problem["stuck_count"] or 0,
            }
        )
        return True

    old_idx = 0
    weak_idx = 0
    while len(selected) < count and (old_idx < len(old_or_due) or weak_idx < len(weak_area)):
        added_any = False
        if old_idx < len(old_or_due):
            candidate = old_or_due[old_idx]
            old_idx += 1
            reason = (
                "due_for_revision"
                if (candidate["next_due"] is not None and candidate["next_due"] <= target_date.isoformat())
                else "older_practice"
            )
            if try_add(candidate, reason):
                added_any = True
        if len(selected) < count and weak_idx < len(weak_area):
            candidate = weak_area[weak_idx]
            weak_idx += 1
            if try_add(candidate, "weak_topic"):
                added_any = True
        if not added_any and old_idx >= len(old_or_due) and weak_idx >= len(weak_area):
            break

    return {
        "as_of": target_date.isoformat(),
        "count": len(selected),
        "estimated_total_minutes": total_minutes,
        "target_minutes": target_minutes,
        "weak_topics_considered": top_weak_topics,
        "problems": selected,
    }


async def get_progress(
    as_of: str | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    target_date = parse_iso_date(as_of)
    await db.init_db(db_path)
    async with db.get_connection(db_path) as conn:
        return await db.get_progress_summary(conn, target_date.isoformat())


async def get_problem_detail(
    problem_id: int,
    db_path: str | Path | None = None,
) -> dict[str, Any] | None:
    await db.init_db(db_path)
    async with db.get_connection(db_path) as conn:
        problem = await db.get_problem_by_id(conn, problem_id)
        if problem is None:
            return None
        attempts, review = await asyncio.gather(
            db.get_attempts_for_problem(conn, problem_id),
            db.get_review(conn, problem_id),
        )

    return {
        "problem": problem,
        "review": review,
        "attempts": [{**a, "needed_help": bool(a["needed_help"])} for a in attempts],
    }
