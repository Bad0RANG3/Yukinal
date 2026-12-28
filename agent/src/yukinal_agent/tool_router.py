"""Dynamic tool routing (progressive disclosure) to prevent tool-schema bloat.

When an agent registers dozens of built-in operations tools alongside multiple
external MCP servers, binding every tool definition on every LLM round wastes
input tokens, hurts tool-selection precision, and crowds out conversation
context. This module partitions tools into semantic domains and selects a
minimal, task-relevant subset while measuring exact schema byte savings.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Iterable, Sequence

from .tools import ToolSpec

_CORE_TOOLS = frozenset({
    "server.info",
    "server.exec",
    "knowledge.search",
    "memory.search",
    "tools.discover",
})

_DOMAIN_RULES: tuple[tuple[str, tuple[str, ...], re.Pattern[str]], ...] = (
    (
        "filesystem",
        ("filesystem.", "file.", "sftp.", "ssh.disk_usage", "ssh.read_file", "ssh.write_file"),
        re.compile(
            r"文件|目录|磁盘|空间|inode|配置|路径|上传|下载|读取|写入|日志过大|"
            r"\b(?:file|dir|path|disk|inode|df|du|sftp|mount|config|nginx\.conf|etc/)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "services",
        ("systemd.", "service.", "server.services", "server.logs", "package."),
        re.compile(
            r"服务|进程|重启|启动|失败|日志|报错|502|503|504|nginx|apache|httpd|systemd|journal|包|安装|"
            r"\b(?:service|systemd|systemctl|journalctl|unit|daemon|restart|reload|log|package|apt|yum|dnf)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "docker",
        ("docker.", "container."),
        re.compile(
            r"容器|镜像|overlay2|oom|137|"
            r"\b(?:docker|container|compose|image|volume|cgroup|oomkilled)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "network",
        ("network.", "server.ports", "ssh.network"),
        re.compile(
            r"网络|端口|监听|防火墙|超时|连接|域名|解析|证书|tls|ssl|dns|路由|重传|"
            r"\b(?:port|socket|ss|tcp|udp|dns|resolv|firewall|nft|iptables|tls|ssl|cert|curl|http|502|504)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "memory",
        ("memory.",),
        re.compile(r"记忆|记住|偏好|历史记录|\b(?:memory|remember|preference|note)\b", re.IGNORECASE),
    ),
    (
        "subagents",
        ("subagents.",),
        re.compile(
            r"并行|同时|多台|批量|后台任务|子任务|\b(?:parallel|subagent|batch|multi-server|background)\b",
            re.IGNORECASE,
        ),
    ),
)


@dataclass(frozen=True)
class ToolRoutingDecision:
    selected: tuple[ToolSpec, ...]
    omitted: tuple[str, ...]
    matched_domains: tuple[str, ...]
    full_schema_bytes: int
    routed_schema_bytes: int

    @property
    def saved_bytes(self) -> int:
        return max(0, self.full_schema_bytes - self.routed_schema_bytes)

    @property
    def saved_ratio(self) -> float:
        if self.full_schema_bytes <= 0:
            return 0.0
        return round(self.saved_bytes / self.full_schema_bytes, 4)


def _schema_bytes(specs: Sequence[ToolSpec]) -> int:
    definitions = [
        {
            "type": "function",
            "function": {
                "name": spec.name.replace(".", "__"),
                "description": spec.description[:2000],
                "parameters": spec.input_schema,
            },
        }
        for spec in specs
    ]
    return len(json.dumps(definitions, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def tool_domain(spec: ToolSpec) -> str:
    if spec.origin and spec.origin.get("kind") == "mcp":
        server = spec.origin.get("serverId") or spec.origin.get("server") or spec.name.split(".", 1)[0]
        return f"mcp:{server}"
    if spec.name in _CORE_TOOLS:
        return "core"
    for domain, prefixes, _ in _DOMAIN_RULES:
        if any(spec.name == p or spec.name.startswith(p) for p in prefixes):
            return domain
    return "general"


def route_tools(
    specs: Sequence[ToolSpec],
    prompt: str,
    *,
    mode: str = "goal",
    always_include: Iterable[str] = (),
    min_tools: int = 3,
) -> ToolRoutingDecision:
    """Select a bounded, intent-relevant subset of tools for the current prompt.

    - Core inspection tools and any explicitly referenced tool or MCP server are
      always included.
    - In ``readonly`` or ``plan`` mode, mutating (``write`` / ``destructive``)
      tools are excluded from the bound tool definitions so the model does not
      waste rounds proposing disallowed actions.
    - If no domain matches (e.g., an ambiguous prompt), falls back to core +
      read-only general tools so the model can still inspect the host.
    """
    full_bytes = _schema_bytes(specs)
    lowered = prompt.casefold()
    pinned = set(always_include)

    matched_domains: list[str] = []
    for domain, _, pattern in _DOMAIN_RULES:
        if pattern.search(prompt):
            matched_domains.append(domain)

    # Detect explicit MCP server mentions
    mcp_servers: set[str] = set()
    for spec in specs:
        dom = tool_domain(spec)
        if dom.startswith("mcp:"):
            server_name = dom.split(":", 1)[1]
            if server_name.casefold() in lowered or spec.name.casefold() in lowered:
                mcp_servers.add(dom)
                if dom not in matched_domains:
                    matched_domains.append(dom)

    selected: list[ToolSpec] = []
    selected_names: set[str] = set()
    read_only_mode = mode in {"readonly", "plan"}

    for spec in specs:
        if read_only_mode and spec.risk_level != "read":
            continue
        dom = tool_domain(spec)
        include = (
            spec.name in _CORE_TOOLS
            or spec.name in pinned
            or spec.name.casefold() in lowered
            or dom in matched_domains
            or dom in mcp_servers
        )
        if include:
            selected.append(spec)
            selected_names.add(spec.name)

    # Fallback: if prompt is generic and selected too few tools, add read-only tools.
    if len(selected) < min_tools:
        for spec in specs:
            if spec.name in selected_names:
                continue
            if read_only_mode and spec.risk_level != "read":
                continue
            if spec.risk_level == "read":
                selected.append(spec)
                selected_names.add(spec.name)
            if len(selected) >= min_tools:
                break

    omitted = tuple(spec.name for spec in specs if spec.name not in selected_names)
    routed_bytes = _schema_bytes(selected)
    return ToolRoutingDecision(
        selected=tuple(selected),
        omitted=omitted,
        matched_domains=tuple(matched_domains),
        full_schema_bytes=full_bytes,
        routed_schema_bytes=routed_bytes,
    )


def register_tool_discovery(registry: Any) -> bool:
    """Register the read-only ``tools.discover`` progressive-disclosure tool once.

    When dynamic tool routing trims the initial bound tool schema, the model can
    query ``tools.discover`` by keyword or domain to inspect any omitted tools
    without paying the full schema token cost on every turn.
    """
    from .tools import ExecutionContext, ToolSpec

    if registry.get("tools.discover") is not None:
        return False

    async def _discover(arguments: dict[str, Any], context: ExecutionContext) -> dict[str, Any]:
        query = str(arguments.get("query") or "").strip().casefold()
        domain_filter = str(arguments.get("domain") or "").strip().casefold()
        matches: list[dict[str, Any]] = []
        for spec in registry.list():
            if spec.name not in context.allowed_tools:
                continue
            dom = tool_domain(spec)
            if domain_filter and dom.casefold() != domain_filter:
                continue
            haystack = f"{spec.name} {dom} {spec.description}".casefold()
            if not query or any(part in haystack for part in query.split()):
                matches.append({
                    "name": spec.name,
                    "domain": dom,
                    "riskLevel": spec.risk_level,
                    "requiresApproval": spec.requires_approval,
                    "description": spec.description[:240],
                })
        return {"tools": matches[:24], "totalMatched": len(matches)}

    registry.register(
        ToolSpec(
            name="tools.discover",
            description="Search available tools by keyword or domain when a needed tool is not in the active subset.",
            input_schema={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "maxLength": 200},
                    "domain": {"type": "string", "maxLength": 64},
                },
                "additionalProperties": False,
            },
            risk_level="read",
            requires_approval=False,
            target_id_argument=None,
            handler=_discover,
            origin={"kind": "builtin"},
            parallel_safe=True,
        )
    )
    return True
