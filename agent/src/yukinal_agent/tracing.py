"""Lightweight OpenTelemetry (OTLP)-compatible tracing for Yukinal Agent runs.

Captures hierarchical spans across the entire agent lifecycle (run -> model round,
tool execution, RAG search, goal review, subagent dispatch) with automatic secret
redaction, OTLP JSON export, and Markdown waterfall rendering for debugging and
interview/post-mortem analysis.
"""
from __future__ import annotations

import json
import os
import threading
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

from .audit import redact_audit

_OTLP_SPAN_KIND = {
    "internal": 1,
    "server": 2,
    "client": 3,
    "producer": 4,
    "consumer": 5,
}


_SAFE_NUMERIC_METRICS = frozenset({
    "input_tokens",
    "output_tokens",
    "cache_read_tokens",
    "cache_miss_tokens",
    "reasoning_tokens",
    "total_tokens",
})


def _sanitize_attr(key: str, value: Any) -> Any:
    if key in _SAFE_NUMERIC_METRICS and type(value) is int:
        return value
    return redact_audit({key: value})[key]


def _hex_id(bytes_len: int) -> str:
    return uuid.uuid4().hex[: bytes_len * 2]


@dataclass
class TraceSpan:
    trace_id: str
    span_id: str
    parent_span_id: str | None
    name: str
    kind: str
    start_ns: int
    end_ns: int | None = None
    status: str = "ok"
    error_code: str | None = None
    attributes: dict[str, Any] = field(default_factory=dict)

    @property
    def duration_ms(self) -> float:
        end = self.end_ns if self.end_ns is not None else time.time_ns()
        return round(max(0, end - self.start_ns) / 1_000_000.0, 3)

    def set_attribute(self, key: str, value: Any) -> None:
        k = str(key)
        self.attributes[k] = _sanitize_attr(k, value)

    def set_error(self, error_code: str) -> None:
        self.status = "error"
        self.error_code = str(redact_audit(str(error_code)))[:128]

    def to_otlp(self) -> dict[str, Any]:
        attrs = []
        for k, v in self.attributes.items():
            if isinstance(v, bool):
                val: dict[str, Any] = {"boolValue": v}
            elif isinstance(v, int):
                val = {"intValue": str(v)}
            elif isinstance(v, float):
                val = {"doubleValue": v}
            else:
                val = {"stringValue": str(v)}
            attrs.append({"key": k, "value": val})
        return {
            "traceId": self.trace_id,
            "spanId": self.span_id,
            "parentSpanId": self.parent_span_id or "",
            "name": self.name,
            "kind": _OTLP_SPAN_KIND.get(self.kind, 1),
            "startTimeUnixNano": str(self.start_ns),
            "endTimeUnixNano": str(self.end_ns or self.start_ns),
            "attributes": attrs,
            "status": {
                "code": 1 if self.status == "ok" else 2,
                **({"message": self.error_code} if self.error_code else {}),
            },
        }


class TraceCollector:
    """In-process hierarchical span collector with OTLP JSON export."""

    def __init__(self, *, trace_id: str | None = None, service_name: str = "yukinal-agent") -> None:
        raw = (trace_id or "").replace("-", "").lower()
        self.trace_id = raw[:32].ljust(32, "0") if len(raw) >= 16 and all(c in "0123456789abcdef" for c in raw[:32]) else _hex_id(16)
        self.service_name = service_name
        self.spans: list[TraceSpan] = []
        self._lock = threading.Lock()
        self._stack: ContextVar[tuple[str, ...]] = ContextVar(f"yukinal_trace_stack_{id(self)}", default=())

    @contextmanager
    def span(
        self,
        name: str,
        *,
        kind: str = "internal",
        parent_span_id: str | None = None,
        attributes: dict[str, Any] | None = None,
    ) -> Iterator[TraceSpan]:
        stack = self._stack.get()
        parent = parent_span_id if parent_span_id is not None else (stack[-1] if stack else None)
        redacted_attrs = {str(k): _sanitize_attr(str(k), v) for k, v in (attributes or {}).items()}
        entry = TraceSpan(
            trace_id=self.trace_id,
            span_id=_hex_id(8),
            parent_span_id=parent,
            name=name,
            kind=kind,
            start_ns=time.time_ns(),
            attributes=redacted_attrs,
        )
        with self._lock:
            self.spans.append(entry)
        token = self._stack.set((*stack, entry.span_id))
        try:
            yield entry
        except BaseException as exc:
            entry.set_error(type(exc).__name__)
            raise
        finally:
            entry.end_ns = time.time_ns()
            self._stack.reset(token)

    def to_otlp_json(self) -> dict[str, Any]:
        return {
            "resourceSpans": [
                {
                    "resource": {
                        "attributes": [
                            {"key": "service.name", "value": {"stringValue": self.service_name}},
                        ]
                    },
                    "scopeSpans": [
                        {
                            "scope": {"name": "yukinal_agent.tracing", "version": "1.0.0"},
                            "spans": [s.to_otlp() for s in self.spans],
                        }
                    ],
                }
            ]
        }

    def export_otlp(self, path: str | Path) -> None:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(self.to_otlp_json(), ensure_ascii=False, indent=2).encode("utf-8")
        flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(target, flags, 0o600)
        try:
            offset = 0
            while offset < len(payload):
                offset += os.write(fd, payload[offset:])
        finally:
            os.close(fd)

    def summary(self) -> dict[str, Any]:
        by_kind: dict[str, int] = {}
        errors = 0
        total_input = 0
        total_output = 0
        total_cache_read = 0
        with self._lock:
            spans = list(self.spans)
        for s in spans:
            by_kind[s.kind] = by_kind.get(s.kind, 0) + 1
            if s.status != "ok":
                errors += 1
            inp = s.attributes.get("input_tokens", 0)
            out = s.attributes.get("output_tokens", 0)
            cache = s.attributes.get("cache_read_tokens", 0)
            if type(inp) is int:
                total_input += inp
            if type(out) is int:
                total_output += out
            if type(cache) is int:
                total_cache_read += cache
        root_ms = spans[0].duration_ms if spans else 0.0
        cache_hit_rate = round(total_cache_read / total_input, 4) if total_input > 0 else 0.0
        return {
            "traceId": self.trace_id,
            "spanCount": len(self.spans),
            "spansByKind": by_kind,
            "errorSpans": errors,
            "totalDurationMs": root_ms,
            "inputTokens": total_input,
            "outputTokens": total_output,
            "cacheReadTokens": total_cache_read,
            "cacheHitRate": cache_hit_rate,
        }

    def render_waterfall(self) -> str:
        if not self.spans:
            return "(empty trace)"
        t0 = self.spans[0].start_ns
        depth_map: dict[str, int] = {}
        lines = [f"Trace `{self.trace_id}` ({len(self.spans)} spans):"]
        for s in self.spans:
            depth = (depth_map.get(s.parent_span_id, -1) + 1) if s.parent_span_id else 0
            depth_map[s.span_id] = depth
            offset_ms = round(max(0, s.start_ns - t0) / 1_000_000.0, 1)
            indent = "  " * depth
            status_tag = "OK" if s.status == "ok" else f"ERR:{s.error_code}"
            lines.append(f"{indent}- [{offset_ms:>7.1f}ms] `{s.name}` ({s.kind}) — {s.duration_ms:.1f}ms [{status_tag}]")
        return "\n".join(lines)
