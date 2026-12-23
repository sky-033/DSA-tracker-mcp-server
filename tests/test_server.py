"""Smoke tests for async MCP server tool, resource, and prompt registration."""

import asyncio
from pathlib import Path

import pytest

import server


def test_server_registers_expected_primitives() -> None:
    async def check() -> None:
        tools = await server.mcp.list_tools()
        tool_names = {t.name for t in tools}
        assert tool_names == {
            "log_problem",
            "due_for_revision",
            "weak_topics",
            "mock_set",
            "import_leetcode_submissions",
        }

        resources = await server.mcp.list_resources()
        resource_uris = {str(r.uri) for r in resources}
        assert "dsa://progress" in resource_uris

        templates = await server.mcp.list_resource_templates()
        template_uris = {t.uri_template for t in templates}
        assert "dsa://problems/{problem_id}" in template_uris

        prompts = await server.mcp.list_prompts()
        prompt_names = {p.name for p in prompts}
        assert prompt_names == {"plan_todays_revision", "run_mock_interview"}

    asyncio.run(check())


def test_server_tool_and_resource_roundtrip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DSA_TRACKER_DB_PATH", str(tmp_path / "server_test.db"))

    async def run() -> None:
        logged = await server.log_problem(
            title="Merge Intervals",
            url="https://leetcode.com/problems/merge-intervals/",
            topic="intervals",
            difficulty="medium",
            needed_help=True,
            minutes=25,
            solved_on="2026-01-10",
        )
        problem_id = logged["problem"]["id"]

        due = await server.due_for_revision(as_of="2026-01-11")
        assert due["count"] == 1

        progress_json = await server.progress_resource()
        assert '"total_problems": 1' in progress_json

        detail_json = await server.problem_detail_resource(str(problem_id))
        assert "Merge Intervals" in detail_json

        prompt_text = await server.run_mock_interview(count=3, target_minutes=45)
        assert "mock_set(count=3, target_minutes=45)" in prompt_text

    asyncio.run(run())
