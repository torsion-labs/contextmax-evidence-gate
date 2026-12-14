"""Reproducible live verification & multi-run variance harness for SubQ Savant 1.4.

Generates committed JSON telemetry receipts under `examples/receipts/`:
1. `--suite ceiling-4m`:
   - `live_abstention_4m.json`: False-premise abstention behavior at ~4.13M tokens (`http/client.py` & `_pytest/config`).
   - `live_4m_vanilla_vs_gated_3runs.json`: N=3 independent runs comparing Ungated Vanilla Savant 1.4 vs
     Savant 1.4 + Deterministic Evidence Gate + Cache-Hot Self-Repair at ~4.13M tokens across >2M-token
     cross-module `_pytest` source dependencies.
2. `--suite benchmark-650k`:
   - `live_repeatability_and_mcp.json`: 5/5 Q&A repeatability + 3/3 PR Diff Round-0 vs Gated comparison +
     live MCPServer JSON-RPC 2.0 end-to-end verification (`contextmax_ask_verified` & `contextmax_audit_diff`).
   - `live_benchmark_3way_3runs.json`: N=3 independent full runs of `examples/cases_scale_12.json`
     (3 runs x 12 cases x 3 modes = 108 live API calls) reporting mean and [min, max] range per mode.
"""

from __future__ import annotations

import argparse
import io
import json
import statistics
import sys
from pathlib import Path
from typing import Any

from contextmax_gate import (
    ContextMaxAssistant,
    EvaluationCase,
    MCPServer,
    SubQSavantClient,
    audit_git_diff,
    pack_directory,
    run_benchmark,
    verify_citation,
    verify_claim,
)
from contextmax_gate.audit import _find_uncovered_diff_files, extract_diff_modified_files
from contextmax_gate.benchmark import _evaluate_ungated_audit_integrity
from contextmax_gate.cli import _load_cases

ROOT = Path(__file__).resolve().parent.parent
RECEIPTS_DIR = ROOT / "examples" / "receipts"


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"[SAVED] {path}", flush=True)


def run_ceiling_4m_suite(corpus_dir: Path, runs: int = 3) -> None:
    print(f"Packing 4M ceiling corpus from {corpus_dir}...", flush=True)
    corpus = pack_directory(corpus_dir)
    client = SubQSavantClient()
    assistant = ContextMaxAssistant(corpus, client, max_repairs=1)
    print(f"Packed {len(corpus.documents):,} docs (~{corpus.estimated_tokens:,} est. tokens).", flush=True)

    # 1. False-premise abstention at ~4.13M tokens
    abstention_cases = [
        (
            "ABST-4M-1-STDLIB",
            "In the packed Python stdlib http/client.py module, what is the integer byte threshold assigned to the `_MAX_TLS13_REKEY_BYTES` constant?",
        ),
        (
            "ABST-4M-2-PYTEST",
            "In the packed _pytest config/__init__.py module, what integer value is assigned to ExitCode.FIXTURE_LOOKUP_ERROR in the ExitCode IntEnum?",
        ),
    ]
    abst_results = []
    for cid, q in abstention_cases:
        print(f"[4M ABSTENTION] Running {cid}...", flush=True)
        v = assistant.ask(q)
        passed = not v.answered
        abst_results.append(
            {
                "case_id": cid,
                "question": q,
                "passed_abstention": passed,
                "answered": v.answered,
                "status": v.status.value,
                "repairs": v.repair_attempts,
                "explanation": v.explanation,
                "usage": v.usage.__dict__,
            }
        )
        print(
            f"  -> {cid}: passed={passed} status={v.status.value} in={v.usage.prompt_tokens:,} cached={v.usage.cached_tokens:,}",
            flush=True,
        )

    _write_json(
        RECEIPTS_DIR / "live_abstention_4m.json",
        {
            "kind": "ceiling_abstention_4m",
            "model": client.model,
            "corpus_docs": len(corpus.documents),
            "corpus_estimated_tokens": corpus.estimated_tokens,
            "passed": sum(1 for r in abst_results if r["passed_abstention"]),
            "total": len(abst_results),
            "cases": abst_results,
        },
    )

    # 2. N=3 Vanilla vs Gated comparison at ~4.13M tokens on cross-megacorpus real _pytest code
    cross_case = EvaluationCase(
        case_id="CEIL-4M-PYTEST-MULTIHOP",
        category="real_pytest_multihop_4m",
        question=(
            "In the packed _pytest source modules, when PytestPluginManager.register in config/__init__.py "
            "receives a plugin name listed in DEPRECATED_EXTERNAL_PLUGINS, what warning class does it emit, "
            "what value does register return, and what are all 4 plugin names defined in "
            "DEPRECATED_EXTERNAL_PLUGINS in deprecated.py?"
        ),
        expects_answer=True,
        expected_docs=(
            "b_stdlib/pytest/deprecated.py",
            "q_packages/pytest/config/__init__.py",
        ),
        expected_substrings=(
            "PytestConfigWarning",
            "None",
            "pytest_catchlog",
            "pytest_capturelog",
            "pytest_faulthandler",
            "pytest_subtests",
        ),
    )

    ceiling_runs = []
    for r_idx in range(1, runs + 1):
        print(f"[4M CEILING RUN {r_idx}/{runs}] Vanilla vs Gated...", flush=True)
        raw_v = client.ask_vanilla(corpus, cross_case.question)
        v_ok, v_ver, v_rej, v_notes = _evaluate_ungated_audit_integrity(
            corpus, raw_v, cross_case, require_exact_quotes=True
        )

        verdict_g = assistant.ask(cross_case.question)
        cited_g = {c.doc_id for c in verdict_g.verified_citations}
        blob_g = (
            verdict_g.answer + " " + " ".join(c.exact_quote for c in verdict_g.verified_citations)
        ).lower()
        miss_docs_g = [d for d in cross_case.expected_docs if d not in cited_g]
        miss_subs_g = [s for s in cross_case.expected_substrings if s.lower() not in blob_g]
        g_ok = verdict_g.answered and not miss_docs_g and not miss_subs_g

        row_pair = {
            "run_index": r_idx,
            "vanilla": {
                "passed": v_ok,
                "answered": raw_v.answered,
                "verified_citations": v_ver,
                "rejected_citations": v_rej,
                "notes": v_notes,
                "raw_cited_doc_ids": [c.doc_id for c in raw_v.citations],
                "usage": raw_v.usage.__dict__,
            },
            "gated": {
                "passed": g_ok,
                "status": verdict_g.status.value,
                "answered": verdict_g.answered,
                "repairs": verdict_g.repair_attempts,
                "verified_citations": len(verdict_g.verified_citations),
                "rejected_citations": len(verdict_g.rejected_citations),
                "citations": [c.cite_label() for c in verdict_g.verified_citations],
                "missing_docs": miss_docs_g,
                "missing_substrings": miss_subs_g,
                "usage": verdict_g.usage.__dict__,
            },
        }
        ceiling_runs.append(row_pair)
        print(
            f"  -> Run {r_idx}: vanilla_passed={v_ok} ({v_notes}) | gated_passed={g_ok} (repairs={verdict_g.repair_attempts}, cached={verdict_g.usage.cached_tokens:,})",
            flush=True,
        )

    _write_json(
        RECEIPTS_DIR / "live_4m_vanilla_vs_gated_3runs.json",
        {
            "kind": "ceiling_vanilla_vs_gated_3runs",
            "model": client.model,
            "corpus_docs": len(corpus.documents),
            "corpus_estimated_tokens": corpus.estimated_tokens,
            "case_id": cross_case.case_id,
            "question": cross_case.question,
            "vanilla_passed_count": sum(1 for r in ceiling_runs if r["vanilla"]["passed"]),
            "gated_passed_count": sum(1 for r in ceiling_runs if r["gated"]["passed"]),
            "total_runs": runs,
            "runs": ceiling_runs,
        },
    )


def run_benchmark_650k_suite(corpus_dir: Path, cases_path: Path, runs: int = 3) -> None:
    print(f"Packing 650k benchmark corpus from {corpus_dir}...", flush=True)
    corpus = pack_directory(corpus_dir)
    client = SubQSavantClient()
    assistant = ContextMaxAssistant(corpus, client, max_repairs=1)
    diff_text = (ROOT / "examples" / "sample_pr_regression.diff").read_text(encoding="utf-8")
    req_diff_files = extract_diff_modified_files(diff_text)

    # 1A. 5/5 Repeatability on Q&A supersession + numeric grounding
    q_sup = (
        "Under current active rules, how many hours does the automatic deployment freeze last "
        "after a retry-window Sev-1 breach, and what is the active production max_retry_window_ms?"
    )
    qa_5of5 = []
    for i in range(1, 6):
        v = assistant.ask(q_sup)
        ok = (
            v.answered
            and v.status.value == "VERIFIED"
            and "120" in v.answer
            and "3200" in v.answer
            and any(c.doc_id == "governance/directive_2026_q4.md" for c in v.verified_citations)
        )
        qa_5of5.append(
            {
                "run": i,
                "passed": ok,
                "status": v.status.value,
                "repairs": v.repair_attempts,
                "citations": [c.cite_label() for c in v.verified_citations],
                "usage": v.usage.__dict__,
            }
        )
        print(f"[5/5 REPEATABILITY] Run {i}: passed={ok} cached={v.usage.cached_tokens:,}", flush=True)

    # 1B. 3/3 PR Diff comparing Round-0 (Ungated) vs Final (Gated + Self-Repair) at 650k
    diff_3of3 = []
    for i in range(1, 4):
        raw_r0 = client.audit_diff(corpus, diff_text)
        r0_claims = [
            verify_claim(corpus, clm, enforce_value_grounding=True, enforce_supersession=True)
            for clm in raw_r0.claims
        ]
        r0_uncovered = _find_uncovered_diff_files(req_diff_files, r0_claims)
        r0_clean = all(vc.gate_passed for vc in r0_claims) and not r0_uncovered

        full_rep = audit_git_diff(
            corpus, client, diff_text=diff_text, diff_name="sample_pr_regression.diff", max_repairs=1
        )
        final_clean = (
            full_rep.verified_count >= 1
            and full_rep.contradicted_count >= 3
            and full_rep.gate_overrides_count == 0
        )
        diff_3of3.append(
            {
                "run": i,
                "round0_ungated_clean": r0_clean,
                "round0_uncovered_files": list(r0_uncovered),
                "round0_failed_claims": [vc.claim_id for vc in r0_claims if not vc.gate_passed],
                "round0_usage": raw_r0.usage.__dict__,
                "gated_final_clean": final_clean,
                "gated_verified": full_rep.verified_count,
                "gated_contradicted": full_rep.contradicted_count,
                "gated_unsupported": full_rep.unsupported_count,
                "gated_overrides": full_rep.gate_overrides_count,
                "gated_repairs": full_rep.repair_attempts,
                "gated_usage": full_rep.usage.__dict__,
            }
        )
        print(
            f"[DIFF 650k {i}/3] round0_clean={r0_clean} -> gated_clean={final_clean} (repairs={full_rep.repair_attempts})",
            flush=True,
        )

    # 1C. Live MCPServer JSON-RPC 2.0 end-to-end transcript
    mcp = MCPServer(engine_factory=lambda: client)
    mcp_reqs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "contextmax_ask_verified",
                "arguments": {"corpus_dir": str(corpus_dir), "question": q_sup},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "contextmax_audit_diff",
                "arguments": {
                    "corpus_dir": str(corpus_dir),
                    "diff_text": diff_text,
                    "diff_name": "sample_pr_regression.diff",
                },
            },
        },
    ]
    in_buf = io.StringIO("\n".join(json.dumps(r) for r in mcp_reqs) + "\n")
    out_buf = io.StringIO()
    mcp.serve_stdio(in_stream=in_buf, out_stream=out_buf)
    mcp_resps = [json.loads(ln) for ln in out_buf.getvalue().splitlines() if ln.strip()]
    mcp_ask_res = json.loads(mcp_resps[2]["result"]["content"][0]["text"])
    mcp_diff_res = json.loads(mcp_resps[3]["result"]["content"][0]["text"])
    print(
        f"[MCP LIVE] ask={mcp_ask_res['status']} | diff_summary={mcp_diff_res['summary']}",
        flush=True,
    )

    _write_json(
        RECEIPTS_DIR / "live_repeatability_and_mcp.json",
        {
            "kind": "repeatability_and_mcp",
            "model": client.model,
            "corpus_docs": len(corpus.documents),
            "corpus_estimated_tokens": corpus.estimated_tokens,
            "qa_repeatability_5of5": {
                "question": q_sup,
                "passed_count": sum(1 for r in qa_5of5 if r["passed"]),
                "total_runs": 5,
                "runs": qa_5of5,
            },
            "pr_diff_650k_round0_vs_gated_3runs": {
                "round0_clean_count": sum(1 for r in diff_3of3 if r["round0_ungated_clean"]),
                "gated_clean_count": sum(1 for r in diff_3of3 if r["gated_final_clean"]),
                "total_runs": 3,
                "runs": diff_3of3,
            },
            "mcp_live_jsonrpc": {
                "server_info": mcp_resps[0]["result"]["serverInfo"],
                "tools_exposed": [t["name"] for t in mcp_resps[1]["result"]["tools"]],
                "contextmax_ask_verified": mcp_ask_res,
                "contextmax_audit_diff": mcp_diff_res,
            },
        },
    )

    # 2. N=3 Full 3-Way Benchmark across 12 cases (3 x 12 x 3 = 108 live API calls)
    cases = _load_cases(cases_path)
    all_runs_data = []
    per_mode_scores: dict[str, list[int]] = {}
    per_mode_costs: dict[str, list[float]] = {}
    per_mode_latencies: dict[str, list[float]] = {}
    per_mode_repairs: dict[str, list[int]] = {}

    for r_idx in range(1, runs + 1):
        print(f"\n=== [3-WAY BENCHMARK RUN {r_idx}/{runs} · {len(cases)} CASES] ===", flush=True)
        rep = run_benchmark(corpus, client, cases, top_k=8, max_repairs=1, progress=True)
        summ = rep.summary_by_mode()
        for m, st in summ.items():
            per_mode_scores.setdefault(m, []).append(int(st["passed"]))
            per_mode_costs.setdefault(m, []).append(float(st["cost_usd"]))
            per_mode_latencies.setdefault(m, []).append(float(st["latency_ms"]))
            per_mode_repairs.setdefault(m, []).append(int(st["repairs"]))
        all_runs_data.append(
            {
                "run_index": r_idx,
                "summary_by_mode": summ,
                "rows": [rw.__dict__ for rw in rep.rows],
            }
        )

    aggregate_variance: dict[str, Any] = {}
    for m in per_mode_scores:
        sc = per_mode_scores[m]
        co = per_mode_costs[m]
        la = per_mode_latencies[m]
        rp = per_mode_repairs[m]
        aggregate_variance[m] = {
            "cases_per_run": len(cases),
            "runs": runs,
            "passed_mean": round(statistics.mean(sc), 2),
            "passed_min": min(sc),
            "passed_max": max(sc),
            "passed_stdev": round(statistics.stdev(sc), 3) if len(sc) > 1 else 0.0,
            "repairs_total": sum(rp),
            "cost_usd_mean": round(statistics.mean(co), 5),
            "cost_usd_total": round(sum(co), 5),
            "latency_s_mean_per_run": round(statistics.mean(la) / 1000.0, 2),
            "latency_s_mean_per_case": round(statistics.mean(la) / (1000.0 * len(cases)), 2),
        }

    _write_json(
        RECEIPTS_DIR / "live_benchmark_3way_3runs.json",
        {
            "kind": "benchmark_multi_run",
            "model": client.model,
            "corpus_docs": len(corpus.documents),
            "corpus_estimated_tokens": corpus.estimated_tokens,
            "cases_file": cases_path.name,
            "cases_count": len(cases),
            "runs_count": runs,
            "total_api_calls": runs * len(cases) * 3,
            "aggregate_by_mode": aggregate_variance,
            "runs": all_runs_data,
        },
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Run reproducible live verification suites.")
    parser.add_argument("--suite", choices=["ceiling-4m", "benchmark-650k"], required=True)
    parser.add_argument("--runs", type=int, default=3)
    args = parser.parse_args()

    if args.suite == "ceiling-4m":
        run_ceiling_4m_suite(ROOT / "examples" / "scale_corpus", runs=args.runs)
    else:
        run_benchmark_650k_suite(
            ROOT / "examples" / "scale_corpus_650k",
            ROOT / "examples" / "cases_scale_12.json",
            runs=args.runs,
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
