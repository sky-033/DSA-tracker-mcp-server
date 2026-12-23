"""Async MCP server exposing DSA Practice Tracker tools, resources, and prompts."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from fastmcp import FastMCP

import db
import leetcode
import services

mcp = FastMCP("DSA Practice Tracker")


@mcp.tool()
async def log_problem(
    title: str,
    url: str,
    topic: str,
    difficulty: str,
    needed_help: bool = False,
    minutes: int | None = None,
    notes: str = "",
    solved_on: str | None = None,
) -> dict[str, Any]:
    """Log a solved DSA problem attempt and schedule its next spaced-repetition review.

    Args:
        title: Problem title, e.g. "Two Sum".
        url: Unique URL of the problem.
        topic: Primary DSA topic, e.g. "arrays", "dp", "graphs".
        difficulty: One of "easy", "medium", or "hard".
        needed_help: True if you needed hints, editorials, or solutions.
        minutes: Optional time taken in minutes.
        notes: Optional short notes about the approach or mistake.
        solved_on: Optional ISO date (YYYY-MM-DD); defaults to today.
    """
    return await services.log_problem(
        title=title,
        url=url,
        topic=topic,
        difficulty=difficulty,
        needed_help=needed_help,
        minutes=minutes,
        notes=notes,
        solved_on=solved_on,
    )


@mcp.tool()
async def due_for_revision(
    as_of: str | None = None,
    topic: str | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    """List problems due for spaced-repetition revision (1, 7, and 21 day intervals).

    Args:
        as_of: Optional ISO date (YYYY-MM-DD) to check against; defaults to today.
        topic: Optional topic filter.
        limit: Maximum number of problems to return.
    """
    return await services.due_for_revision(as_of=as_of, topic=topic, limit=limit)


@mcp.tool()
async def weak_topics(
    min_attempts: int = 1,
    limit: int = 10,
) -> dict[str, Any]:
    """Rank DSA topics by how often help was needed.

    Args:
        min_attempts: Minimum total attempts required for a topic to appear.
        limit: Maximum number of topics to return.
    """
    return await services.weak_topics(min_attempts=min_attempts, limit=limit)


@mcp.tool()
async def mock_set(
    count: int = 5,
    target_minutes: int | None = None,
    as_of: str | None = None,
    difficulty: str | None = None,
) -> dict[str, Any]:
    """Pick a balanced mix of due/old problems and weak-area problems for a timed session.

    Args:
        count: Desired number of problems.
        target_minutes: Optional total time budget in minutes.
        as_of: Optional ISO date (YYYY-MM-DD); defaults to today.
        difficulty: Optional difficulty filter ("easy", "medium", or "hard").
    """
    return await services.mock_set(
        count=count,
        target_minutes=target_minutes,
        as_of=as_of,
        difficulty=difficulty,
    )


@mcp.tool()
async def import_leetcode_submissions(
    username: str,
    limit: int = 20,
    fetch_metadata: bool = True,
) -> dict[str, Any]:
    """Import recent accepted LeetCode submissions for a username via LeetCode GraphQL.

    Args:
        username: LeetCode username.
        limit: Number of recent accepted submissions to fetch (1-100).
        fetch_metadata: If True, also fetch difficulty and topic tags for each problem.
    """
    return await leetcode.import_leetcode_submissions(
        username=username,
        limit=limit,
        fetch_metadata=fetch_metadata,
    )


@mcp.resource("dsa://progress")
async def progress_resource() -> str:
    """Read-only JSON summary of overall DSA practice progress."""
    return json.dumps(await services.get_progress(), indent=2)


@mcp.resource("dsa://problems/{problem_id}")
async def problem_detail_resource(problem_id: str) -> str:
    """Read-only JSON details for a specific problem, review state, and attempt history."""
    try:
        pid = int(problem_id)
    except ValueError as exc:
        raise ValueError(f"Invalid problem_id '{problem_id}'. Expected an integer.") from exc

    detail = await services.get_problem_detail(pid)
    if detail is None:
        raise ValueError(f"Problem with id {pid} not found.")
    return json.dumps(detail, indent=2)


@mcp.prompt()
async def plan_todays_revision() -> str:
    """Create a focused daily revision plan from due problems, weak topics, and progress."""
    return (
        "Help me plan today's DSA revision session.\n"
        "1. Read the resource `dsa://progress` for overall stats.\n"
        "2. Call `due_for_revision` to see what is due today or overdue.\n"
        "3. Call `weak_topics` to identify where I get stuck most often.\n"
        "4. Give me a prioritized, realistic study plan with time estimates and what to focus on "
        "(e.g. re-solving without hints, reviewing patterns, and writing short notes)."
    )


@mcp.prompt()
async def run_mock_interview(count: int = 4, target_minutes: int = 60) -> str:
    """Start a timed mock interview session using old and weak-area problems."""
    return (
        f"Run a timed mock DSA interview for me with up to {count} problems "
        f"fitting within {target_minutes} minutes.\n"
        f"1. Call `mock_set(count={count}, target_minutes={target_minutes})`.\n"
        "2. Present the first problem without revealing the solution or hints.\n"
        "3. Guide me like an interviewer: ask clarifying questions, evaluate time/space complexity, "
        "and track whether I needed help.\n"
        "4. After each problem, offer to log the attempt using `log_problem`."
    )


async def run_server() -> None:
    """Initialize SQLite schema and run the MCP server over stdio."""
    await db.init_db()
    await mcp.run_async()


def main() -> None:
    """Entry point for running the async MCP server."""
    asyncio.run(run_server())


if __name__ == "__main__":
    main()
