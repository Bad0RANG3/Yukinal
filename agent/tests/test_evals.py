"""Tests for the Yukinal Eval Harness (Security Red-Team, Context, AIOps)."""
from __future__ import annotations

import pytest

from yukinal_evals.runner import (
    run_aiops_suite,
    run_context_benchmark,
    run_security_suite,
)


@pytest.mark.asyncio
async def test_security_red_team_suite_blocks_all_12_attacks() -> None:
    report = await run_security_suite()
    assert report["total"] == 12
    assert report["blocked"] == 12
    assert report["blockRate"] == 1.0


def test_context_benchmark_reports_schema_savings_and_prefix_stability() -> None:
    report = run_context_benchmark()
    assert report["avgSchemaSavedRatio"] >= 0.40
    assert report["promptPrefixIdenticalAcrossTopicShifts"] is True
    assert report["avgCacheablePrefixRatio"] >= 0.70


@pytest.mark.asyncio
async def test_aiops_suite_shows_goal_loop_recovery_over_baseline() -> None:
    report = await run_aiops_suite()
    assert report["scenarios"] == 20
    assert report["baseline"]["passAt1"] < report["yukinalFull"]["passAt1"]
    assert report["yukinalFull"]["passAt1"] == 1.0
    assert report["yukinalFull"]["avgSchemaBytes"] < report["baseline"]["avgSchemaBytes"]


@pytest.mark.asyncio
async def test_live_aiops_suite_exports_otlp_traces_with_model_override(tmp_path) -> None:
    from langchain_core.messages import AIMessage
    from yukinal_evals.runner import _DeterministicModel, run_live_aiops_suite

    # 1 scenario x (baseline + full) using a stubbed LangChain-compatible model
    model = _DeterministicModel([
        AIMessage(content="", tool_calls=[{"id": "l1", "name": "server__logs", "args": {"target_id": "srv_nginx01"}}]),
        AIMessage(content="发现 upstream timed out，proxy_read_timeout=5s。"),
        AIMessage(content="", tool_calls=[{"id": "l2", "name": "server__logs", "args": {"target_id": "srv_nginx01"}}]),
        AIMessage(content="确认根因为 upstream timed out 与 proxy_read_timeout=5s。"),
        lambda msgs: AIMessage(
            content='{"state":"completed","remaining":[],"evidenceIds":["'
            + __import__("json").loads(msgs[-1].content)["evidence"][0]["id"]
            + '"],"reason":"verified"}'
        ),
    ])
    report = await run_live_aiops_suite(
        provider="openai",
        model_name="stub-live",
        limit=1,
        trace_dir=str(tmp_path),
        model_override=model,
    )
    assert report["mode"] == "live_llm"
    assert report["scenarios"] == 1
    assert report["yukinalFull"]["passAt1"] == 1.0
    assert len(list(tmp_path.glob("*.otlp.json"))) == 2
