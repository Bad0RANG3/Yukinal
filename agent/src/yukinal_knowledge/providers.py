"""Pluggable embedding, reranking, and generation-groundedness evaluation providers.

The default zero-dependency path uses ``SignedFeatureHashEmbedder`` so desktop
users can index and search offline without an external model server. Teams with
an OpenAI-compatible embedding server (OpenAI, Ollama, vLLM, DashScope, etc.)
or a ``/v1/rerank`` cross-encoder endpoint (BGE-Reranker, Jina, Cohere) can
plug them in directly and benchmark them side-by-side against the offline
baseline using ``yukinal-knowledge eval``.
"""
from __future__ import annotations

import ipaddress
import json
import math
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Protocol, Sequence

_MAX_PROVIDER_RESPONSE_BYTES = 16 * 1024 * 1024


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> None:
        return None


_PROVIDER_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())


def _is_loopback_host(host: str) -> bool:
    lowered = host.strip().lower().strip("[]")
    if lowered == "localhost":
        return True
    try:
        return ipaddress.ip_address(lowered).is_loopback
    except ValueError:
        return False


def _validate_provider_endpoint(base_url: str, path: str) -> str:
    parsed = urllib.parse.urlsplit(base_url.strip())
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"} or not parsed.hostname:
        raise RuntimeError("provider base URL must be a valid HTTP or HTTPS URL")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise RuntimeError("provider base URL must not contain credentials, query strings, or fragments")
    host = parsed.hostname.strip().lower()
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        addr = None
    if addr is not None and (addr.is_link_local or addr.is_multicast or addr.is_unspecified):
        raise RuntimeError("provider base URL cannot target link-local, multicast, or unspecified addresses")
    if scheme == "http" and not _is_loopback_host(host):
        raise RuntimeError("provider base URL must use HTTPS for non-loopback hosts")
    return base_url.rstrip("/") + path


def _post_json_bounded(endpoint: str, payload: bytes, headers: dict[str, str], timeout_seconds: float, label: str) -> dict[str, Any]:
    req = urllib.request.Request(endpoint, data=payload, headers=headers, method="POST")
    try:
        with _PROVIDER_OPENER.open(req, timeout=timeout_seconds) as resp:
            raw = resp.read(_MAX_PROVIDER_RESPONSE_BYTES + 1)
    except (urllib.error.URLError, TimeoutError, OSError):
        raise RuntimeError(f"{label} request failed") from None
    if len(raw) > _MAX_PROVIDER_RESPONSE_BYTES:
        raise RuntimeError(f"{label} response exceeded size limit")
    try:
        body = json.loads(raw.decode("utf-8"))
    except ValueError:
        raise RuntimeError(f"{label} response was not valid JSON") from None
    if not isinstance(body, dict):
        raise RuntimeError(f"{label} response must be a JSON object")
    return body

from .engine import (
    EMBEDDING_VERSION,
    VECTOR_DIMENSIONS,
    SearchResult,
    decode_vector,
    feature_vector,
    normalize_text,
    query_token_weights,
    tokenize,
)

_NO_ANSWER_PATTERNS = re.compile(
    r"(?:知识库(?:中)?(?:没有|无|未找到)|未检索到|没有相关|无支持证据|"
    r"no supporting evidence|not found in (?:the )?knowledge base|insufficient evidence)",
    re.IGNORECASE,
)


class EmbeddingProvider(Protocol):
    """Protocol for dense or hashed text embedding providers."""

    @property
    def name(self) -> str: ...

    @property
    def dimensions(self) -> int: ...

    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


class RerankProvider(Protocol):
    """Protocol for second-stage rerankers operating over first-stage candidates."""

    @property
    def name(self) -> str: ...

    def rerank(
        self,
        query: str,
        results: Sequence[SearchResult],
        *,
        top_n: int,
    ) -> list[SearchResult]: ...


class SignedFeatureHashEmbedder:
    """Zero-dependency offline fallback embedder using signed feature hashing."""

    name = EMBEDDING_VERSION
    dimensions = VECTOR_DIMENSIONS

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [list(decode_vector(feature_vector(text))) for text in texts]


def _l2_normalize(vector: Sequence[float]) -> list[float]:
    norm = math.sqrt(sum(float(v) * float(v) for v in vector))
    if norm <= 0.0:
        return [0.0 for _ in vector]
    return [float(v) / norm for v in vector]


@dataclass(frozen=True)
class OpenAICompatibleEmbedder:
    """Dense embedding client for any OpenAI-compatible ``/v1/embeddings`` API."""

    base_url: str
    model: str
    api_key_env: str = "OPENAI_API_KEY"
    dimensions: int = 1024
    timeout_seconds: float = 30.0
    batch_size: int = 32

    @property
    def name(self) -> str:
        return f"openai-compatible:{self.model}"

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        endpoint = _validate_provider_endpoint(self.base_url, "/embeddings")
        api_key = os.environ.get(self.api_key_env, "")
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        vectors: list[list[float]] = []
        expected_dim: int | None = None
        for start in range(0, len(texts), max(1, self.batch_size)):
            batch = list(texts[start : start + max(1, self.batch_size)])
            payload = json.dumps({"model": self.model, "input": batch}).encode("utf-8")
            body = _post_json_bounded(endpoint, payload, headers, self.timeout_seconds, "embedding")
            raw_data = body.get("data")
            if not isinstance(raw_data, list) or len(raw_data) != len(batch):
                raise RuntimeError("embedding response count mismatch")
            by_index: dict[int, list[float]] = {}
            for item in raw_data:
                if not isinstance(item, dict):
                    raise RuntimeError("embedding response item must be an object")
                idx = item.get("index")
                if type(idx) is not int or not (0 <= idx < len(batch)) or idx in by_index:
                    raise RuntimeError("embedding response contained invalid or duplicate index")
                raw_vec = item.get("embedding")
                if not isinstance(raw_vec, list) or not raw_vec:
                    raise RuntimeError("embedding response missing vector")
                parsed_vec: list[float] = []
                for component in raw_vec:
                    if isinstance(component, bool) or not isinstance(component, (int, float)):
                        raise RuntimeError("embedding response contained non-numeric value")
                    fval = float(component)
                    if not math.isfinite(fval):
                        raise RuntimeError("embedding response contained non-finite value")
                    parsed_vec.append(fval)
                if expected_dim is None:
                    expected_dim = len(parsed_vec)
                elif len(parsed_vec) != expected_dim:
                    raise RuntimeError("embedding response vector dimension mismatch")
                by_index[idx] = _l2_normalize(parsed_vec)
            for idx in range(len(batch)):
                vectors.append(by_index[idx])
        return vectors


class HeuristicFacetReranker:
    """Deterministic second-stage reranker using structural, bigram, and facet density signals.

    Designed as an offline, zero-dependency second stage that can be benchmarked
    directly against a neural Cross-Encoder via ``APIReranker``.
    """

    name = "heuristic-facet-rerank-v1"

    def rerank(
        self,
        query: str,
        results: Sequence[SearchResult],
        *,
        top_n: int,
    ) -> list[SearchResult]:
        if top_n <= 0 or not results:
            return []
        q_weights = query_token_weights(query)
        q_tokens = tokenize(query)
        q_bigrams = {
            (q_tokens[i], q_tokens[i + 1])
            for i in range(len(q_tokens) - 1)
        } if len(q_tokens) >= 2 else set()
        total_w = sum(q_weights.values()) or 1.0

        rescored: list[SearchResult] = []
        for item in results:
            chunk_tokens = list(item.chunk.tokens)
            chunk_set = set(chunk_tokens)
            title_set = set(tokenize(item.chunk.title))
            section_set = set(tokenize(item.chunk.section))

            weighted_hit = sum(w for tok, w in q_weights.items() if tok in chunk_set) / total_w
            title_hit = sum(w for tok, w in q_weights.items() if tok in title_set) / total_w
            section_hit = sum(w for tok, w in q_weights.items() if tok in section_set) / total_w

            bigram_hit = 0.0
            if q_bigrams and len(chunk_tokens) >= 2:
                c_bigrams = {(chunk_tokens[i], chunk_tokens[i + 1]) for i in range(len(chunk_tokens) - 1)}
                bigram_hit = len(q_bigrams.intersection(c_bigrams)) / len(q_bigrams)

            # Blend first-stage RRF score with second-stage lexical/structural alignment.
            rerank_score = min(
                1.0,
                0.55 * item.score
                + 0.20 * weighted_hit
                + 0.12 * section_hit
                + 0.08 * title_hit
                + 0.05 * bigram_hit,
            )
            rescored.append(
                SearchResult(
                    chunk=item.chunk,
                    score=rerank_score,
                    lexical_score=item.lexical_score,
                    vector_score=item.vector_score,
                    coverage=item.coverage,
                    mode=f"{item.mode}+rerank",
                )
            )
        rescored.sort(
            key=lambda r: (
                -r.score,
                -r.coverage,
                -r.lexical_score,
                r.chunk.doc_id,
                r.chunk.ordinal,
            )
        )
        return rescored[:top_n]


@dataclass(frozen=True)
class APIReranker:
    """Cross-encoder reranker client for Jina / Cohere / BGE / SiliconFlow ``/v1/rerank`` APIs."""

    base_url: str
    model: str
    api_key_env: str = "RERANK_API_KEY"
    timeout_seconds: float = 30.0

    @property
    def name(self) -> str:
        return f"api-rerank:{self.model}"

    def rerank(
        self,
        query: str,
        results: Sequence[SearchResult],
        *,
        top_n: int,
    ) -> list[SearchResult]:
        if top_n <= 0 or not results:
            return []
        endpoint = _validate_provider_endpoint(self.base_url, "/rerank")
        api_key = os.environ.get(self.api_key_env, "")
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        documents = [f"{item.chunk.title} — {item.chunk.section}\n{item.chunk.text}" for item in results]
        payload = json.dumps(
            {"model": self.model, "query": query, "documents": documents, "top_n": min(top_n, len(results))}
        ).encode("utf-8")
        body = _post_json_bounded(endpoint, payload, headers, self.timeout_seconds, "rerank")

        raw_results = body.get("results", [])
        if not isinstance(raw_results, list):
            raise RuntimeError("rerank response results must be a list")
        reranked: list[SearchResult] = []
        seen_indices: set[int] = set()
        for entry in raw_results:
            if not isinstance(entry, dict):
                continue
            idx = entry.get("index")
            if type(idx) is not int or not (0 <= idx < len(results)) or idx in seen_indices:
                continue
            seen_indices.add(idx)
            orig = results[idx]
            raw_score = entry.get("relevance_score", entry.get("score", orig.score))
            if isinstance(raw_score, bool) or not isinstance(raw_score, (int, float)):
                score = 0.0
            else:
                score = float(raw_score)
                if not math.isfinite(score):
                    score = 0.0
            reranked.append(
                SearchResult(
                    chunk=orig.chunk,
                    score=max(0.0, min(1.0, score)),
                    lexical_score=orig.lexical_score,
                    vector_score=orig.vector_score,
                    coverage=orig.coverage,
                    mode=f"{orig.mode}+rerank",
                )
            )
        reranked.sort(key=lambda r: (-r.score, r.chunk.doc_id, r.chunk.ordinal))
        return reranked[:top_n]


def evaluate_groundedness(
    answer: str,
    retrieved: Sequence[SearchResult],
    *,
    key_facts: Sequence[str] = (),
    expect_no_answer: bool = False,
) -> dict[str, Any]:
    """Evaluate RAG answer groundedness, key-fact recall, citation precision, and abstention."""
    normalized_answer = normalize_text(answer).casefold()
    abstained = bool(_NO_ANSWER_PATTERNS.search(answer))

    if expect_no_answer:
        return {
            "expectNoAnswer": True,
            "abstained": abstained,
            "noAnswerAccuracy": 1.0 if abstained else 0.0,
            "keyFactRecall": None,
            "faithfulness": 1.0 if abstained else 0.0,
            "citationPrecision": None,
        }

    context_corpus = " ".join(
        normalize_text(f"{r.chunk.title} {r.chunk.section} {r.chunk.text}").casefold()
        for r in retrieved
    )
    matched_facts = [fact for fact in key_facts if normalize_text(fact).casefold() in normalized_answer]
    grounded_facts = [
        fact for fact in matched_facts if normalize_text(fact).casefold() in context_corpus
    ]
    key_fact_recall = (len(matched_facts) / len(key_facts)) if key_facts else 1.0
    faithfulness = (len(grounded_facts) / len(matched_facts)) if matched_facts else (0.0 if abstained else 1.0)

    cited_results = [
        r for r in retrieved
        if r.chunk.title and normalize_text(r.chunk.title).casefold() in normalized_answer
    ]
    if cited_results:
        if matched_facts:
            supporting = [
                r for r in cited_results
                if any(
                    normalize_text(fact).casefold() in normalize_text(f"{r.chunk.title} {r.chunk.section} {r.chunk.text}").casefold()
                    for fact in matched_facts
                )
            ]
            citation_precision = len(supporting) / len(cited_results)
        else:
            citation_precision = 1.0
    else:
        citation_precision = 0.0
    return {
        "expectNoAnswer": False,
        "abstained": abstained,
        "noAnswerAccuracy": None,
        "keyFactRecall": round(key_fact_recall, 4),
        "faithfulness": round(faithfulness, 4),
        "citationPrecision": round(citation_precision, 4),
        "matchedKeyFacts": matched_facts,
    }
