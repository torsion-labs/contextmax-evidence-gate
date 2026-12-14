"""Tests for Cache-Hot Self-Repair Loop, Document Compliance Audit, and XSS-safe HTML reports."""

from pathlib import Path

from contextmax_gate import (
    ContextMaxAssistant,
    EngineResponse,
    GateStatus,
    PackedCorpus,
    RawCitation,
    RawClaim,
    TokenUsage,
    audit_document,
    pack_directory,
    render_audit_html,
)

CORPUS_DIR = Path(__file__).resolve().parent.parent / "examples" / "incident_corpus"


class SelfRepairingStubEngine:
    """First pass paraphrases a quote (failing gate); repair pass supplies exact verbatim quote."""

    def __init__(self) -> None:
        self.repair_called = False

    def ask(
        self,
        corpus: PackedCorpus,
        question: str,
        anchors: tuple[str, ...] = (),
    ) -> EngineResponse:
        return EngineResponse(
            answered=True,
            answer="The active freeze under GOV-2026-09 is 120 hours.",
            claims=(
                RawClaim(
                    claim_id="CLM-1",
                    statement="The active freeze under GOV-2026-09 is 120 hours.",
                    verdict="SUPPORTED",
                    citations=(
                        RawCitation(
                            doc_id="governance/directive_2026_q4.md",
                            page=1,
                            # Paraphrased / non-verbatim -> Gate must reject Round 0
                            exact_quote="deployment freeze is now extended to 120 hours by GOV-2026-09",
                        ),
                    ),
                ),
            ),
            usage=TokenUsage(prompt_tokens=100_000, cached_tokens=0, completion_tokens=120, cost_usd=0.01006),
            model="stub-savant",
        )

    def repair_ask(
        self,
        corpus: PackedCorpus,
        question: str,
        previous_response: EngineResponse,
        gate_feedback: str,
        anchors: tuple[str, ...] = (),
    ) -> EngineResponse:
        self.repair_called = True
        assert "Quote not found literally" in gate_feedback
        return EngineResponse(
            answered=True,
            answer="The active freeze under GOV-2026-09 is 120 hours.",
            claims=(
                RawClaim(
                    claim_id="CLM-1",
                    statement="The active freeze under GOV-2026-09 is 120 hours.",
                    verdict="SUPPORTED",
                    citations=(
                        RawCitation(
                            doc_id="governance/directive_2026_q4.md",
                            page=1,
                            exact_quote="Following any retry-window **Sev-1** breach, the mandatory automatic deployment freeze is extended from the legacy 2024 duration to **120 hours**.",
                        ),
                    ),
                ),
            ),
            # Prefix cache hit on round 2 (99,500 cached tokens!)
            usage=TokenUsage(prompt_tokens=100_200, cached_tokens=99_500, completion_tokens=130, cost_usd=0.00113),
            model="stub-savant",
        )


def test_cache_hot_self_repair_recovers_paraphrased_quote() -> None:
    corpus = pack_directory(CORPUS_DIR)
    engine = SelfRepairingStubEngine()
    assistant = ContextMaxAssistant(corpus, engine, max_repairs=1)

    verdict = assistant.ask("How many hours is the active deployment freeze?", anchors=("120",))
    assert engine.repair_called is True
    assert verdict.answered is True
    assert verdict.status == GateStatus.VERIFIED
    assert verdict.repair_attempts == 1
    assert verdict.usage.cached_tokens == 99_500


class AuditStubEngine:
    """Simulates auditing 3 draft claims: 1 valid SUPPORTED, 1 valid CONTRADICTED, 1 forged SUPPORTED."""

    def audit_draft(
        self,
        corpus: PackedCorpus,
        draft_text: str,
        repair_feedback: str = "",
    ) -> EngineResponse:
        return EngineResponse(
            answered=True,
            answer="Audit complete.",
            claims=(
                RawClaim(
                    claim_id="CLM-1",
                    statement="billing-core uses the Orion-7 profile during degraded mode.",
                    verdict="SUPPORTED",
                    citations=(
                        RawCitation(
                            doc_id="architecture/services.md",
                            page=1,
                            exact_quote="uses the **Orion-7** circuit breaker profile during degraded mode.",
                        ),
                    ),
                ),
                RawClaim(
                    claim_id="CLM-2",
                    statement="Active late-2026 Sev-1 freeze is 72 hours.",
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
                    claim_id="CLM-3",
                    statement="<script>alert(1)</script> Europe shift has 16 SRE engineers.",
                    verdict="SUPPORTED",
                    citations=(
                        RawCitation(
                            doc_id="policies/team_overview.md",
                            page=1,
                            exact_quote="Forged quote claiming 16 engineers in Europe.",
                        ),
                    ),
                ),
            ),
            model="stub-savant",
        )


def test_audit_document_overrides_forged_support_and_escapes_html() -> None:
    corpus = pack_directory(CORPUS_DIR)
    report = audit_document(
        corpus,
        AuditStubEngine(),
        draft_text="Draft text",
        draft_name="draft.md",
        max_repairs=0,
    )
    assert report.verified_count == 1
    assert report.contradicted_count == 1
    assert report.unsupported_count == 1
    assert report.gate_overrides_count == 1

    html_out = render_audit_html(report)
    assert "<script>alert(1)</script>" not in html_out
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_out
    assert "GATE OVERRIDE" in html_out
