"""Episodic-to-procedural memory extraction for verified operations runs.

After a run succeeds with actual verified tool evidence, this module distills a
reusable, secret-redacted Runbook candidate that can be submitted to
``memory.propose`` (still gated by human approval — never auto-written).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence

from yukinal_knowledge.text_safety import clean_text

from .audit import redact_audit
from .goal_loop import successful_evidence


@dataclass(frozen=True)
class ProceduralMemoryCandidate:
    scope: str
    title: str
    content: str
    evidence_ids: tuple[str, ...]
    supersedes: str | None = None

    def as_propose_arguments(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "scope": self.scope,
            "visibility": "shared",
            "title": self.title,
            "content": self.content,
        }
        if self.supersedes:
            payload["supersedes"] = self.supersedes
        return payload


def _normalized_topic(text: str) -> set[str]:
    return {tok for tok in clean_text(text).casefold().split() if len(tok) >= 3}


def extract_procedural_memory(
    *,
    prompt: str,
    answer: str,
    tool_results: Sequence[dict[str, Any]],
    server_id: str | None = None,
    existing_memories: Sequence[dict[str, Any]] = (),
) -> ProceduralMemoryCandidate | None:
    """Distill a verified run into a reusable procedural memory candidate.

    Returns ``None`` if the run has no verified successful tool evidence or an
    empty answer, preventing unverified speculation from polluting memory.
    """
    verified_ids = sorted(successful_evidence(list(tool_results)))
    clean_answer = str(redact_audit(clean_text(answer or ""))).strip()
    clean_prompt = str(redact_audit(clean_text(prompt or ""))).strip()
    if not verified_ids or not clean_answer or not clean_prompt:
        return None

    used_tools = sorted({
        str(item.get("tool"))
        for item in tool_results
        if item.get("call_id") in verified_ids and isinstance(item.get("tool"), str)
    })
    if not used_tools:
        return None

    title_prefix = f"[{server_id}] " if server_id else ""
    raw_title = f"{title_prefix}{clean_prompt[:96]}".strip()
    title = raw_title[:120]

    content = (
        f"Symptom / Goal: {clean_prompt[:300]}\n"
        f"Verified Tools: {', '.join(used_tools)}\n"
        f"Evidence IDs: {', '.join(verified_ids[:8])}\n"
        f"Verified Resolution: {clean_answer[:1200]}"
    )

    # Detect duplicate/overlapping existing memory to mark `supersedes` cleanly.
    candidate_tokens = _normalized_topic(title)
    supersedes: str | None = None
    for mem in existing_memories:
        mem_title = str(mem.get("title") or "")
        mem_id = str(mem.get("id") or "")
        if not mem_id or not mem_title:
            continue
        existing_tokens = _normalized_topic(mem_title)
        if candidate_tokens and existing_tokens:
            overlap = len(candidate_tokens & existing_tokens) / max(1, min(len(candidate_tokens), len(existing_tokens)))
            if overlap >= 0.6:
                supersedes = mem_id
                break

    return ProceduralMemoryCandidate(
        scope="server" if server_id else "global",
        title=title,
        content=content,
        evidence_ids=tuple(verified_ids),
        supersedes=supersedes,
    )
