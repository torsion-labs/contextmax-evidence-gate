"""Command-line interface v0.4 for contextmax-evidence-gate (pack, ask, audit, audit-diff, benchmark, mcp, studio)."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from contextmax_gate.audit import audit_document, audit_git_diff
from contextmax_gate.benchmark import run_benchmark
from contextmax_gate.html_report import (
    render_audit_html,
    render_benchmark_html,
    render_verdict_html,
)
from contextmax_gate.mcp_server import MCPServer
from contextmax_gate.packer import SAVANT_CONTEXT_LIMIT, pack_directory
from contextmax_gate.pipeline import ContextMaxAssistant
from contextmax_gate.savant_client import SubQSavantClient
from contextmax_gate.studio import serve_studio
from contextmax_gate.types import AuditReport, EvaluationCase


def _load_dotenv(env_path: Path = Path(".env")) -> None:
    """Load simple KEY=VALUE lines from local .env without overwriting existing env vars."""
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


def _load_cases(path: Path) -> tuple[EvaluationCase, ...]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return tuple(
        EvaluationCase(
            case_id=item["case_id"],
            question=item["question"],
            category=item.get("category", "general"),
            expects_answer=bool(item["expects_answer"]),
            expected_docs=tuple(item.get("expected_docs", ())),
            anchors=tuple(item.get("anchors", ())),
            expected_substrings=tuple(item.get("expected_substrings", ())),
            forbidden_substrings=tuple(item.get("forbidden_substrings", ())),
        )
        for item in raw
    )


def _write_json_receipt(path: Path | None, payload: dict[str, object]) -> None:
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"JSON     : {path}")


def _print_audit_report(report: AuditReport, html_path: Path | None, json_path: Path | None = None) -> None:
    kind_label = "PR Git Diff Audit" if report.audit_kind == "git_diff" else "Document Audit"
    print(
        f"{kind_label} ({report.draft_name} vs {report.corpus_docs:,} docs / {report.corpus_tokens:,} est. tok):"
    )
    print(
        f"  VERIFIED={report.verified_count} | CONTRADICTED={report.contradicted_count} | "
        f"UNSUPPORTED={report.unsupported_count} | GATE_OVERRIDES={report.gate_overrides_count} | "
        f"REPAIRS={report.repair_attempts}"
    )
    for clm in report.claims:
        tag = " [GATE OVERRIDE]" if clm.gate_override else ""
        print(f"\n[{clm.final_verdict}{tag}] {clm.claim_id}: {clm.statement}")
        print(f"  Reason: {clm.reason}")
        for cit in clm.verified_citations:
            print(f"  Cite  : [{cit.cite_label()}] \"{cit.exact_quote}\"")
    print(
        f"\nUsage: in={report.usage.prompt_tokens:,} (cached={report.usage.cached_tokens:,}) "
        f"out={report.usage.completion_tokens:,} cost=${report.usage.cost_usd:.6f} "
        f"latency={report.usage.latency_ms:.0f}ms"
    )
    if html_path:
        html_path.write_text(render_audit_html(report), encoding="utf-8")
        print(f"HTML : {html_path}")
    _write_json_receipt(
        json_path,
        {
            "kind": report.audit_kind,
            "target": report.draft_name,
            "model": report.model,
            "corpus_docs": report.corpus_docs,
            "corpus_estimated_tokens": report.corpus_tokens,
            "verified_count": report.verified_count,
            "contradicted_count": report.contradicted_count,
            "unsupported_count": report.unsupported_count,
            "gate_overrides_count": report.gate_overrides_count,
            "repairs": report.repair_attempts,
            "usage": report.usage.__dict__,
            "claims": [
                {
                    "id": clm.claim_id,
                    "verdict": clm.final_verdict,
                    "gate_override": clm.gate_override,
                    "text": clm.statement,
                    "reason": clm.reason,
                    "citations": [
                        {
                            "doc_id": cit.doc_id,
                            "label": cit.cite_label(),
                            "l1": cit.line_start,
                            "l2": cit.line_end,
                            "sha": cit.doc_sha256[:12],
                            "quote": cit.exact_quote,
                        }
                        for cit in clm.verified_citations
                    ],
                }
                for clm in report.claims
            ],
        },
    )


def main(argv: list[str] | None = None) -> int:
    _load_dotenv()
    parser = argparse.ArgumentParser(
        prog="contextmax-gate",
        description="Full-corpus 4M reasoning, PR diff & doc auditing with SubQ Savant + Deterministic Evidence Gate.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    pack_cmd = sub.add_parser("pack", help="Pack a directory and report 4M token budget + supersession graph.")
    pack_cmd.add_argument("corpus_dir", type=Path)

    ask_cmd = sub.add_parser("ask", help="Ask a question over a directory using Savant + Gate.")
    ask_cmd.add_argument("corpus_dir", type=Path)
    ask_cmd.add_argument("question", type=str)
    ask_cmd.add_argument("--anchor", action="append", default=[], help="Required anchor term.")
    ask_cmd.add_argument("--max-repairs", type=int, default=1, help="Max cache-hot self-repair passes.")
    ask_cmd.add_argument("--html", type=Path, default=None, help="Write self-contained HTML report.")
    ask_cmd.add_argument("--json-out", type=Path, default=None, help="Write structured JSON receipt.")

    audit_cmd = sub.add_parser("audit", help="Audit all claims in a draft document against a 4M corpus.")
    audit_cmd.add_argument("corpus_dir", type=Path)
    audit_cmd.add_argument("draft_file", type=Path)
    audit_cmd.add_argument("--max-repairs", type=int, default=1)
    audit_cmd.add_argument("--html", type=Path, default=None, help="Write self-contained HTML audit dashboard.")
    audit_cmd.add_argument("--json-out", type=Path, default=None, help="Write structured JSON receipt.")

    diff_cmd = sub.add_parser("audit-diff", help="Audit a unified git diff / Pull Request against a 4M corpus.")
    diff_cmd.add_argument("corpus_dir", type=Path)
    diff_cmd.add_argument("diff_file", type=Path)
    diff_cmd.add_argument("--max-repairs", type=int, default=1)
    diff_cmd.add_argument("--html", type=Path, default=None, help="Write self-contained HTML PR audit dashboard.")
    diff_cmd.add_argument("--json-out", type=Path, default=None, help="Write structured JSON receipt.")

    bench_cmd = sub.add_parser("benchmark", help="Run Okapi BM25 vs Vanilla Savant vs Savant+Gate benchmark.")
    bench_cmd.add_argument("corpus_dir", type=Path)
    bench_cmd.add_argument("cases_json", type=Path)
    bench_cmd.add_argument("--top-k", type=int, default=8)
    bench_cmd.add_argument("--max-repairs", type=int, default=1)
    bench_cmd.add_argument("--html", type=Path, default=None, help="Write self-contained HTML benchmark dashboard.")
    bench_cmd.add_argument("--json-out", type=Path, default=None, help="Write structured JSON receipt.")

    sub.add_parser("mcp", help="Run zero-dependency Model Context Protocol (MCP) server over stdio.")

    studio_cmd = sub.add_parser("studio", help="Launch localhost (127.0.0.1) interactive 4M Web Studio.")
    studio_cmd.add_argument("corpus_dir", type=Path)
    studio_cmd.add_argument("--port", type=int, default=8765)

    args = parser.parse_args(argv)

    if args.command == "pack":
        corpus = pack_directory(args.corpus_dir)
        pct = (corpus.estimated_tokens / SAVANT_CONTEXT_LIMIT) * 100.0
        print(f"Documents packed   : {len(corpus.documents):,}")
        print(f"Total characters   : {corpus.total_chars:,}")
        print(f"Estimated tokens   : {corpus.estimated_tokens:,} / {SAVANT_CONTEXT_LIMIT:,} ({pct:.2f}% of 4M window)")
        print(f"Supersession edges : {len(corpus.supersession_edges)}")
        for old, new in corpus.supersession_edges:
            print(f"  - {old} -> superseded by -> {new}")
        if corpus.skipped_files:
            print(f"Skipped files      : {len(corpus.skipped_files):,}")
        return 0

    if args.command == "ask":
        engine = SubQSavantClient()
        assistant = ContextMaxAssistant.from_directory(
            args.corpus_dir, engine=engine, max_repairs=args.max_repairs
        )
        verdict = assistant.ask(args.question, anchors=tuple(args.anchor))
        print(f"Status   : {verdict.status.value}")
        print(f"Answered : {verdict.answered} (repairs={verdict.repair_attempts})")
        print(f"Answer   : {verdict.answer}")
        if verdict.verified_citations:
            print("Verified Citations:")
            for c in verdict.verified_citations:
                print(f"  - [{c.cite_label()} | sha256:{c.doc_sha256[:10]}] \"{c.exact_quote}\"")
        if verdict.rejected_citations:
            print("Rejected Citations:")
            for c in verdict.rejected_citations:
                print(f"  - [{c.cite_label()}] {c.reason}")
        print(
            f"Usage    : in={verdict.usage.prompt_tokens:,} "
            f"(cached={verdict.usage.cached_tokens:,}) "
            f"out={verdict.usage.completion_tokens:,} "
            f"cost=${verdict.usage.cost_usd:.6f} "
            f"latency={verdict.usage.latency_ms:.0f}ms"
        )
        if args.html:
            args.html.write_text(
                render_verdict_html(verdict, args.question, assistant.corpus), encoding="utf-8"
            )
            print(f"HTML     : {args.html}")
        _write_json_receipt(
            args.json_out,
            {
                "kind": "ask",
                "question": args.question,
                "model": verdict.model,
                "corpus_docs": len(assistant.corpus.documents),
                "corpus_estimated_tokens": assistant.corpus.estimated_tokens,
                "status": verdict.status.value,
                "answered": verdict.answered,
                "answer": verdict.answer,
                "explanation": verdict.explanation,
                "repairs": verdict.repair_attempts,
                "usage": verdict.usage.__dict__,
                "citations": [
                    {
                        "doc_id": c.doc_id,
                        "label": c.cite_label(),
                        "l1": c.line_start,
                        "l2": c.line_end,
                        "sha": c.doc_sha256[:12],
                        "quote": c.exact_quote,
                    }
                    for c in verdict.verified_citations
                ],
            },
        )
        return 0 if verdict.answered else 2

    if args.command == "audit":
        corpus = pack_directory(args.corpus_dir)
        engine = SubQSavantClient()
        draft_text = args.draft_file.read_text(encoding="utf-8")
        report = audit_document(
            corpus,
            engine,
            draft_text=draft_text,
            draft_name=args.draft_file.name,
            max_repairs=args.max_repairs,
        )
        _print_audit_report(report, args.html, args.json_out)
        return 0

    if args.command == "audit-diff":
        corpus = pack_directory(args.corpus_dir)
        engine = SubQSavantClient()
        diff_text = args.diff_file.read_text(encoding="utf-8")
        report = audit_git_diff(
            corpus,
            engine,
            diff_text=diff_text,
            diff_name=args.diff_file.name,
            max_repairs=args.max_repairs,
        )
        _print_audit_report(report, args.html, args.json_out)
        return 0

    if args.command == "benchmark":
        corpus = pack_directory(args.corpus_dir)
        engine = SubQSavantClient()
        cases = _load_cases(args.cases_json)
        report = run_benchmark(
            corpus, engine, cases, top_k=args.top_k, max_repairs=args.max_repairs, progress=True
        )
        print(report.to_markdown())
        if args.html:
            args.html.write_text(render_benchmark_html(report, corpus), encoding="utf-8")
            print(f"\nHTML dashboard written to: {args.html}")
        _write_json_receipt(
            args.json_out,
            {
                "kind": "benchmark",
                "corpus_docs": len(corpus.documents),
                "corpus_estimated_tokens": corpus.estimated_tokens,
                "top_k": args.top_k,
                "max_repairs": args.max_repairs,
                "summary_by_mode": report.summary_by_mode(),
                "rows": [r.__dict__ for r in report.rows],
            },
        )
        return 0

    if args.command == "mcp":
        MCPServer().serve_stdio()
        return 0

    if args.command == "studio":
        serve_studio(args.corpus_dir, port=args.port)
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
