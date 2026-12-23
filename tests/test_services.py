"""Unit tests for async DSA Practice Tracker services and SQLite layer."""

import asyncio
from datetime import date
from pathlib import Path

import pytest

import services


@pytest.fixture()
def temp_db(tmp_path: Path) -> Path:
    return tmp_path / "test_dsa.db"


def test_compute_next_review_progression_and_reset() -> None:
    start = date(2026, 1, 1)

    # First attempt -> stage 0 (+1 day)
    assert services.compute_next_review(None, False, start) == (0, "2026-01-02")
    assert services.compute_next_review(None, True, start) == (0, "2026-01-02")

    # Solve without help: 0 -> 1 (+7 days), 1 -> 2 (+21 days), 2 -> 3 (mastered)
    assert services.compute_next_review(0, False, start) == (1, "2026-01-08")
    assert services.compute_next_review(1, False, start) == (2, "2026-01-22")
    assert services.compute_next_review(2, False, start) == (3, None)

    # Need help at any stage -> reset to stage 0 (+1 day)
    assert services.compute_next_review(2, True, start) == (0, "2026-01-02")


def test_log_problem_and_due_for_revision(temp_db: Path) -> None:
    async def run() -> None:
        first = await services.log_problem(
            title="Two Sum",
            url="https://leetcode.com/problems/two-sum/",
            topic="Arrays",
            difficulty="Easy",
            needed_help=False,
            minutes=15,
            solved_on="2026-01-01",
            db_path=temp_db,
        )
        assert first["is_new_problem"] is True
        assert first["problem"]["topic"] == "arrays"
        assert first["problem"]["difficulty"] == "easy"
        assert first["review"]["stage"] == 0
        assert first["review"]["next_due"] == "2026-01-02"

        assert (await services.due_for_revision(as_of="2026-01-01", db_path=temp_db))["count"] == 0

        due = await services.due_for_revision(as_of="2026-01-02", db_path=temp_db)
        assert due["count"] == 1
        assert due["problems"][0]["title"] == "Two Sum"
        assert due["problems"][0]["overdue_days"] == 0

        second = await services.log_problem(
            title="Two Sum",
            url="https://leetcode.com/problems/two-sum/",
            topic="Arrays",
            difficulty="Easy",
            needed_help=False,
            minutes=10,
            solved_on="2026-01-02",
            db_path=temp_db,
        )
        assert second["is_new_problem"] is False
        assert second["review"]["stage"] == 1
        assert second["review"]["next_due"] == "2026-01-09"
        assert (await services.due_for_revision(as_of="2026-01-08", db_path=temp_db))["count"] == 0
        assert (await services.due_for_revision(as_of="2026-01-09", db_path=temp_db))["count"] == 1

        third = await services.log_problem(
            title="Two Sum",
            url="https://leetcode.com/problems/two-sum/",
            topic="Arrays",
            difficulty="Easy",
            needed_help=False,
            solved_on="2026-01-09",
            db_path=temp_db,
        )
        assert third["review"]["stage"] == 2
        assert third["review"]["next_due"] == "2026-01-30"

        fourth = await services.log_problem(
            title="Two Sum",
            url="https://leetcode.com/problems/two-sum/",
            topic="Arrays",
            difficulty="Easy",
            needed_help=False,
            solved_on="2026-01-30",
            db_path=temp_db,
        )
        assert fourth["review"]["mastered"] is True
        assert fourth["review"]["next_due"] is None

    asyncio.run(run())


def test_weak_topics_ranking(temp_db: Path) -> None:
    async def run() -> None:
        await services.log_problem(
            title="Coin Change",
            url="https://leetcode.com/problems/coin-change/",
            topic="dp",
            difficulty="medium",
            needed_help=True,
            solved_on="2026-01-01",
            db_path=temp_db,
        )
        await services.log_problem(
            title="House Robber",
            url="https://leetcode.com/problems/house-robber/",
            topic="dp",
            difficulty="medium",
            needed_help=True,
            solved_on="2026-01-02",
            db_path=temp_db,
        )
        await services.log_problem(
            title="Valid Parentheses",
            url="https://leetcode.com/problems/valid-parentheses/",
            topic="stack",
            difficulty="easy",
            needed_help=False,
            solved_on="2026-01-02",
            db_path=temp_db,
        )
        await services.log_problem(
            title="Number of Islands",
            url="https://leetcode.com/problems/number-of-islands/",
            topic="graphs",
            difficulty="medium",
            needed_help=True,
            solved_on="2026-01-02",
            db_path=temp_db,
        )
        await services.log_problem(
            title="Clone Graph",
            url="https://leetcode.com/problems/clone-graph/",
            topic="graphs",
            difficulty="medium",
            needed_help=False,
            solved_on="2026-01-03",
            db_path=temp_db,
        )

        ranked = await services.weak_topics(min_attempts=1, db_path=temp_db)
        assert [t["topic"] for t in ranked["topics"]] == ["dp", "graphs", "stack"]
        assert ranked["topics"][0]["help_rate"] == 1.0
        assert ranked["topics"][1]["help_rate"] == 0.5
        assert ranked["topics"][2]["help_rate"] == 0.0

    asyncio.run(run())


def test_mock_set_and_resources(temp_db: Path) -> None:
    async def run() -> None:
        await services.log_problem(
            title="Best Time to Buy and Sell Stock",
            url="https://leetcode.com/problems/best-time-to-buy-and-sell-stock/",
            topic="arrays",
            difficulty="easy",
            needed_help=False,
            minutes=15,
            solved_on="2026-01-01",
            db_path=temp_db,
        )
        await services.log_problem(
            title="Longest Increasing Subsequence",
            url="https://leetcode.com/problems/longest-increasing-subsequence/",
            topic="dp",
            difficulty="medium",
            needed_help=True,
            minutes=35,
            solved_on="2026-01-03",
            db_path=temp_db,
        )
        await services.log_problem(
            title="Word Break",
            url="https://leetcode.com/problems/word-break/",
            topic="dp",
            difficulty="medium",
            needed_help=True,
            minutes=30,
            solved_on="2026-01-04",
            db_path=temp_db,
        )

        result = await services.mock_set(count=2, as_of="2026-01-05", db_path=temp_db)
        assert result["count"] == 2
        assert "dp" in result["weak_topics_considered"]
        assert len({p["id"] for p in result["problems"]}) == 2

        progress = await services.get_progress(as_of="2026-01-05", db_path=temp_db)
        assert progress["total_problems"] == 3
        assert progress["total_attempts"] == 3
        assert progress["total_stuck_attempts"] == 2
        assert progress["due_now"] == 3

        first_id = result["problems"][0]["id"]
        detail = await services.get_problem_detail(first_id, db_path=temp_db)
        assert detail is not None
        assert detail["problem"]["id"] == first_id
        assert len(detail["attempts"]) == 1

    asyncio.run(run())


def test_validation_errors(temp_db: Path) -> None:
    async def run() -> None:
        with pytest.raises(ValueError, match="Invalid difficulty"):
            await services.log_problem(
                title="Bad",
                url="https://example.com/bad",
                topic="arrays",
                difficulty="impossible",
                db_path=temp_db,
            )

        assert await services.get_problem_detail(999, db_path=temp_db) is None

    asyncio.run(run())
