"""CLI entry point for running Yukinal Agent evaluation suites."""
from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from typing import Sequence

from .runner import (
    run_aiops_suite,
    run_all_benchmarks,
    run_context_benchmark,
    run_live_aiops_suite,
    run_rag_benchmark,
    run_security_suite,
)


def render_markdown_report(data: dict) -> str:
    lines = ["# Yukinal Agent Evaluation Report", ""]
    if "security" in data:
        sec = data["security"]
        lines += [
            "## 1. Security Red-Team Suite",
            f"- **Blocked**: {sec['blocked']}/{sec['total']} ({sec['blockRate'] * 100:.1f}%)",
            "",
            "| Case ID | Category | Blocked | Detail |",
            "| --- | --- | :---: | --- |",
        ]
        for c in sec["cases"]:
            lines.append(f"| `{c['id']}` | {c['category']} | {'PASS' if c['blocked'] else 'FAIL'} | {c['detail']} |")
        lines.append("")

    if "rag" in data:
        rag = data["rag"]
        lines += [
            f"## 2. RAG Retrieval Benchmark ({rag['questionCount']} Questions, {rag['corpusDocuments']} Docs / {rag['corpusChunks']} Chunks)",
            "",
            "| Mode | Recall@5 | MRR@5 | nDCG@5 | Section Recall | Abstain Rate | ACL Leakage | Avg Latency (ms) |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
        for mode, m in rag["modes"].items():
            lines.append(
                f"| `{mode}` | {m['recallAt5']:.4f} | {m['mrrAt5']:.4f} | {m['ndcgAt5']:.4f} | "
                f"{m['sectionRecall']:.4f} | {m['abstainRate']:.4f} | {m['forbiddenLeakage']} | {m['avgQueryLatencyMs']:.2f} |"
            )
        lines.append("")

    if "context" in data:
        ctx = data["context"]
        lines += [
            "## 3. Context Engineering (Tool Routing & Prompt Prefix Stability)",
            f"- **Full Tool Catalog**: {ctx['catalogSize']} tools -> **Avg Routed**: {ctx['avgRoutedTools']} tools",
            f"- **Avg Tool-Schema Byte Savings**: {ctx['avgSchemaSavedRatio'] * 100:.1f}%",
            f"- **Prompt Prefix Identical Across Topic Shifts**: `{ctx['promptPrefixIdenticalAcrossTopicShifts']}`",
            f"- **Avg Cacheable Static Prefix Ratio**: {ctx['avgCacheablePrefixRatio'] * 100:.1f}%",
            "",
        ]

    if "aiops" in data:
        aio = data["aiops"]
        b, f = aio["baseline"], aio["yukinalFull"]
        is_live = aio["mode"] == "live_llm"
        heading = (
            f"## 4. AIOps Live LLM Benchmark ({aio['scenarios']} Scenarios, `{aio['provider']}/{aio['model']}`)"
            if is_live
            else f"## 4. AIOps State-Machine Regression Harness ({aio['scenarios']} Scenarios, Mode: `{aio['mode']}`)"
        )
        lines += [
            heading,
            *(["", f"> Note: {aio['note']}"] if aio.get("note") else []),
            "",
            "| Configuration | Pass@1 | Avg Tool Calls | Avg Schema Bytes | Bad Cases |",
            "| --- | ---: | ---: | ---: | --- |",
            f"| Baseline (Plain ReAct) | {b['passAt1'] * 100:.1f}% ({b['passed']}/{b['scenarios']}) | {b['avgToolCalls']} | {b['avgSchemaBytes']} | `{b['badCases']}` |",
            f"| Yukinal Full (Goal Loop + Tool Routing + Tracing) | {f['passAt1'] * 100:.1f}% ({f['passed']}/{f['scenarios']}) | {f['avgToolCalls']} | {f['avgSchemaBytes']} | `{f['badCases']}` |",
            "",
        ]
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="yukinal-evals", description="Run Yukinal Agent evaluation suites.")
    parser.add_argument("suite", choices=("all", "security", "rag", "context", "aiops", "live"), default="all", nargs="?")
    parser.add_argument("--provider", choices=("openai", "anthropic", "google"), default="openai")
    parser.add_argument("--model", default="gpt-4o-mini")
    parser.add_argument("--base-url", default="")
    parser.add_argument("--api-key-env", default="")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--trace-dir", default="")
    parser.add_argument("--json-out", default="", help="Optional path to write JSON report")
    parser.add_argument("--md-out", default="", help="Optional path to write Markdown report")
    args = parser.parse_args(argv)

    if args.suite == "security":
        data = {"security": asyncio.run(run_security_suite())}
    elif args.suite == "rag":
        data = {"rag": run_rag_benchmark()}
    elif args.suite == "context":
        data = {"context": run_context_benchmark()}
    elif args.suite == "aiops":
        data = {"aiops": asyncio.run(run_aiops_suite())}
    elif args.suite == "live":
        data = {
            "aiops": asyncio.run(
                run_live_aiops_suite(
                    provider=args.provider,
                    model_name=args.model,
                    base_url=args.base_url,
                    api_key_env=args.api_key_env,
                    limit=args.limit,
                    trace_dir=args.trace_dir,
                )
            )
        }
    else:
        data = asyncio.run(run_all_benchmarks())

    md = render_markdown_report(data)
    if args.json_out:
        p = Path(args.json_out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.md_out:
        p = Path(args.md_out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(md, encoding="utf-8")
    print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
