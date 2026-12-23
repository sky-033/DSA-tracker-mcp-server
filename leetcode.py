"""Async optional LeetCode GraphQL importer for recent accepted submissions."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

import services

LEETCODE_GRAPHQL_URL = "https://leetcode.com/graphql"

RECENT_AC_QUERY = """
query recentAcSubmissions($username: String!, $limit: Int!) {
  recentAcSubmissionList(username: $username, limit: $limit) {
    id
    title
    titleSlug
    timestamp
  }
}
"""

QUESTION_DETAIL_QUERY = """
query questionData($titleSlug: String!) {
  question(titleSlug: $titleSlug) {
    difficulty
    topicTags {
      name
      slug
    }
  }
}
"""


def normalize_leetcode_difficulty(difficulty: str | None) -> str:
    """Map LeetCode difficulty text to easy, medium, or hard."""
    if not difficulty:
        return "medium"
    value = difficulty.strip().lower()
    if value in ("easy", "medium", "hard"):
        return value
    return "medium"


def extract_accepted_problems(
    submissions: list[dict[str, Any]],
    metadata_by_slug: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Extract unique accepted problems from LeetCode recentAcSubmissionList."""
    meta = metadata_by_slug or {}
    seen_slugs: set[str] = set()
    extracted: list[dict[str, Any]] = []

    for sub in submissions:
        slug = (sub.get("titleSlug") or "").strip()
        title = (sub.get("title") or "").strip()
        if not slug or not title or slug in seen_slugs:
            continue
        seen_slugs.add(slug)

        info = meta.get(slug) or {}
        tags = info.get("topicTags") or []
        if tags:
            first_tag = tags[0]
            topic = (first_tag.get("name") or first_tag.get("slug") or "general").strip().lower()
        else:
            topic = "general"

        difficulty = normalize_leetcode_difficulty(info.get("difficulty"))

        raw_ts = sub.get("timestamp")
        solved_on: str | None = None
        if raw_ts is not None:
            try:
                ts = int(raw_ts)
                solved_on = datetime.fromtimestamp(ts, tz=timezone.utc).date().isoformat()
            except (TypeError, ValueError, OSError):
                solved_on = None

        extracted.append(
            {
                "title": title,
                "url": f"https://leetcode.com/problems/{slug}/",
                "topic": topic,
                "difficulty": difficulty,
                "solved_on": solved_on,
                "notes": f"Imported from LeetCode ({slug})",
            }
        )

    return extracted


async def _fetch_question_metadata(
    client: httpx.AsyncClient,
    title_slug: str,
) -> dict[str, Any]:
    """Fetch difficulty and topic tags for a LeetCode problem slug."""
    try:
        response = await client.post(
            LEETCODE_GRAPHQL_URL,
            json={
                "query": QUESTION_DETAIL_QUERY,
                "variables": {"titleSlug": title_slug},
            },
            headers={"Referer": f"https://leetcode.com/problems/{title_slug}/"},
            timeout=15.0,
        )
        response.raise_for_status()
        payload = response.json()
        return (payload.get("data") or {}).get("question") or {}
    except (httpx.HTTPError, ValueError):
        return {}


async def import_leetcode_submissions(
    username: str,
    limit: int = 20,
    fetch_metadata: bool = True,
    db_path: str | Path | None = None,
    client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Fetch recent accepted LeetCode submissions and log them into the tracker."""
    clean_username = username.strip()
    if not clean_username:
        raise ValueError("LeetCode username must not be empty.")
    if limit <= 0 or limit > 100:
        raise ValueError("limit must be between 1 and 100.")

    async def _run(active_client: httpx.AsyncClient) -> dict[str, Any]:
        response = await active_client.post(
            LEETCODE_GRAPHQL_URL,
            json={
                "query": RECENT_AC_QUERY,
                "variables": {"username": clean_username, "limit": limit},
            },
            headers={"Referer": f"https://leetcode.com/u/{clean_username}/"},
            timeout=15.0,
        )
        response.raise_for_status()
        payload = response.json()
        if payload.get("errors"):
            message = payload["errors"][0].get("message", "Unknown LeetCode GraphQL error")
            raise RuntimeError(f"LeetCode API error: {message}")

        submissions = (payload.get("data") or {}).get("recentAcSubmissionList") or []

        metadata_by_slug: dict[str, dict[str, Any]] = {}
        if fetch_metadata:
            unique_slugs = {
                (sub.get("titleSlug") or "").strip()
                for sub in submissions
                if (sub.get("titleSlug") or "").strip()
            }
            for slug in unique_slugs:
                metadata_by_slug[slug] = await _fetch_question_metadata(active_client, slug)

        problems = extract_accepted_problems(submissions, metadata_by_slug=metadata_by_slug)

        imported_count = 0
        updated_count = 0
        for item in problems:
            result = await services.log_problem(
                title=item["title"],
                url=item["url"],
                topic=item["topic"],
                difficulty=item["difficulty"],
                needed_help=False,
                minutes=None,
                notes=item["notes"],
                solved_on=item["solved_on"],
                db_path=db_path,
            )
            if result["is_new_problem"]:
                imported_count += 1
            else:
                updated_count += 1

        return {
            "username": clean_username,
            "fetched_submissions": len(submissions),
            "unique_accepted_problems": len(problems),
            "imported_new": imported_count,
            "logged_existing": updated_count,
        }

    if client is not None:
        return await _run(client)
    async with httpx.AsyncClient() as owned_client:
        return await _run(owned_client)
