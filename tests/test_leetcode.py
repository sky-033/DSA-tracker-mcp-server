"""Unit tests for the async optional LeetCode submission importer."""

import asyncio
import json
from pathlib import Path

import httpx

import leetcode
import services


def test_extract_and_import_leetcode_submissions(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert "leetcode.com/graphql" in str(request.url)
        body = json.loads(request.content.decode("utf-8"))
        query = body.get("query", "")
        variables = body.get("variables", {})

        if "recentAcSubmissionList" in query:
            assert variables["username"] == "alice"
            return httpx.Response(
                200,
                json={
                    "data": {
                        "recentAcSubmissionList": [
                            {
                                "id": "101",
                                "title": "Two Sum",
                                "titleSlug": "two-sum",
                                "timestamp": "1700000100",
                            },
                            {
                                "id": "102",
                                "title": "Two Sum",
                                "titleSlug": "two-sum",
                                "timestamp": "1700000200",
                            },
                            {
                                "id": "103",
                                "title": "Coin Change",
                                "titleSlug": "coin-change",
                                "timestamp": "1700000300",
                            },
                        ]
                    }
                },
            )

        if "questionData" in query:
            slug = variables["titleSlug"]
            if slug == "two-sum":
                return httpx.Response(
                    200,
                    json={
                        "data": {
                            "question": {
                                "difficulty": "Easy",
                                "topicTags": [{"name": "Array", "slug": "array"}],
                            }
                        }
                    },
                )
            if slug == "coin-change":
                return httpx.Response(
                    200,
                    json={
                        "data": {
                            "question": {
                                "difficulty": "Medium",
                                "topicTags": [
                                    {"name": "Dynamic Programming", "slug": "dynamic-programming"}
                                ],
                            }
                        }
                    },
                )

        return httpx.Response(404)

    async def run() -> None:
        transport = httpx.MockTransport(handler)
        db_path = tmp_path / "lc_test.db"

        async with httpx.AsyncClient(transport=transport) as client:
            summary = await leetcode.import_leetcode_submissions(
                username="alice",
                limit=10,
                fetch_metadata=True,
                db_path=db_path,
                client=client,
            )

        assert summary == {
            "username": "alice",
            "fetched_submissions": 3,
            "unique_accepted_problems": 2,
            "imported_new": 2,
            "logged_existing": 0,
        }

        progress = await services.get_progress(db_path=db_path)
        assert progress["total_problems"] == 2
        assert progress["by_difficulty"] == {"easy": 1, "medium": 1}
        topics = {row["topic"] for row in progress["by_topic"]}
        assert topics == {"array", "dynamic programming"}

    asyncio.run(run())
