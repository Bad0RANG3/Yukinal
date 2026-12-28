"""Pure runtime helpers for ModelDrivenAgent: checkpoint matching, redaction, events, and errors."""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any

from langchain_core.messages import AIMessage, ToolMessage

from .agent_types import AgentBudget, ApprovalRequest, ModelAgentResult, _AgentState
from .command_effect import is_read_only_command
from .rollback_plan import build_rollback_plan
from .untrusted_output import untrusted_tool_content

def _effective_risk(spec: Any, calls: Any, call_id: Any) -> str:
    """The risk the *stage* should use for one executed call.

    The registry's declared risk stays authoritative for authorization: a
    `server.exec` call always needed its approval and always ran through the
    host's ticket. This only decides whether the run may claim it left
    `evidence`, so a chain of recognised pure readers is reported as a read
    instead of telling the operator the server changed.

    Any call this cannot positively classify keeps its declared risk.
    """
    declared = getattr(spec, "risk_level", "destructive")
    if declared == "read" or getattr(spec, "name", None) != "server.exec":
        return declared
    for call in calls if isinstance(calls, (list, tuple)) else ():
        if not isinstance(call, dict) or call.get("call_id") != call_id:
            continue
        arguments = call.get("arguments")
        if isinstance(arguments, dict) and is_read_only_command(arguments.get("command")):
            return "read"
        break
    return declared


def _budget_binding(budget: AgentBudget) -> dict[str, Any]:
    # A restored checkpoint may continue only under the same *declared* limits.
    # Inferred, per-turn values (`max_model_output_tokens`) are excluded on purpose:
    # they are derived from prompt text and routing markers, so identical turns can
    # carry different values between sends. Including them turned an ordinary resume
    # into `checkpoint_context_mismatch` and left the operator with a paused run that
    # could never be answered.
    binding = asdict(budget)
    binding.pop("max_model_output_tokens", None)
    return binding


def _checkpoint_matches(saved: _AgentState, initial: _AgentState, *, resume_key: str = "") -> bool:
    # These decide what the paused graph is allowed to do next, so a mismatch must
    # fail closed. `run_id` and `trace_id` are deliberately absent: they identify an
    # attempt, not an authorization, and a resumed attempt necessarily has new ones.
    binding_fields = (
        "tenant_id", "user_id", "allowed_tools", "allowed_target_ids",
        "host_target", "host_task_id", "checkpoint_binding",
        "budget_binding",
        "goal_loop_enabled",
    )
    if not resume_key:
        # Without a turn key the thread is located by the attempt, so `task_id` (also
        # derived from that attempt) is part of what must match. With a turn key the
        # thread is located by the turn and the durable task identity is already
        # covered by `checkpoint_binding`.
        binding_fields = ("task_id", *binding_fields)
    if any(saved.get(field) != initial.get(field) for field in binding_fields):
        return False
    saved_messages = list(saved.get("messages", []))
    initial_messages = list(initial.get("messages", []))
    if not saved_messages or not initial_messages:
        return False
    # Compare the *turn*, not the transcript.
    #
    # A resume re-projects the archived conversation into `history`, so the prefix
    # in front of this turn is rebuilt from the store on every attempt: a paused
    # turn reappears as a folded "historicalIncompleteTurn" record, retrieved
    # memories are re-ordered, compaction changes the summarised anchors. None of
    # that is authorization — every authorizing field was compared above — so a
    # whole-prefix equality check would reject exactly the resumes it exists to
    # allow (and did: a resumed pause used to fail with `checkpoint_context_mismatch`
    # whenever the previous attempt had been archived).
    #
    # What must still be identical is the frame this graph was started under: the
    # system prompt (persona + goal guide + renderer guide, which embeds the turn's
    # own request) and this turn's user message. The model never appends a
    # `HumanMessage`, so the last one in the saved state *is* the turn's prompt.
    saved_system, initial_system = saved_messages[0], initial_messages[0]
    if type(saved_system) is not type(initial_system) or saved_system.content != initial_system.content:
        return False
    initial_prompt = initial_messages[-1]
    saved_prompt = next(
        (message for message in reversed(saved_messages) if isinstance(message, HumanMessage)),
        None,
    )
    if saved_prompt is None:
        return False
    return type(saved_prompt) is type(initial_prompt) and saved_prompt.content == initial_prompt.content


def _failed_result(task_id: str, error_code: str, *, status: str = "failed") -> ModelAgentResult:
    return ModelAgentResult(task_id, status, "", (), (), 0, 0, error_code)


def _public_content_parts(content: Any) -> list[tuple[str, str]]:
    if isinstance(content, str):
        return [("agent.text", content)] if content else []
    if not isinstance(content, list):
        return []
    result: list[tuple[str, str]] = []
    for block in content:
        if isinstance(block, str):
            if block:
                result.append(("agent.text", block))
        elif isinstance(block, dict):
            kind = block.get("type")
            if kind in (None, "text", "output_text") and isinstance(block.get("text"), str):
                result.append(("agent.text", block["text"]))
            elif kind == "thinking" and isinstance(block.get("thinking"), str):
                result.append(("agent.thinking", block["thinking"]))
            elif kind == "reasoning":
                reasoning = block.get("reasoning")
                if isinstance(reasoning, str):
                    result.append(("agent.thinking", reasoning))
                # OpenAI exposes a public reasoning summary separately from its
                # encrypted/private reasoning state. Never inspect opaque fields.
                summary = block.get("summary")
                if isinstance(summary, list):
                    result.extend(("agent.thinking", item["text"]) for item in summary
                                  if isinstance(item, dict) and item.get("type") == "summary_text"
                                  and isinstance(item.get("text"), str))
    return result


def _message_text(content: Any) -> str:
    return "".join(value for event_type, value in _public_content_parts(content) if event_type == "agent.text")


def _redact_arguments(arguments: dict[str, Any]) -> dict[str, Any]:
    def visit(value: Any, depth: int = 0) -> Any:
        if depth > 16:
            return "[truncated]"
        if isinstance(value, dict):
            return {
                str(key): "[redacted]" if _is_sensitive_key(key) else visit(child, depth + 1)
                for key, child in value.items()
            }
        if isinstance(value, list):
            return [visit(child, depth + 1) for child in value]
        if isinstance(value, str):
            return _redact_sensitive_text(value)
        if value is None or isinstance(value, (int, float, bool)):
            return value
        return "[unsupported]"

    # The registry already bounds validated inputs. Approval review must retain
    # their full non-secret content, including command tails and batch items.
    # Short event summaries are a separate presentation path.
    return visit(arguments)


def _tool_event_base(
    request: dict[str, Any],
    state: _AgentState,
    spec: Any,
    call_id: str,
) -> dict[str, Any]:
    target = state.get("host_target")
    if not isinstance(target, dict):
        target = {"host": "local", "environment": "unknown"}
    risk = {"read": "read", "write": "medium", "destructive": "critical"}.get(
        getattr(spec, "risk_level", "destructive"), "critical"
    )
    allowed = request["name"] in state.get("allowed_tools", [])
    target_id = target.get("serverId") if target.get("host") == "remote" else None
    target_allowed = target_id is None or target_id in state.get("allowed_target_ids", [])
    if spec is None or not allowed or not target_allowed:
        decision = "deny"
    elif getattr(spec, "requires_approval", False):
        decision = "ask"
    elif getattr(spec, "target_required", False) and target_id is None:
        decision = "deny"
    else:
        decision = "auto"
    origin = getattr(spec, "origin", None) or {"kind": "builtin"}
    return {
        "runId": state.get("run_id", ""),
        "traceId": state.get("trace_id") or call_id,
        "stepId": call_id,
        "callId": call_id,
        "toolName": str(request.get("name", "unknown_tool"))[:256],
        "input": _redact_event_value(request.get("arguments", {})),
        "target": dict(target),
        "riskLevel": risk,
        "decision": decision,
        "origin": dict(origin),
    }


def _event_error_code(code: str) -> str:
    allowed = {
        "invalid_input", "plan_deviation", "denied_by_policy", "approval_rejected",
        "approval_timeout", "timeout", "cancelled", "not_found", "transport",
        "unsupported", "execution_failed", "internal",
    }
    if code in allowed:
        return code
    mapped = {
        "tool_not_allowed": "denied_by_policy",
        "target_required": "denied_by_policy",
        "target_not_allowed": "denied_by_policy",
        "risk_not_allowed": "denied_by_policy",
        "authorization_failed": "denied_by_policy",
        "approval_required": "denied_by_policy",
        "invalid_arguments": "invalid_input",
        "invalid_target": "invalid_input",
        "unknown_tool": "not_found",
        "tool_repetition_detected": "execution_failed",
        "execution_timeout": "timeout",
        "execution_cancelled": "cancelled",
        "host_unavailable": "transport",
        "host_tool_failed": "execution_failed",
    }
    return mapped.get(code, "internal")


def _request_digest(request: dict[str, Any]) -> str:
    # Purpose is explanatory metadata, not a change to the actual operation.
    arguments = {key: value for key, value in request["arguments"].items() if key != "purpose"}
    encoded = json.dumps([request["name"], arguments], sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _result_digest(value: Any) -> str:
    # Host timing changes on every read even when its evidence is unchanged.
    if isinstance(value, dict):
        value = {key: item for key, item in value.items() if key not in {"durationMs", "startedAt", "endedAt"}}
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _repeated_unchanged_call(request: dict[str, Any], results: list[dict[str, Any]]) -> bool:
    digest = _request_digest(request)
    # A denied call must not be re-proposed, not even with a new call id: the
    # decision was about this exact action, and asking again is how a rejection
    # turns into a prompt to reword it. Without this the model can loop on
    # approvals forever, one fresh approval card per attempt.
    if any(item.get("phase") == "approval_denied" and item.get("request_digest") == digest for item in results):
        return True
    if any(item.get("phase") == "outcome_unknown" and item.get("request_digest") == digest for item in results):
        return True
    if any(item.get("phase") == "failure_diagnosis" and item.get("request_digest") == digest for item in results):
        return True
    if results and results[-1].get("phase") == "repetition_guard" and results[-1].get("request_digest") == digest:
        return True
    return (len(results) >= 2
            and all(item.get("status") == "succeeded" and item.get("request_digest") == digest for item in results[-2:])
            and results[-1].get("result_digest") == results[-2].get("result_digest"))


def _tool_output_summary(value: Any) -> str:
    if (isinstance(value, dict) and value.get("state") == "completed"
            and isinstance(value.get("stdout"), str) and isinstance(value.get("stderr"), str)):
        # A byte-cut JSON envelope cannot be rendered as readable command
        # output. Bound the redacted fields first and keep the envelope valid.
        streams = {key: _redact_sensitive_text(value[key]) for key in ("stdout", "stderr")}
        width = 768
        while True:
            command = {key: item for key, item in value.items()
                       if key in {"state", "exitCode", "durationMs", "stdoutTruncated", "stderrTruncated"}}
            for key, raw in streams.items():
                clipped = len(raw) > width * 2
                command[key] = raw[:width] + "\n…[excerpt]…\n" + raw[-width:] if clipped and width else "" if clipped else raw
                command[key + "Truncated"] = bool(value.get(key + "Truncated")) or clipped
            encoded = json.dumps(command, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
            if _utf16_length(encoded) <= 4000:
                return encoded
            if width == 0:
                break
            width //= 2
    safe = _redact_event_value(value)
    try:
        encoded = json.dumps(safe, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError):
        return "Tool returned a result that could not be summarized"
    if _utf16_length(encoded) > 4000:
        return _truncate_utf16(encoded, 3988) + "…[truncated]"
    return encoded


def _completed_server_exec_failure(
    tool_name: str | None,
    error: ToolCallError,
    output_budget: int,
) -> tuple[dict[str, Any], str, int] | None:
    value = error.result
    if (
        tool_name != "server.exec"
        or error.code != "execution_failed"
        or not isinstance(value, dict)
        or value.get("state") != "completed"
        or isinstance(value.get("exitCode"), bool)
        or not isinstance(value.get("exitCode"), int)
        or not 1 <= value["exitCode"] <= 255
        or not isinstance(value.get("stdout"), str)
        or not isinstance(value.get("stderr"), str)
        or not isinstance(value.get("stdoutTruncated"), bool)
        or not isinstance(value.get("stderrTruncated"), bool)
        or isinstance(value.get("durationMs"), bool)
        or not isinstance(value.get("durationMs"), int)
        or value["durationMs"] < 0
        or set(value) != {
            "state", "exitCode", "stdout", "stderr", "stdoutTruncated", "stderrTruncated", "durationMs"
        }
    ):
        return None
    try:
        encoded = json.dumps(
            value, ensure_ascii=False, separators=(",", ":"), allow_nan=False
        )
        encoded_size = len(encoded.encode("utf-8"))
    except (TypeError, ValueError):
        return None
    if encoded_size > output_budget:
        return None
    return dict(value), encoded, encoded_size


def _redact_event_value(value: Any, depth: int = 0) -> Any:
    if depth > 16:
        return "[truncated]"
    if isinstance(value, dict):
        return {
            str(key): "[redacted]" if _is_sensitive_key(key) else _redact_event_value(child, depth + 1)
            for key, child in list(value.items())[:256]
        }
    if isinstance(value, (list, tuple)):
        return [_redact_event_value(child, depth + 1) for child in value[:100]]
    if isinstance(value, str):
        redacted = _redact_sensitive_text(value)
        return redacted if len(redacted) <= 2048 else redacted[:2048] + "…[truncated]"
    if value is None or isinstance(value, (int, float, bool)):
        return value
    return "[unsupported]"


_SENSITIVE_TEXT_PATTERNS = (
    re.compile(r"-----BEGIN(?: [A-Z0-9]+)? PRIVATE KEY-----[\s\S]*?-----END(?: [A-Z0-9]+)? PRIVATE KEY-----"),
    re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{8,}\b"),
    re.compile(r"\b(?:ghp|gho|ghu|ghs)_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{12,}\b"),
    re.compile(r"\b(?:Bearer|Basic)\s+[A-Za-z0-9._~+/=:-]{8,}\b", re.IGNORECASE),
    re.compile(r"([\"']?(?:[A-Za-z][A-Za-z0-9_-]*(?:key|token|secret|password|passwd|credential|passphrase)|key|token|secret|password|passwd|credential|passphrase|authorization|cookie)[\"']?\s*[:=]\s*)(?:\[[^\]]*\]|\"[^\"]*\"|'[^']*'|[^\s,;)}\]]+)", re.IGNORECASE),
    re.compile(r"\b([a-z][a-z0-9+.-]*://[^:\s/@]+:)[^@\s/]+(@)", re.IGNORECASE),
)
_SENSITIVE_KEY_PATTERN = re.compile(
    r"(?:api|access|auth|bearer|client|private|secret|session|service|signing)?(?:key|token|secret|password|passwd|credential|passphrase)|authorization|cookie",
    re.IGNORECASE,
)


def _is_sensitive_key(key: Any) -> bool:
    normalized = re.sub(r"[^a-z0-9]", "", str(key), flags=re.IGNORECASE)
    return _SENSITIVE_KEY_PATTERN.search(normalized) is not None


def _redact_sensitive_text(value: str) -> str:
    redacted = value
    for pattern in _SENSITIVE_TEXT_PATTERNS:
        redacted = pattern.sub(_replace_sensitive_text_match, redacted)
    return redacted


def _replace_sensitive_text_match(match: re.Match[str]) -> str:
    if not match.lastindex:
        return "[redacted]"
    suffix = match.group(2) if match.lastindex > 1 else ""
    return f"{match.group(1)}[redacted]{suffix or ''}"


def _utf16_length(value: str) -> int:
    return sum(2 if ord(character) > 0xFFFF else 1 for character in value)


def _truncate_utf16(value: str, max_units: int) -> str:
    if _utf16_length(value) <= max_units:
        return value
    result: list[str] = []
    units = 0
    for character in value:
        character_units = 2 if ord(character) > 0xFFFF else 1
        if units + character_units > max_units:
            break
        result.append(character)
        units += character_units
    return "".join(result)


def _elapsed_ms(started_at: str, ended_at: str) -> int:
    try:
        started = datetime.fromisoformat(started_at)
        ended = datetime.fromisoformat(ended_at)
        return max(0, round((ended - started).total_seconds() * 1000))
    except (TypeError, ValueError):
        return 0


def _duration_ms_since(started_at: str) -> int:
    try:
        return max(0, round((datetime.now(UTC) - datetime.fromisoformat(started_at)).total_seconds() * 1000))
    except (TypeError, ValueError):
        return 0


def _approval_wait_ms(started_at: str, execution_ms: int) -> int:
    """Time between the call event and execution start, excluding execution."""
    return max(0, _duration_ms_since(started_at) - max(0, execution_ms))


def _current_plan_binding(state: _AgentState) -> dict[str, Any] | None:
    """The plan step that is current *now*, in the shape the host binds tickets to.

    The binding captured when the run started goes stale the moment the model
    records its first plan or replans, so an action approval must describe the live
    step instead. Without it the host refuses to mint the one-shot ticket at all.
    """
    task_id = state.get("host_task_id")
    plan_id = state.get("plan_id")
    step_id = state.get("plan_step_id")
    if not (isinstance(task_id, str) and task_id):
        return None
    if not (isinstance(plan_id, str) and plan_id):
        return None
    if not (isinstance(step_id, str) and step_id):
        return None
    evidence = [item for item in state.get("evidence_ids", ()) if isinstance(item, str)]
    return {"taskId": task_id, "planId": plan_id, "planStepId": step_id, "evidenceIds": evidence}


def _decision_brief_published(state: _AgentState) -> bool:
    """True once this run recorded a decision brief the user has to answer.

    A brief is the product's approval surface for a plan: the operator selects an
    option and the host starts the continuation. When the completion reviewer then
    reports the goal as blocked *because* that choice is still pending, the run must
    finish as a normal pause instead of a failure — a failed run makes the task
    terminal, and a terminal task can no longer be resumed from the brief.
    """
    for item in state.get("tool_results", ()):
        if item.get("status") != "succeeded":
            continue
        if str(item.get("tool", "")).replace("__", ".") != "investigation.brief":
            continue
        value = item.get("result")
        brief = value.get("brief") if isinstance(value, dict) else None
        if isinstance(brief, dict) and isinstance(brief.get("id"), str) and brief["id"]:
            return True
    return False


def _approval_from_state(item: dict[str, Any]) -> ApprovalRequest:
    rb = item.get("rollback_plan")
    if rb is None:
        rb = build_rollback_plan(
            item["tool_name"],
            item["arguments"],
            target_id=item.get("target_id"),
        ).as_dict()
    return ApprovalRequest(
        fingerprint=item["fingerprint"],
        tool_name=item["tool_name"],
        target_id=item.get("target_id"),
        risk_level=item["risk_level"],
        arguments=item["arguments"],
        host_input=item.get("host_input"),
        remote_evidence=bool(item.get("remote_evidence", False)),
        expires_at_ms=item.get("expires_at_ms"),
        plan_binding=item.get("plan_binding"),
        rollback_plan=rb,
    )


def _model_error_code(error: Exception) -> str:
    name = type(error).__name__.lower()
    status = getattr(error, "status_code", None) or getattr(error, "http_status", None)
    if isinstance(error, (TimeoutError, asyncio.TimeoutError)) or "timeout" in name:
        return "model_timeout"
    if status in (401, 403) or "authentication" in name or "permission" in name:
        return "model_authentication_failed"
    if status == 429 or "ratelimit" in name or "rate_limit" in name:
        return "model_rate_limited"
    if isinstance(status, int) and status >= 500 or any(token in name for token in ("connection", "unavailable", "serviceunavailable")):
        return "model_unavailable"
    return "model_request_failed"


def _safe_tool_message(*, content, **kwargs):
    """Never append raw remote or error text to durable model messages."""
    return ToolMessage(content=untrusted_tool_content(content), **kwargs)
