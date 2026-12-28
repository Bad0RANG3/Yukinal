"""Tests for pluggable RAG embedding/rerank providers, groundedness eval, and 60-question benchmark."""
from __future__ import annotations

import io
import json
from pathlib import Path
from unittest.mock import patch

from yukinal_knowledge.providers import (
    APIReranker,
    HeuristicFacetReranker,
    OpenAICompatibleEmbedder,
    SignedFeatureHashEmbedder,
    evaluate_groundedness,
)
from yukinal_knowledge.store import KnowledgeStore, SearchFilters, evaluate, read_questions


def test_signed_feature_hash_embedder_is_deterministic() -> None:
    embedder = SignedFeatureHashEmbedder()
    v1, v2 = embedder.embed(["nginx 502 upstream timed out", "nginx 502 upstream timed out"])
    assert len(v1) == embedder.dimensions == 768
    assert v1 == v2


def test_openai_compatible_embedder_normalizes_vectors() -> None:
    fake_body = json.dumps({
        "data": [
            {"index": 1, "embedding": [0.0, 3.0, 4.0]},
            {"index": 0, "embedding": [3.0, 4.0, 0.0]},
        ]
    }).encode("utf-8")

    class _FakeResp(io.BytesIO):
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False

    embedder = OpenAICompatibleEmbedder(base_url="http://127.0.0.1:11434/v1", model="bge-m3", dimensions=3)
    with patch("yukinal_knowledge.providers._PROVIDER_OPENER.open", return_value=_FakeResp(fake_body)):
        vecs = embedder.embed(["first", "second"])
    assert len(vecs) == 2
    assert abs(vecs[0][0] - 0.6) < 1e-6
    assert abs(vecs[0][1] - 0.8) < 1e-6
    assert abs(vecs[1][2] - 0.8) < 1e-6


def test_knowledge_store_60_question_eval_all_modes(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    corpus_dir = repo_root / "examples" / "rag" / "corpus"
    questions_path = repo_root / "examples" / "rag" / "eval" / "questions.jsonl"
    db_path = tmp_path / "knowledge.sqlite"

    with KnowledgeStore(db_path, create=True) as store:
        report = store.index(corpus_dir)
        assert report.indexed >= 20
        questions = read_questions(questions_path)
        assert len(questions) == 60

        result = evaluate(store, questions, modes=("lexical", "vector", "hybrid", "hybrid+rerank"), k=5)
        for mode in ("lexical", "vector", "hybrid", "hybrid+rerank"):
            mode_report = result["modes"][mode]
            assert mode_report["questions"] == 60
            assert mode_report["forbiddenLeakageCount"] == 0
            assert mode_report["recall"] >= 0.95
            assert mode_report["abstainRate"] >= 0.95

        # Also test APIReranker against real first-stage candidates with mocked HTTP response
        candidates = store.search("nginx 502 upstream timed out", mode="hybrid", limit=5)
        assert len(candidates) >= 1
        fake_rerank = json.dumps({
            "results": [{"index": 0, "relevance_score": 0.97}]
        }).encode("utf-8")

        class _FakeResp(io.BytesIO):
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False

        reranker = APIReranker(base_url="http://127.0.0.1:8080/v1", model="bge-reranker-v2-m3")
        with patch("yukinal_knowledge.providers._PROVIDER_OPENER.open", return_value=_FakeResp(fake_rerank)):
            reranked = store.search("nginx 502 upstream timed out", mode="hybrid", limit=3, reranker=reranker)
        assert len(reranked) == 1
        assert reranked[0].score == 0.97


def test_evaluate_groundedness_scores_faithfulness_and_abstention(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    db_path = tmp_path / "knowledge.sqlite"
    with KnowledgeStore(db_path, create=True) as store:
        store.index(repo_root / "examples" / "rag" / "corpus")
        hits = store.search(
            "nginx 502 upstream timed out proxy_read_timeout",
            mode="hybrid+rerank",
            limit=5,
            filters=SearchFilters(principal="public", environment="demo", server_id="srv_nginx01"),
        )

    good = evaluate_groundedness(
        f"根据 {hits[0].chunk.title}，当出现 upstream timed out 时应核对 proxy_read_timeout。",
        hits,
        key_facts=["upstream timed out", "proxy_read_timeout"],
    )
    assert good["keyFactRecall"] == 1.0
    assert good["faithfulness"] == 1.0
    assert good["citationPrecision"] == 1.0

    abstain = evaluate_groundedness(
        "知识库中没有相关支持证据。",
        [],
        key_facts=["pg_wal"],
        expect_no_answer=True,
    )
    assert abstain["noAnswerAccuracy"] == 1.0
    assert abstain["abstained"] is True


def test_knowledge_store_end_to_end_with_pluggable_dense_embedder(tmp_path: Path) -> None:
    """Verify KnowledgeStore.index() and search() use a pluggable EmbeddingProvider end-to-end."""

    class _SemanticStubEmbedder:
        name = "stub-dense-4d-v1"
        dimensions = 4

        def embed(self, texts):
            out = []
            for text in texts:
                low = text.casefold()
                if "gateway" in low or "反向代理崩溃" in low:
                    out.append([1.0, 0.0, 0.0, 0.0])
                elif "disk" in low or "磁盘" in low:
                    out.append([0.0, 1.0, 0.0, 0.0])
                else:
                    out.append([0.0, 0.0, 1.0, 0.0])
            return out

    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "proxy.md").write_text(
        '+++\ntitle = "Gateway Runbook"\nsource = "test"\nupdated_at = "2026-01-01"\nenvironment = "demo"\nserver_tags = ["global"]\nacl = ["public"]\n+++\n\n# Gateway Runbook\n\nCheck upstream gateway timeout.\n',
        encoding="utf-8",
    )
    (corpus / "disk.md").write_text(
        '+++\ntitle = "Disk Runbook"\nsource = "test"\nupdated_at = "2026-01-01"\nenvironment = "demo"\nserver_tags = ["global"]\nacl = ["public"]\n+++\n\n# Disk Runbook\n\nCheck disk usage.\n',
        encoding="utf-8",
    )

    db_path = tmp_path / "dense.sqlite"
    embedder = _SemanticStubEmbedder()
    with KnowledgeStore(db_path, create=True, embedder=embedder) as store:
        report = store.index(corpus)
        assert report.indexed == 2
        # Zero lexical overlap ("反向代理崩溃" never appears in proxy.md), matched purely by dense vector!
        hits = store.search("反向代理崩溃", mode="vector", limit=2)
        assert len(hits) == 1
        assert hits[0].chunk.doc_id == "proxy.md"
        assert hits[0].vector_score >= 0.99


def test_knowledge_cli_parses_embed_and_rerank_provider_flags() -> None:
    from yukinal_knowledge.cli import _build_embedder, _build_reranker, _parser

    parser = _parser()
    args = parser.parse_args([
        "search",
        "nginx 502",
        "--db",
        "kb.sqlite",
        "--embed-url",
        "http://127.0.0.1:11434/v1",
        "--embed-model",
        "bge-m3",
        "--rerank-url",
        "http://127.0.0.1:8080/v1",
        "--rerank-model",
        "bge-reranker-v2-m3",
    ])
    emb = _build_embedder(args)
    rr = _build_reranker(args)
    assert emb is not None and emb.name == "openai-compatible:bge-m3"
    assert rr is not None and rr.name == "api-rerank:bge-reranker-v2-m3"
