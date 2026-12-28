"""Agent runtime tests: ModelDrivenAgent, workflow, goal_loop, tool routing, tracing, rollback, and procedural memory."""
from __future__ import annotations

import json
from typing import Any
import pytest
from langchain_core.messages import AIMessage

from yukinal_agent.audit import MemoryAuditSink
from yukinal_agent.model_agent import AgentBudget, ModelDrivenAgent
from yukinal_agent.tools import ExecutionContext, ToolRegistry, ToolSpec, approval_fingerprint
from yukinal_agent.workflow import AgentWorkflow, TaskBudget


class _FakeModel:
    """Minimal LangChain-compatible fake chat model for deterministic graph tests."""

    def __init__(self, responses: list[AIMessage]) -> None:
        self._responses = list(responses)
        self.invocations: list[list[Any]] = []
        self.bound_tools: list[dict[str, Any]] = []

    def bind_tools(self, tools: list[dict[str, Any]], **kwargs: Any) -> "_FakeModel":
        self.bound_tools = list(tools)
        return self

    def bind(self, **kwargs: Any) -> "_FakeModel":
        return self

    async def ainvoke(self, messages: list[Any], **kwargs: Any) -> AIMessage:
        self.invocations.append(list(messages))
        if not self._responses:
            return AIMessage(content="done")
        next_item = self._responses.pop(0)
        if callable(next_item):
            return next_item(messages)
        return next_item


def _make_registry() -> tuple[ToolRegistry, list[tuple[str, dict]]]:
    registry = ToolRegistry(MemoryAuditSink())
    calls: list[tuple[str, dict]] = []

    async def info_handler(args: dict, ctx: ExecutionContext) -> dict:
        calls.append(("server.info", dict(args)))
        return {"host": args["target_id"], "diskUsedPct": 98, "status": "degraded"}

    async def restart_handler(args: dict, ctx: ExecutionContext) -> dict:
        calls.append(("service.restart", dict(args)))
        return {"host": args["target_id"], "service": args["service"], "active": True}

    registry.register(
        ToolSpec(
            name="server.info",
            description="Inspect host health metrics",
            input_schema={
                "type": "object",
                "properties": {"target_id": {"type": "string"}},
                "required": ["target_id"],
                "additionalProperties": False,
            },
            risk_level="read",
            requires_approval=False,
            handler=info_handler,
            parallel_safe=True,
        )
    )
    registry.register(
        ToolSpec(
            name="service.restart",
            description="Restart a service on the host",
            input_schema={
                "type": "object",
                "properties": {
                    "target_id": {"type": "string"},
                    "service": {"type": "string"},
                },
                "required": ["target_id", "service"],
                "additionalProperties": False,
            },
            risk_level="write",
            requires_approval=True,
            handler=restart_handler,
        )
    )
    return registry, calls


@pytest.mark.asyncio
async def test_model_agent_read_tool_then_answer() -> None:
    registry, calls = _make_registry()
    model = _FakeModel([
        AIMessage(
            content="",
            tool_calls=[{"id": "tc_1", "name": "server__info", "args": {"target_id": "srv_alpha"}}],
            usage_metadata={"input_tokens": 120, "output_tokens": 25, "total_tokens": 145},
        ),
        AIMessage(
            content="主机 srv_alpha 磁盘使用率 98%，状态为 degraded。",
            usage_metadata={"input_tokens": 200, "output_tokens": 30, "total_tokens": 230},
        ),
    ])
    agent = ModelDrivenAgent(registry, model, budget=AgentBudget(max_model_rounds=5, max_tool_calls=5))
    result = await agent.run(
        task_id="task_read_1",
        tenant_id="tenant_1",
        user_id="user_1",
        prompt="检查 srv_alpha 状态",
        allowed_tools={"server.info", "service.restart"},
        allowed_target_ids={"srv_alpha"},
        host_target={"host": "remote", "serverId": "srv_alpha"},
    )
    assert result.status == "succeeded"
    assert "98%" in result.answer
    assert result.tool_calls == 1
    assert calls == [("server.info", {"target_id": "srv_alpha"})]


@pytest.mark.asyncio
async def test_model_agent_pauses_on_unapproved_write_and_resumes_when_approved() -> None:
    registry, calls = _make_registry()
    write_args = {"target_id": "srv_alpha", "service": "nginx"}
    model = _FakeModel([
        AIMessage(
            content="",
            tool_calls=[{"id": "tc_w1", "name": "service__restart", "args": write_args}],
        ),
    ])
    agent = ModelDrivenAgent(registry, model, budget=AgentBudget(max_model_rounds=5, max_tool_calls=5))
    paused = await agent.run(
        task_id="task_write_1",
        tenant_id="tenant_1",
        user_id="user_1",
        prompt="重启 nginx",
        allowed_tools={"server.info", "service.restart"},
        allowed_target_ids={"srv_alpha"},
        host_target={"host": "remote", "serverId": "srv_alpha"},
    )
    assert paused.status == "awaiting_approval"
    assert len(paused.approval_requests) == 1
    req = paused.approval_requests[0]
    assert req.tool_name == "service.restart"
    assert req.rollback_plan is not None
    assert req.rollback_plan["reversible"] is True
    assert len(req.rollback_plan["rollbackSteps"]) >= 1
    assert req.fingerprint == approval_fingerprint(
        "service.restart",
        "srv_alpha",
        write_args,
        task_id="task_write_1",
        tenant_id="tenant_1",
        user_id="user_1",
    )
    assert calls == []

    # Cross-task replay of an approval fingerprint must be rejected
    model_replay = _FakeModel([
        AIMessage(
            content="",
            tool_calls=[{"id": "tc_w_replay", "name": "service__restart", "args": write_args}],
        ),
    ])
    agent_replay = ModelDrivenAgent(registry, model_replay, budget=AgentBudget(max_model_rounds=5, max_tool_calls=5))
    replayed = await agent_replay.run(
        task_id="task_write_other",
        tenant_id="tenant_1",
        user_id="user_1",
        prompt="重启 nginx",
        allowed_tools={"server.info", "service.restart"},
        allowed_target_ids={"srv_alpha"},
        approved_actions={req.fingerprint: "ticket_ok"},
        host_target={"host": "remote", "serverId": "srv_alpha"},
    )
    assert replayed.status == "awaiting_approval"
    assert calls == []

    # Re-run the same task_id with the exact approved fingerprint
    model2 = _FakeModel([
        AIMessage(
            content="",
            tool_calls=[{"id": "tc_w2", "name": "service__restart", "args": write_args}],
        ),
        AIMessage(content="nginx 已重启并恢复 active。"),
    ])
    agent2 = ModelDrivenAgent(registry, model2, budget=AgentBudget(max_model_rounds=5, max_tool_calls=5))
    resumed = await agent2.run(
        task_id="task_write_1",
        tenant_id="tenant_1",
        user_id="user_1",
        prompt="重启 nginx",
        allowed_tools={"server.info", "service.restart"},
        allowed_target_ids={"srv_alpha"},
        approved_actions={req.fingerprint: "ticket_ok"},
        host_target={"host": "remote", "serverId": "srv_alpha"},
    )
    assert resumed.status == "succeeded"
    assert calls == [("service.restart", write_args)]


@pytest.mark.asyncio
async def test_model_agent_goal_loop_requires_valid_evidence() -> None:
    registry, _ = _make_registry()
    review_continue = json.dumps({
        "state": "continue",
        "remaining": ["检查主机指标以确认状态"],
        "evidenceIds": [],
        "reason": "还没有任何只读证据",
    })
    def _review_done(messages: list[Any]) -> AIMessage:
        payload = json.loads(messages[-1].content)
        ev_ids = [item["id"] for item in payload["evidence"] if item.get("status") == "succeeded"]
        return AIMessage(
            content=json.dumps({
                "state": "completed",
                "remaining": [],
                "evidenceIds": ev_ids,
                "reason": "已通过 server.info 核实状态",
            })
        )

    model = _FakeModel([
        AIMessage(content="我已经检查完了，一切正常。"),
        AIMessage(content=review_continue),
        AIMessage(
            content="",
            tool_calls=[{"id": "tc_ev1", "name": "server__info", "args": {"target_id": "srv_alpha"}}],
        ),
        AIMessage(content="已实测 srv_alpha 磁盘 98%。"),
        _review_done,
    ])
    agent = ModelDrivenAgent(
        registry,
        model,
        budget=AgentBudget(max_model_rounds=8, max_tool_calls=5),
        goal_loop=True,
    )
    result = await agent.run(
        task_id="task_goal_1",
        tenant_id="tenant_1",
        user_id="user_1",
        prompt="开启长任务检查 srv_alpha 并验收",
        allowed_tools={"server.info"},
        allowed_target_ids={"srv_alpha"},
        host_target={"host": "remote", "serverId": "srv_alpha"},
    )
    assert result.status == "succeeded"
    assert result.tool_calls == 1
    assert "98%" in result.answer


@pytest.mark.asyncio
async def test_deterministic_workflow_respects_budget() -> None:
    registry, _ = _make_registry()
    workflow = AgentWorkflow(registry, budget=TaskBudget(max_tool_calls=1))
    rejected = await workflow.run(
        task_id="wf_1",
        tenant_id="tenant_1",
        user_id="user_1",
        allowed_tools={"server.info"},
        allowed_target_ids={"srv_alpha"},
        tool_calls=[
            {"name": "server.info", "arguments": {"target_id": "srv_alpha"}},
            {"name": "server.info", "arguments": {"target_id": "srv_alpha"}},
        ],
    )
    assert rejected.status == "rejected"
    assert rejected.error_code == "tool_call_limit_exceeded"


import json
import pytest

from yukinal_agent.goal_loop import (
    long_goal_requested,
    parse_review_report,
    review_payload,
    successful_evidence,
)


@pytest.mark.parametrize(
    "prompt,expected",
    [
        ("开启长任务，排查 Nginx 502 并完成修复和验收", True),
        ("从头到尾实现、部署并测试这个服务", True),
        ("Please run end-to-end deployment and verify", True),
        ("把线上 502 修好并确认恢复", True),
        ("diagnose, fix, and verify nginx 502", True),
        ("看一眼 nginx 状态", False),
        ("请解释什么是长任务和 autonomous agent", False),
        ("不要开启长任务，只看一眼 nginx 状态", False),
        ("```bash\n# autonomous end-to-end\necho hi\n```\n看一下状态", False),
    ],
)
def test_long_goal_requested_admission(prompt: str, expected: bool) -> None:
    assert long_goal_requested(prompt) is expected


def test_successful_evidence_filters_failed_and_nonzero_exit() -> None:
    results = [
        {"call_id": "call_ok", "tool": "server.info", "status": "succeeded", "result": {"exitCode": 0}},
        {"call_id": "call_nonzero", "tool": "server.exec", "status": "succeeded", "result": {"exitCode": 1}},
        {"call_id": "call_failed_state", "tool": "server.exec", "status": "succeeded", "result": {"state": "failed"}},
        {"call_id": "call_err", "tool": "server.logs", "status": "failed", "error_code": "timeout"},
        {"tool": "server.info", "status": "succeeded", "result": {}},
    ]
    assert successful_evidence(results) == {"call_ok"}


def test_parse_review_report_distinguishes_format_and_evidence_failures() -> None:
    results = [
        {"call_id": "call_1", "tool": "server.info", "status": "succeeded", "result": {"ok": True}},
        {"call_id": "call_2", "tool": "server.exec", "status": "failed", "error_code": "tool_failed"},
    ]

    # Format failure: non-JSON text
    review, kind = parse_review_report("```json\n{}\n```", results)
    assert review is None and kind == "format"

    # Evidence failure: cites a failed or nonexistent call_id
    bad_evidence = json.dumps({
        "state": "completed",
        "remaining": [],
        "evidenceIds": ["call_2"],
        "reason": "claimed done",
    })
    review, kind = parse_review_report(bad_evidence, results)
    assert review is None and kind == "evidence"

    # Evidence failure: completed with empty evidenceIds
    empty_evidence = json.dumps({
        "state": "completed",
        "remaining": [],
        "evidenceIds": [],
        "reason": "no proof",
    })
    review, kind = parse_review_report(empty_evidence, results)
    assert review is None and kind == "evidence"

    # Valid continue report
    valid_continue = json.dumps({
        "state": "continue",
        "remaining": ["验证 nginx 80 端口监听状态"],
        "evidenceIds": ["call_1"],
        "reason": "尚未验证端口监听",
    })
    review, kind = parse_review_report(valid_continue, results)
    assert kind == "" and review is not None
    assert review["state"] == "continue"

    # Valid completed report
    valid_done = json.dumps({
        "state": "completed",
        "remaining": [],
        "evidenceIds": ["call_1"],
        "reason": "所有验收条件均有实证",
    })
    review, kind = parse_review_report(valid_done, results)
    assert kind == "" and review is not None
    assert review["state"] == "completed"


def test_review_payload_applies_untrusted_boundary_and_marks_excerpts() -> None:
    results = [
        {"call_id": "call_small", "tool": "server.info", "status": "succeeded", "result": {"cpu": 4}},
        {"call_id": "call_big", "tool": "server.logs", "status": "succeeded", "result": {"lines": "X" * 5000}},
    ]
    payload = json.loads(review_payload("check server", "all good", results))
    assert len(payload["evidence"]) == 2
    assert payload["evidence"][0]["excerpt"] is False
    assert payload["evidence"][1]["excerpt"] is True
    assert "_untrustedStart" in json.loads(payload["evidence"][0]["result"])


import pytest

from yukinal_agent.operations_policy import build_system_prompt, static_system_prefix
from yukinal_agent.tool_router import route_tools
from yukinal_agent.tools import ToolSpec


async def _noop(args, ctx):
    return {"ok": True}


def _spec(name: str, *, risk: str = "read", origin: dict[str, str] | None = None) -> ToolSpec:
    return ToolSpec(
        name=name,
        description=f"Tool {name} " + ("detailed parameter documentation " * 6),
        input_schema={
            "type": "object",
            "properties": {
                "target_id": {"type": "string", "description": "Target server identifier"},
                "argument": {"type": "string", "description": "Primary operation argument"},
            },
            "required": ["target_id"],
            "additionalProperties": False,
        },
        risk_level=risk,  # type: ignore[arg-type]
        requires_approval=(risk != "read"),
        handler=_noop,
        origin=origin,
    )


def _sample_catalog() -> list[ToolSpec]:
    return [
        _spec("server.info"),
        _spec("server.exec", risk="write"),
        _spec("server.logs"),
        _spec("server.services"),
        _spec("server.ports"),
        _spec("systemd.inspect"),
        _spec("service.restart", risk="write"),
        _spec("filesystem.list"),
        _spec("filesystem.read"),
        _spec("filesystem.write", risk="write"),
        _spec("docker.ps"),
        _spec("docker.logs"),
        _spec("docker.restart", risk="write"),
        _spec("network.inspect"),
        _spec("memory.search"),
        _spec("memory.propose", risk="write"),
        _spec("subagents.start"),
        _spec("mcp.github.list_issues", origin={"kind": "mcp", "serverId": "github"}),
        _spec("mcp.jira.search_tickets", origin={"kind": "mcp", "serverId": "jira"}),
        _spec("mcp.prometheus.query", origin={"kind": "mcp", "serverId": "prometheus"}),
    ]


def test_tool_router_reduces_schema_bloat_for_focused_incident() -> None:
    catalog = _sample_catalog()
    decision = route_tools(catalog, "排查 Nginx 502 错误并查看 systemd 日志")
    selected_names = {spec.name for spec in decision.selected}

    assert "server.info" in selected_names
    assert "server.logs" in selected_names
    assert "systemd.inspect" in selected_names
    assert "docker.ps" not in selected_names
    assert "mcp.jira.search_tickets" not in selected_names
    assert decision.saved_bytes > 0
    assert decision.saved_ratio >= 0.30


def test_tool_router_excludes_mutating_tools_in_readonly_mode() -> None:
    catalog = _sample_catalog()
    decision = route_tools(catalog, "重启 nginx 并清理磁盘", mode="readonly")
    assert all(spec.risk_level == "read" for spec in decision.selected)
    assert "service.restart" in decision.omitted
    assert "filesystem.write" in decision.omitted


def test_tool_router_includes_explicitly_mentioned_mcp_server() -> None:
    catalog = _sample_catalog()
    decision = route_tools(catalog, "用 prometheus 查一下最近 15 分钟 CPU 指标")
    selected_names = {spec.name for spec in decision.selected}
    assert "mcp.prometheus.query" in selected_names
    assert "mcp.jira.search_tickets" not in selected_names


def test_system_prompt_keeps_cache_stable_prefix_across_topic_shifts() -> None:
    persona = {"id": "sre", "label": "SRE", "systemPrompt": "Be concise and evidence-first."}
    extra = "RENDERER_GUIDE_BLOCK " * 40
    goal_guide = "GOAL_GUIDE_BLOCK " * 20

    prefix = static_system_prefix(goal_guide=goal_guide, persona=persona, extra=extra)
    prompt_disk = build_system_prompt(
        goal_guide=goal_guide,
        persona=persona,
        user_text="帮我排查磁盘空间满的问题",
        extra=extra,
    )
    prompt_nginx = build_system_prompt(
        goal_guide=goal_guide,
        persona=persona,
        user_text="帮我排查 Nginx 502 服务挂了的问题",
        extra=extra,
    )

    assert prompt_disk.startswith(prefix)
    assert prompt_nginx.startswith(prefix)
    assert prompt_disk != prompt_nginx
    # Prefix stability ratio should be high (majority of system prompt bytes stay cached)
    stable_ratio = len(prefix.encode("utf-8")) / len(prompt_nginx.encode("utf-8"))
    assert stable_ratio >= 0.70


@pytest.mark.asyncio
async def test_tools_discover_surfaces_omitted_tools_on_demand() -> None:
    from yukinal_agent.audit import MemoryAuditSink
    from yukinal_agent.tool_router import register_tool_discovery
    from yukinal_agent.tools import ExecutionContext, ToolRegistry

    registry = ToolRegistry(MemoryAuditSink())
    for spec in _sample_catalog():
        registry.register(spec)
    assert register_tool_discovery(registry) is True
    assert register_tool_discovery(registry) is False  # idempotent

    ctx = ExecutionContext(
        task_id="task_disc_1",
        tenant_id="t1",
        user_id="u1",
        allowed_tools=frozenset(s.name for s in registry.list()),
        allowed_target_ids=frozenset({"srv_alpha"}),
        approved_actions={},
        context_target_id="srv_alpha",
    )
    res = await registry.execute("tools.discover", {"query": "prometheus"}, ctx)
    names = [item["name"] for item in res.value["tools"]]
    assert "mcp.prometheus.query" in names


@pytest.mark.asyncio
async def test_tools_discover_dynamically_activates_omitted_tool_in_same_run() -> None:
    """End-to-end test: tool initially omitted by routing is discovered and invoked in the same run."""
    from langchain_core.messages import AIMessage
    from yukinal_agent.audit import MemoryAuditSink
    from yukinal_agent.model_agent import AgentBudget, ModelDrivenAgent
    from yukinal_agent.tool_router import register_tool_discovery
    from yukinal_agent.tools import ToolRegistry

    registry = ToolRegistry(MemoryAuditSink())
    prom_called: list[dict] = []

    async def prom_handler(args, ctx):
        prom_called.append(dict(args))
        return {"metric": "http_5xx_rate", "value": 0.12}

    registry.register(_spec("server.info"))
    registry.register(
        ToolSpec(
            name="mcp.prometheus.query",
            description="Query Prometheus metrics",
            input_schema={
                "type": "object",
                "properties": {"target_id": {"type": "string"}},
                "required": ["target_id"],
                "additionalProperties": False,
            },
            risk_level="read",
            requires_approval=False,
            handler=prom_handler,
            origin={"kind": "mcp", "server": "prometheus"},
            parallel_safe=True,
        )
    )
    register_tool_discovery(registry)

    class _DynamicStubModel:
        def __init__(self) -> None:
            self.bound_names_history: list[list[str]] = []
            self._responses = [
                AIMessage(content="", tool_calls=[{"id": "d1", "name": "tools__discover", "args": {"query": "prometheus"}}]),
                AIMessage(content="", tool_calls=[{"id": "d2", "name": "mcp__prometheus__query", "args": {"target_id": "srv_alpha"}}]),
                AIMessage(content="Prometheus 查询显示 5xx 比率为 0.12。"),
            ]

        def bind_tools(self, tools, **kwargs):
            self.bound_names_history.append([t["function"]["name"] for t in tools])
            return self

        def bind(self, **kwargs):
            return self

        async def ainvoke(self, messages, **kwargs):
            return self._responses.pop(0)

    stub = _DynamicStubModel()
    # Initially bind ONLY server.info + tools.discover (mcp.prometheus.query is omitted!)
    agent = ModelDrivenAgent(
        registry,
        stub,
        budget=AgentBudget(max_model_rounds=5, max_tool_calls=5),
        tool_names=frozenset({"server.info", "tools.discover"}),
    )
    assert "mcp__prometheus__query" not in stub.bound_names_history[0]

    result = await agent.run(
        task_id="task_dyn_1",
        tenant_id="t1",
        user_id="u1",
        prompt="查一下指标",
        allowed_tools={"server.info", "tools.discover", "mcp.prometheus.query"},
        allowed_target_ids={"srv_alpha"},
        host_target={"host": "remote", "serverId": "srv_alpha"},
    )
    assert result.status == "succeeded"
    assert len(prom_called) == 1
    assert "mcp__prometheus__query" in stub.bound_names_history[-1]


from pathlib import Path
import pytest
from langchain_core.messages import AIMessage

from yukinal_agent.audit import MemoryAuditSink
from yukinal_agent.model_agent import AgentBudget, ModelDrivenAgent
from yukinal_agent.rollback_plan import build_rollback_plan
from yukinal_agent.tools import ExecutionContext, ToolRegistry, ToolSpec
from yukinal_agent.tracing import TraceCollector


class _SimpleFakeModel:
    def __init__(self, responses: list[AIMessage]) -> None:
        self._responses = list(responses)

    def bind_tools(self, tools, **kwargs):
        return self

    def bind(self, **kwargs):
        return self

    async def ainvoke(self, messages, **kwargs):
        return self._responses.pop(0)


def test_trace_collector_otlp_export_redaction_and_waterfall(tmp_path: Path) -> None:
    tracer = TraceCollector(service_name="yukinal-test")
    with tracer.span("agent.run", kind="root", attributes={"token": "secret-tok-123"}):
        with tracer.span("llm.round.1", kind="llm", attributes={"input_tokens": 500, "cache_read_tokens": 400, "output_tokens": 50}):
            pass
        with tracer.span("tool.execute", kind="tool", attributes={"tool": "server.info"}) as tool_span:
            tool_span.set_error("timeout")

    otlp = tracer.to_otlp_json()
    spans = otlp["resourceSpans"][0]["scopeSpans"][0]["spans"]
    assert len(spans) == 3
    # Secret attribute must be redacted
    root_attrs = {a["key"]: a["value"]["stringValue"] for a in spans[0]["attributes"]}
    assert "secret-tok-123" not in str(root_attrs)

    summary = tracer.summary()
    assert summary["spanCount"] == 3
    assert summary["errorSpans"] == 1
    assert summary["cacheHitRate"] == 0.8

    waterfall = tracer.render_waterfall()
    assert "agent.run" in waterfall
    assert "ERR:timeout" in waterfall

    out = tmp_path / "trace.otlp.json"
    tracer.export_otlp(out)
    assert out.is_file()


@pytest.mark.asyncio
async def test_model_agent_emits_trace_spans() -> None:
    registry = ToolRegistry(MemoryAuditSink())

    async def info_handler(args: dict, ctx: ExecutionContext) -> dict:
        return {"ok": True}

    registry.register(
        ToolSpec(
            name="server.info",
            description="Inspect host",
            input_schema={
                "type": "object",
                "properties": {"target_id": {"type": "string"}},
                "required": ["target_id"],
                "additionalProperties": False,
            },
            risk_level="read",
            requires_approval=False,
            handler=info_handler,
        )
    )
    model = _SimpleFakeModel([
        AIMessage(
            content="",
            tool_calls=[{"id": "tc_1", "name": "server__info", "args": {"target_id": "srv_alpha"}}],
            usage_metadata={"input_tokens": 100, "output_tokens": 20, "total_tokens": 120},
        ),
        AIMessage(
            content="主机正常。",
            usage_metadata={"input_tokens": 180, "output_tokens": 15, "total_tokens": 195},
        ),
    ])
    tracer = TraceCollector()
    agent = ModelDrivenAgent(
        registry,
        model,
        budget=AgentBudget(max_model_rounds=4, max_tool_calls=4),
        trace_collector=tracer,
    )
    with tracer.span("agent.run", kind="root"):
        result = await agent.run(
            task_id="task_trace_1",
            tenant_id="tenant_1",
            user_id="user_1",
            prompt="检查 srv_alpha",
            allowed_tools={"server.info"},
            allowed_target_ids={"srv_alpha"},
            host_target={"host": "remote", "serverId": "srv_alpha"},
        )
    assert result.status == "succeeded"
    summary = tracer.summary()
    assert summary["spansByKind"].get("llm", 0) == 2
    assert summary["inputTokens"] > 0


def test_rollback_plan_covers_file_service_and_docker_mutations() -> None:
    file_plan = build_rollback_plan("filesystem.write", {"path": "/etc/nginx/nginx.conf"}, target_id="srv_1")
    assert file_plan.reversible is True
    assert any("/etc/nginx/nginx.conf" in step for step in file_plan.rollback_steps)

    svc_plan = build_rollback_plan("service.restart", {"service": "nginx"}, target_id="srv_1")
    assert svc_plan.reversible is True
    assert any("nginx" in step for step in svc_plan.verify_after_change)

    exec_plan = build_rollback_plan("server.exec", {"command": "rm -f /tmp/a"}, target_id="srv_1")
    assert exec_plan.reversible is False


from yukinal_agent.procedural_memory import extract_procedural_memory


def test_extract_procedural_memory_rejects_unverified_runs() -> None:
    # No successful tool evidence -> must return None (prevents hallucinated runbooks)
    candidate = extract_procedural_memory(
        prompt="排查 nginx 502",
        answer="重启了 nginx。",
        tool_results=[{"call_id": "c1", "tool": "server.logs", "status": "failed"}],
        server_id="srv_nginx01",
    )
    assert candidate is None


def test_extract_procedural_memory_redacts_secrets_and_detects_supersedes() -> None:
    candidate = extract_procedural_memory(
        prompt="排查 nginx 502 upstream timed out",
        answer="确认 error.log 报 upstream timed out，token=secret123 已脱敏，调整 proxy_read_timeout 恢复。",
        tool_results=[
            {"call_id": "c1", "tool": "server.logs", "status": "succeeded", "result": {"exitCode": 0}},
            {"call_id": "c2", "tool": "server.ports", "status": "succeeded", "result": {"exitCode": 0}},
        ],
        server_id="srv_nginx01",
        existing_memories=[
            {"id": "mem_old_502", "title": "[srv_nginx01] 排查 nginx 502 upstream timed out"},
        ],
    )
    assert candidate is not None
    assert candidate.scope == "server"
    assert candidate.supersedes == "mem_old_502"
    assert "secret123" not in candidate.content
    assert "server.logs" in candidate.content
    args = candidate.as_propose_arguments()
    assert args["supersedes"] == "mem_old_502"
    assert args["scope"] == "server"


@pytest.mark.asyncio
async def test_model_agent_emits_reasoning_content_as_agent_thinking() -> None:
    registry, _ = _make_registry()
    events: list[dict[str, Any]] = []
    model = _FakeModel([
        AIMessage(
            content="已确认 nginx 正常。",
            additional_kwargs={"reasoning_content": "先检查上游超时日志，再确认配置。"},
        )
    ])
    agent = ModelDrivenAgent(
        registry,
        model,
        budget=AgentBudget(max_model_rounds=3, max_tool_calls=3),
        event_sink=events.append,
    )
    res = await agent.run(
        task_id="task_think_1",
        tenant_id="tenant_1",
        user_id="user_1",
        prompt="检查状态",
        allowed_tools={"server.info"},
        allowed_target_ids={"srv_alpha"},
        host_target={"host": "remote", "serverId": "srv_alpha"},
    )
    assert res.status == "succeeded"
    thinking_events = [e for e in events if e.get("type") == "agent.thinking"]
    assert len(thinking_events) == 1
    assert "上游超时日志" in thinking_events[0]["textDelta"]
