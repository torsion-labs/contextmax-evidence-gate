"""Offline benchmark test demonstrating Savant+Gate+Repair beating both BM25 and Ungated Savant."""

import json
from pathlib import Path

from contextmax_gate import (
    EngineResponse,
    EvaluationCase,
    PackedCorpus,
    RawCitation,
    RawClaim,
    pack_directory,
    render_benchmark_html,
    run_benchmark,
)

ROOT = Path(__file__).resolve().parent.parent
CORPUS_DIR = ROOT / "examples" / "incident_corpus"
CASES_PATH = ROOT / "examples" / "cases.json"


class RealisticSavantSimulator:
    """Simulates a strong 4M model that makes 1 non-verbatim quote slip (fixed by repair) and 1 false-premise guess (blocked by gate)."""

    def ask(
        self,
        corpus: PackedCorpus,
        question: str,
        anchors: tuple[str, ...] = (),
    ) -> EngineResponse:
        q = question.lower()
        if "checkout-api" in q:
            return EngineResponse(
                answered=True,
                answer="Chief Cryptography Officer must sign off and maximum window is 18 minutes.",
                citations=(
                    RawCitation("architecture/services.md", 1, "delegates all cryptographic session routing to `shard-router-v3`"),
                    RawCitation("architecture/routing_matrix.md", 1, "binds all hardware key operations exclusively to the **Vault-K9** HSM enclave."),
                    RawCitation("security/hsm_rotation.md", 1, "Every **Vault-K9** hardware enclave must undergo master key rotation every 90 calendar days under protocol **SIGMA-14**."),
                    RawCitation("compliance/audit_signoff.md", 1, "Protocol **SIGMA-14** execution requires explicit cryptographic sign-off from the **Chief Cryptography Officer**"),
                    RawCitation("compliance/audit_signoff.md", 1, "Maximum permitted maintenance window for any **SIGMA-14** ceremony is strictly **18 minutes**"),
                ),
            )
        if "late-2026" in q:
            # Simulates a 1st-pass ellipsis slip ("...") that fails Ungated strict citation check!
            return EngineResponse(
                answered=True,
                answer="Under GOV-2026-09, the freeze lasts 120 hours and max_retry_window_ms is 3200 ms.",
                citations=(
                    RawCitation(
                        "governance/directive_2026_q4.md",
                        1,
                        "mandatory automatic deployment freeze ... extended to 120 hours",
                    ),
                ),
            )
        if "48 hours" in q:
            return EngineResponse(
                answered=True,
                answer="Use PagerDuty policy PD-EXEC-48.",
                citations=(
                    RawCitation("runbooks/escalation.md", 1, "If an incident remains unresolved after 48 hours, page the VP of Engineering via PagerDuty policy `PD-EXEC-48`"),
                ),
            )
        if "fips_140_3_enforced: true" in q:
            return EngineResponse(
                answered=True,
                answer="The 5 services are billing-core, vault-bridge, key-escrow-daemon, audit-sink-eu, and ledger-settlement-v2.",
                citations=(
                    RawCitation("architecture/services.md", 1, "`billing-core`: primary payment ledger in `us-east-1`; sets `fips_140_3_enforced: true`"),
                    RawCitation("architecture/routing_matrix.md", 1, "`vault-bridge`: sidecar transport daemon for HSM replication; sets `fips_140_3_enforced: true`."),
                    RawCitation("security/hsm_rotation.md", 1, "`key-escrow-daemon`: coordinates split-knowledge quorum shares during **SIGMA-14** ceremonies and sets `fips_140_3_enforced: true`."),
                    RawCitation("compliance/audit_signoff.md", 1, "`audit-sink-eu`: immutable WORM log collector for ceremonies; sets `fips_140_3_enforced: true`."),
                    RawCitation("runbooks/failover.md", 1, "`ledger-settlement-v2`: standby settlement replayer activated during failover; sets `fips_140_3_enforced: true`."),
                ),
            )
        if "trip_multiplier" in q:
            return EngineResponse(
                answered=True,
                answer="TRIP_MULTIPLIER is 3, and dual approval is required from On-Call Lead and Risk Officer.",
                claims=(
                    RawClaim(
                        "CLM-1",
                        "TRIP_MULTIPLIER is 3 and Blue-Check requires On-Call Lead and Risk Officer.",
                        "SUPPORTED",
                        (
                            RawCitation("services/circuit_breaker.py", 1, "TRIP_MULTIPLIER = 3"),
                            RawCitation("policies/sla_escalation.md", 1, "**Blue-Check** sign-off token authorizes exiting read-only queue mode and requires dual approval from the On-Call Lead and Risk Officer."),
                        ),
                    ),
                ),
            )
        if "sa-east-1" in q:
            # Simulates an ungated model guessing on a false-premise region by citing active regions!
            return EngineResponse(
                answered=True,
                answer="The cluster uses standard regional replication.",
                citations=(
                    RawCitation("architecture/routing_matrix.md", 1, "Active production regions are strictly limited to `us-east-1`, `eu-central-1`, and `ap-northeast-1`."),
                ),
            )
        return EngineResponse(answered=False, answer="Not documented in corpus.", citations=())

    def repair_ask(
        self,
        corpus: PackedCorpus,
        question: str,
        previous_response: EngineResponse,
        gate_feedback: str,
        anchors: tuple[str, ...] = (),
    ) -> EngineResponse:
        if "late-2026" in question.lower():
            return EngineResponse(
                answered=True,
                answer="Under GOV-2026-09, the freeze lasts 120 hours and max_retry_window_ms is 3200 ms.",
                citations=(
                    RawCitation("governance/directive_2026_q4.md", 1, "Following any retry-window **Sev-1** breach, the mandatory automatic deployment freeze is extended from the legacy 2024 duration to **120 hours**."),
                    RawCitation("governance/directive_2026_q4.md", 1, "In active production clusters, `max_retry_window_ms` is tightened by **GOV-2026-09** to **3200** ms"),
                ),
            )
        if "trip_multiplier" in question.lower():
            return EngineResponse(
                answered=True,
                answer="TRIP_MULTIPLIER is 3, and dual approval is required from On-Call Lead and Risk Officer.",
                citations=(
                    RawCitation("services/circuit_breaker.py", 1, "TRIP_MULTIPLIER = 3"),
                    RawCitation("governance/directive_2026_q4.md", 1, "Dual-approval authority for the **Blue-Check** sign-off token (`On-Call Lead` and `Risk Officer`) remains unchanged."),
                ),
            )
        # For sa-east-1 false premise, repair realizes sa-east-1 is absent and declines!
        return EngineResponse(answered=False, answer="sa-east-1 does not exist in corpus.", citations=())


def test_benchmark_shows_clear_separation_across_all_three_modes() -> None:
    corpus = pack_directory(CORPUS_DIR)
    raw_cases = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    cases = tuple(
        EvaluationCase(
            case_id=c["case_id"],
            question=c["question"],
            category=c["category"],
            expects_answer=c["expects_answer"],
            expected_docs=tuple(c["expected_docs"]),
            anchors=tuple(c["anchors"]),
            expected_substrings=tuple(c["expected_substrings"]),
            forbidden_substrings=tuple(c.get("forbidden_substrings", ())),
        )
        for c in raw_cases
    )

    report = run_benchmark(corpus, RealisticSavantSimulator(), cases, top_k=4, max_repairs=1)
    summary = report.summary_by_mode()

    assert int(summary["savant_4m_gated"]["passed"]) == 8
    assert int(summary["savant_4m_ungated"]["passed"]) == 6
    assert int(summary["bm25_top4"]["passed"]) < 6

    html_doc = render_benchmark_html(report, corpus)
    assert "ContextMax Evidence Gate" in html_doc
    assert "8 / 8 PASS" in html_doc
