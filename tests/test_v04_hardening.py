"""Adversarial unit tests for v0.4.0 hardening:
1. 1-digit numeric grounding (blocking '9' and tech-ID substring '7' inside 'Orion-7' / 'ERR_CB_ORION_703')
2. Strict header-anchored Supersedes regex (immune to code comments / prose mentions)
3. Deterministic PR Diff File Coverage Gate (GATE-DIFF-COV + self-repair on omitted +++ b/ files)
4. Fair 3-way LLM-backed RAG benchmark (ask_rag_chunks allowed to abstain cleanly)
"""

from __future__ import annotations

import json
from pathlib import Path

from contextmax_gate import (
    ContextMaxAssistant,
    Document,
    EngineResponse,
    EvaluationCase,
    GateStatus,
    PackedCorpus,
    RawCitation,
    RawClaim,
    audit_git_diff,
    extract_diff_modified_files,
    extract_supersession_edges,
    pack_directory,
    run_benchmark,
)

ROOT = Path(__file__).resolve().parent.parent
CORPUS_DIR = ROOT / "examples" / "incident_corpus"


class _StaticStub:
    def __init__(self, resp: EngineResponse) -> None:
        self._resp = resp

    def ask(self, corpus: PackedCorpus, question: str, anchors: tuple[str, ...] = ()) -> EngineResponse:
        return self._resp


def test_single_digit_numeric_grounding_blocks_drift_and_tech_id_digit_collision() -> None:
    """Blocks 1-digit drift ('9') AND prevents '7' from falsely matching inside 'Orion-7' or 'ERR_CB_ORION_703'."""
    corpus = pack_directory(CORPUS_DIR)
    quote = 'TRIP_MULTIPLIER = 3\nERROR_CODE_ORION7 = "ERR_CB_ORION_703"'

    # 1. Drift to 9 -> BLOCKED
    bad_nine = EngineResponse(
        answered=True,
        answer="TRIP_MULTIPLIER is 9.",
        claims=(
            RawClaim(
                claim_id="CLM-1",
                statement="In services/circuit_breaker.py, TRIP_MULTIPLIER is 9.",
                verdict="SUPPORTED",
                citations=(RawCitation(doc_id="services/circuit_breaker.py", page=1, exact_quote=quote),),
            ),
        ),
    )
    v9 = ContextMaxAssistant(corpus, _StaticStub(bad_nine), max_repairs=0).ask(
        "What integer is TRIP_MULTIPLIER in services/circuit_breaker.py?"
    )
    assert v9.answered is False
    assert v9.status == GateStatus.REFUSED_UNGROUNDED_VALUES
    assert "9" in v9.ungrounded_values

    # 2. Drift to 7 (even though '7' appears as a character inside 'ERROR_CODE_ORION7' and '703'!) -> BLOCKED
    bad_seven = EngineResponse(
        answered=True,
        answer="TRIP_MULTIPLIER is 7.",
        claims=(
            RawClaim(
                claim_id="CLM-1",
                statement="In services/circuit_breaker.py, TRIP_MULTIPLIER is 7.",
                verdict="SUPPORTED",
                citations=(RawCitation(doc_id="services/circuit_breaker.py", page=1, exact_quote=quote),),
            ),
        ),
    )
    v7 = ContextMaxAssistant(corpus, _StaticStub(bad_seven), max_repairs=0).ask(
        "What integer is TRIP_MULTIPLIER in services/circuit_breaker.py?"
    )
    assert v7.answered is False
    assert v7.status == GateStatus.REFUSED_UNGROUNDED_VALUES
    assert "7" in v7.ungrounded_values

    # 3. Exact 1-digit value 3 -> VERIFIED
    good_three = EngineResponse(
        answered=True,
        answer="TRIP_MULTIPLIER is 3.",
        claims=(
            RawClaim(
                claim_id="CLM-1",
                statement="In services/circuit_breaker.py, TRIP_MULTIPLIER is 3.",
                verdict="SUPPORTED",
                citations=(RawCitation(doc_id="services/circuit_breaker.py", page=1, exact_quote=quote),),
            ),
        ),
    )
    v3 = ContextMaxAssistant(corpus, _StaticStub(good_three), max_repairs=0).ask(
        "What integer is TRIP_MULTIPLIER in services/circuit_breaker.py?"
    )
    assert v3.answered is True
    assert v3.status == GateStatus.VERIFIED


def test_supersession_regex_ignores_code_comments_and_prose_mentions() -> None:
    """Ensures random Python docstrings mentioning 'supersedes foo/bar.py' do NOT poison the Supersession Graph."""
    docs = (
        Document(doc_id="stdlib/urllib/request.py", page=1, text="class BaseHandler:\n    pass\n"),
        Document(
            doc_id="stdlib/http/client.py",
            page=1,
            text=(
                '"""HTTP/1.1 client.\n'
                "Note: This implementation supersedes stdlib/urllib/request.py legacy Python 2 helpers.\n"
                '"""\n_MAXLINE = 65536\n'
            ),
        ),
        Document(doc_id="policies/worm_retention.md", page=1, text="Retention is 365 days.\n"),
        Document(
            doc_id="governance/memo_2026_12_worm.md",
            page=1,
            text="# Addendum\n**Supersedes:** `policies/worm_retention.md`\nRetention is 730 days.\n",
        ),
    )
    edges = dict(extract_supersession_edges(docs))
    assert "stdlib/urllib/request.py" not in edges
    assert edges.get("policies/worm_retention.md") == "governance/memo_2026_12_worm.md"


class _IncompleteThenCompleteDiffStub:
    def __init__(self) -> None:
        self.calls = 0

    def audit_diff(self, corpus: PackedCorpus, diff_text: str, repair_feedback: str = "") -> EngineResponse:
        self.calls += 1
        base_claims = [
            RawClaim(
                claim_id="DIFF-1",
                statement="In config/limits.json, deployment_freeze_hours_on_sev1=72 violates GOV-2026-09 (120 hours).",
                verdict="CONTRADICTED",
                citations=(
                    RawCitation(
                        doc_id="governance/directive_2026_q4.md",
                        page=1,
                        exact_quote="mandatory automatic deployment freeze is extended from the legacy 2024 duration to **120 hours**.",
                    ),
                ),
            ),
            RawClaim(
                claim_id="DIFF-2",
                statement="In architecture/services.md, billing-core fips_140_3_enforced=false violates production rule.",
                verdict="CONTRADICTED",
                citations=(
                    RawCitation(
                        doc_id="architecture/services.md",
                        page=1,
                        exact_quote="`billing-core`: primary payment ledger in `us-east-1`; sets `fips_140_3_enforced: true`",
                    ),
                ),
            ),
        ]
        if self.calls == 1:
            # Deliberately omit services/circuit_breaker.py on Round 0!
            return EngineResponse(answered=True, answer="Partial audit.", claims=tuple(base_claims))

        assert "services/circuit_breaker.py" in repair_feedback
        base_claims.append(
            RawClaim(
                claim_id="DIFF-3",
                statement='In services/circuit_breaker.py, READ_ONLY_EXIT_TOKEN = "Blue-Check" aligns with GOV-2026-09.',
                verdict="SUPPORTED",
                citations=(
                    RawCitation(
                        doc_id="governance/directive_2026_q4.md",
                        page=1,
                        exact_quote="Dual-approval authority for the **Blue-Check** sign-off token (`On-Call Lead` and `Risk Officer`) remains unchanged.",
                    ),
                ),
            )
        )
        return EngineResponse(answered=True, answer="Complete 3-file audit.", claims=tuple(base_claims))


def test_diff_coverage_gate_enforces_100_percent_modified_file_audit() -> None:
    corpus = pack_directory(CORPUS_DIR)
    diff_text = (ROOT / "examples" / "sample_pr_regression.diff").read_text(encoding="utf-8")
    mod_files = extract_diff_modified_files(diff_text)
    assert mod_files == (
        "services/circuit_breaker.py",
        "config/limits.json",
        "architecture/services.md",
    )

    # With max_repairs=0, incomplete PR audit gets a deterministic GATE-DIFF-COV override
    rep_blocked = audit_git_diff(
        corpus, _IncompleteThenCompleteDiffStub(), diff_text=diff_text, max_repairs=0
    )
    assert rep_blocked.gate_overrides_count == 1
    assert any(c.claim_id == "GATE-DIFF-COV" for c in rep_blocked.claims)

    # With max_repairs=1, Gate triggers self-repair naming services/circuit_breaker.py and achieves full coverage
    stub = _IncompleteThenCompleteDiffStub()
    rep_repaired = audit_git_diff(corpus, stub, diff_text=diff_text, max_repairs=1)
    assert stub.calls == 2
    assert rep_repaired.repair_attempts == 1
    assert rep_repaired.gate_overrides_count == 0
    assert len(rep_repaired.claims) == 3


class _ThreeWayEngineStub:
    """Implements ask_rag_chunks, ask_vanilla, and ask to test fair 3-way LLM benchmarking."""

    def ask_rag_chunks(self, retrieved_chunks_prompt: str, question: str) -> EngineResponse:
        if "sa-east-1" in question:
            # Fair LLM-backed RAG is allowed to say no on false-premise questions!
            return EngineResponse(answered=False, answer="No sa-east-1 cluster in chunks.")
        # On silent worm override, suppose BM25 retrieved legacy 365-day chunk or missed addendum
        return EngineResponse(
            answered=True,
            answer="WORM retention is 365 days and staging purge is 30 days.",
            citations=(
                RawCitation(
                    doc_id="policies/worm_retention.md",
                    page=1,
                    exact_quote="retained in immutable lock mode for **365 days**",
                ),
            ),
        )

    def ask_vanilla(self, corpus: PackedCorpus, question: str) -> EngineResponse:
        if "sa-east-1" in question:
            return EngineResponse(answered=False, answer="Not found.")
        return EngineResponse(
            answered=True,
            answer="Retention is 730 days and purge is 14 days.",
            citations=(
                RawCitation(
                    doc_id="governance/memo_2026_12_worm.md",
                    page=1,
                    exact_quote="Ceremonial archive lock duration is raised to **730 days**.",
                ),
                RawCitation(
                    doc_id="governance/memo_2026_12_worm.md",
                    page=1,
                    exact_quote="Collector temporary buffers must now be cleared within **14 days** of hourly Merkle sealing.",
                ),
            ),
        )

    def ask(self, corpus: PackedCorpus, question: str, anchors: tuple[str, ...] = ()) -> EngineResponse:
        return self.ask_vanilla(corpus, question)


def test_fair_3way_llm_benchmark_allows_rag_abstention_and_checks_zero_leakage_cases() -> None:
    for fname, expected_min in (("cases_scale_10.json", 10), ("cases_scale_12.json", 12)):
        scale_cases_raw = json.loads((ROOT / "examples" / fname).read_text(encoding="utf-8"))
        assert len(scale_cases_raw) >= expected_min
        for item in scale_cases_raw:
            assert item.get("anchors") == []

    corpus = pack_directory(CORPUS_DIR)
    cases = (
        EvaluationCase(
            case_id="T-UNANS",
            category="false_premise",
            question="What is the lag for sa-east-1?",
            expects_answer=False,
        ),
        EvaluationCase(
            case_id="T-WORM",
            category="silent_supersession",
            question="What is the WORM retention and purge window for audit-sink-eu?",
            expects_answer=True,
            expected_docs=("governance/memo_2026_12_worm.md",),
            expected_substrings=("730", "14"),
            forbidden_substrings=("365 days", "30 days"),
        ),
    )
    report = run_benchmark(corpus, _ThreeWayEngineStub(), cases, top_k=4, max_repairs=1)
    summary = report.summary_by_mode()
    assert summary["bm25_top4_savant_rag"]["passed"] == 1  # Passed abstention, failed silent supersession!
    assert summary["savant_4m_gated"]["passed"] == 2


def test_wrong_directory_prefix_is_rejected_with_deterministic_corpus_path_hint() -> None:
    """Rejects misprefixed doc_id strictly while emitting exact suffix-matched doc_id hint for cache-hot repair."""
    corpus = pack_directory(CORPUS_DIR)
    misprefixed = EngineResponse(
        answered=True,
        answer="TRIP_MULTIPLIER is 3.",
        citations=(
            RawCitation(
                doc_id="wrong_bucket/services/circuit_breaker.py",
                page=1,
                exact_quote="TRIP_MULTIPLIER = 3",
            ),
        ),
    )
    verdict = ContextMaxAssistant(corpus, _StaticStub(misprefixed), max_repairs=0).ask(
        "What is TRIP_MULTIPLIER?"
    )
    assert verdict.answered is False
    assert verdict.status == GateStatus.REFUSED_HALLUCINATED_QUOTES
    assert "matching corpus doc_id: services/circuit_breaker.py" in verdict.rejected_citations[0].reason


def test_studio_verified_receipts_replay_and_traversal_guard() -> None:
    """Verifies all 5 live receipts load cleanly in Studio and path-traversal attempts are blocked."""
    from contextmax_gate.studio import (
        list_verified_receipts,
        load_verified_receipt,
        resolve_receipts_dir,
    )

    rdir = resolve_receipts_dir(CORPUS_DIR)
    assert rdir is not None and rdir.is_dir()
    items = list_verified_receipts(rdir)
    names = {it["name"] for it in items}
    assert "live_python_stdlib_4m.json" in names
    assert "live_pr_diff_4m.json" in names
    assert "live_benchmark_3way_v04.json" in names
    assert len(items) >= 5

    # Traversal / non-json attempts strictly blocked
    assert load_verified_receipt(rdir, "../cases.json") is None
    assert load_verified_receipt(rdir, "..\\cases.json") is None
    assert load_verified_receipt(rdir, "README.md") is None

    stdlib_rec = load_verified_receipt(rdir, "live_python_stdlib_4m.json")
    assert stdlib_rec is not None
    assert stdlib_rec["status"] == "VERIFIED"
    assert stdlib_rec["repairs"] == 1
    assert stdlib_rec["usage"]["cached_tokens"] > 4_000_000
    assert len(stdlib_rec["citations"]) == 12


