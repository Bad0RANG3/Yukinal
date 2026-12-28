"""Shared data contracts, budgets, and provider-boundary helpers for ModelDrivenAgent."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, TypedDict

from .response_policy import RESPONSE_STYLE
from .visual_output import VISUAL_OUTPUT_GUIDE, VISUAL_SELECTION_GUIDE

# Tools are dot-namespaced internally (`server.info`) but most OpenAI-compatible
# endpoints restrict function names to `[A-Za-z0-9_-]`. The provider boundary
# uses `__`, applied symmetrically so traces always show canonical registry names.
_PROVIDER_TOOL_NAME_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

_UI_DISPLAY_GUIDE = """For useful presentation, prefer ordinary Markdown. When it materially helps,
you may include a fenced `yukinal-ui` JSON block: {"version":1,"widgets":[...]}.
Widgets are display-only, never tool calls, actions, HTML or executable/external resources.
Supported objects (type is the literal name):
card: {type:"card",title,body,tone?}; tone is neutral (default), info, success, warning or error.
steps: {type:"steps",title,items:[{title,status,detail?}]}; status is pending, active, done or error.
metrics: {type:"metrics",title,items:[{label,value,unit?,trend?}]}; value is a string or finite number; trend is finite numbers.
progress: {type:"progress",title,value,max,detail?}; finite numbers, max>0 and 0<=value<=max.
details: {type:"details",title,body}.
Use valid JSON with quoted keys. At most 12 widgets, 20 steps/widget, 8 metrics/widget,
40 trend points/metric; title/label<=160 characters, body/detail<=8000, unit<=32,
metric string value<=120; keep the whole JSON within 64 KiB of text.
Use only actual known data; never invent progress, percentages, token usage or execution status.
Omit unavailable values and use Markdown to explain uncertainty. Do not force widgets into short replies.
"""

RENDERER_GUIDE = "\n\n".join((RESPONSE_STYLE, _UI_DISPLAY_GUIDE, VISUAL_SELECTION_GUIDE, VISUAL_OUTPUT_GUIDE))


class _InvalidModelResponse(ValueError):
    pass


class _StreamOutputExceeded(ValueError):
    pass


def _to_provider_tool_name(internal_name: str) -> str:
    provider_name = internal_name.replace(".", "__")
    if not _PROVIDER_TOOL_NAME_PATTERN.fullmatch(provider_name):
        raise ValueError(
            f"tool name {internal_name!r} cannot be represented at the provider boundary"
        )
    return provider_name


def _from_provider_tool_name(provider_name: str) -> str:
    if not isinstance(provider_name, str) or not _PROVIDER_TOOL_NAME_PATTERN.fullmatch(provider_name):
        raise ValueError("invalid provider tool name")
    return provider_name.replace("__", ".")


@dataclass(frozen=True)
class AgentBudget:
    max_tool_calls: int | None = None
    max_model_rounds: int | None = None
    max_total_seconds: float = 120.0
    max_tool_seconds: float = 30.0
    max_output_bytes: int = 1024 * 1024
    max_model_input_bytes: int = 1024 * 1024
    max_model_output_tokens: int = 2048
    max_parallel_tools: int = 3

    def __post_init__(self) -> None:
        if type(self.max_parallel_tools) is not int or not 1 <= self.max_parallel_tools <= 4:
            raise ValueError("max_parallel_tools must be between 1 and 4")
        if self.max_tool_calls is not None and (isinstance(self.max_tool_calls, bool) or not isinstance(self.max_tool_calls, int) or not 1 <= self.max_tool_calls <= 100):
            raise ValueError("max_tool_calls must be None or between 1 and 100")
        if self.max_model_rounds is not None and (isinstance(self.max_model_rounds, bool) or not isinstance(self.max_model_rounds, int) or not 1 <= self.max_model_rounds <= 128):
            raise ValueError("max_model_rounds must be None or between 1 and 128")
        if isinstance(self.max_total_seconds, bool) or not isinstance(self.max_total_seconds, (int, float)) or not 0.01 <= self.max_total_seconds <= 3600:
            raise ValueError("max_total_seconds must be between 0.01 and 3600")
        if isinstance(self.max_tool_seconds, bool) or not isinstance(self.max_tool_seconds, (int, float)) or not 0.01 <= self.max_tool_seconds <= 300:
            raise ValueError("max_tool_seconds must be between 0.01 and 300")
        if isinstance(self.max_output_bytes, bool) or not isinstance(self.max_output_bytes, int) or not 1 <= self.max_output_bytes <= 16 * 1024 * 1024:
            raise ValueError("max_output_bytes must be between 1 and 16777216")
        if isinstance(self.max_model_input_bytes, bool) or not isinstance(self.max_model_input_bytes, int) or not 1024 <= self.max_model_input_bytes <= 16 * 1024 * 1024:
            raise ValueError("max_model_input_bytes must be between 1024 and 16777216")
        if isinstance(self.max_model_output_tokens, bool) or not isinstance(self.max_model_output_tokens, int) or not 1 <= self.max_model_output_tokens <= 32768:
            raise ValueError("max_model_output_tokens must be between 1 and 32768")


@dataclass(frozen=True)
class ApprovalRequest:
    fingerprint: str
    tool_name: str
    target_id: str | None
    risk_level: str
    arguments: dict[str, Any]
    host_input: dict[str, Any] | None = None
    remote_evidence: bool = False
    expires_at_ms: int | None = None
    plan_binding: dict[str, Any] | None = None
    rollback_plan: dict[str, Any] | None = None


@dataclass(frozen=True)
class ModelAgentResult:
    task_id: str
    status: str
    answer: str
    tool_results: tuple[dict[str, Any], ...]
    approval_requests: tuple[ApprovalRequest, ...]
    tool_calls: int
    output_bytes: int
    error_code: str | None = None
    checkpoint_id: str | None = None


class _AgentState(TypedDict, total=False):
    token_usage: dict[str, Any]
    messages: list[Any]
    turn_start_index: int
    external_context_supplied: bool
    task_id: str
    tenant_id: str
    user_id: str
    allowed_tools: list[str]
    allowed_target_ids: list[str]
    approved_actions: dict[str, str]
    approval_expires_at_ms: int | None
    host_target: dict[str, Any]
    host_task_id: str
    plan_id: str
    plan_step_id: str
    evidence_ids: list[str]
    run_id: str
    trace_id: str
    checkpoint_binding: str
    budget_binding: dict[str, Any]
    calls: list[dict[str, Any]]
    call_index: int
    model_rounds: int
    tool_call_count: int
    output_bytes: int
    streamed_bytes: int
    answer: str
    tool_results: list[dict[str, Any]]
    approval_requests: list[dict[str, Any]]
    recovery_read_required: bool
    recovery_diagnosis_required: bool
    status: str
    error_code: str | None
    rejected_call_ids: list[str]
    rejection_codes: dict[str, str]
    counted_call_ids: list[str]
    goal_loop_enabled: bool
    goal_review_pending: bool
    goal_reviewed_calls: int
    goal_last_tool_count: int
    goal_stalls: int
    stage: str
    confirm_after_change: bool
    confirm_refusals: int
    call_repairs: int
    call_repair_pending: bool
