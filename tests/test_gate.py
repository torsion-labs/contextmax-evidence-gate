"""Deterministic unit & acceptance tests for Evidence Gate v0.2 (claims, line spans, numeric grounding)."""

from pathlib import Path

from contextmax_gate import (
    ContextMaxAssistant,
    EngineResponse,
    GateStatus,
    PackedCorpus,
    RawCitation,
    RawClaim,
    extract_anchors,
    pack_directory,
)

CORPUS_DIR = Path(__file__).resolve().parent.parent / "examples" / "incident_corpus"


class StubEngine:
    def __init__(self, response: EngineResponse) -> None:
        self._response = response

    def ask(
        self,
        corpus: PackedCorpus,
        question: str,
        anchors: tuple[str, ...] = (),
    ) -> EngineResponse:
        return self._response


def test_lying_model_cannot_forge_file() -> None:
    corpus = pack_directory(CORPUS_DIR)
    forged = EngineResponse(
        answered=True,
        answer="Escalation goes to PD-EXEC-48.",
        citations=(
            RawCitation(
                doc_id="runbooks/nonexistent.md",
                page=1,
                exact_quote="page the VP of Engineering via PagerDuty policy PD-EXEC-48",
            ),
        ),
    )
    verdict = ContextMaxAssistant(corpus, StubEngine(forged), max_repairs=0).ask(
        "What PagerDuty policy is used after 48 hours?"
    )
    assert verdict.answered is False
    assert verdict.status == GateStatus.REFUSED_HALLUCINATED_QUOTES
    assert len(verdict.rejected_citations) == 1


def test_lying_model_cannot_forge_quote() -> None:
    corpus = pack_directory(CORPUS_DIR)
    forged = EngineResponse(
        answered=True,
        answer="There are 42 SRE engineers in Europe.",
        citations=(
            RawCitation(
                doc_id="policies/team_overview.md",
                page=1,
                exact_quote="There are exactly 42 full-time SRE engineers in Europe.",
            ),
        ),
    )
    verdict = ContextMaxAssistant(corpus, StubEngine(forged), max_repairs=0).ask(
        "How many full-time SRE engineers work on the Europe shift?"
    )
    assert verdict.answered is False
    assert verdict.status == GateStatus.REFUSED_HALLUCINATED_QUOTES


def test_numeric_grounding_blocks_claim_to_quote_value_drift() -> None:
    """Closes Crack #1: model cites a real 72-hour quote but claims 999 hours in prose."""
    corpus = pack_directory(CORPUS_DIR)
    drifted = EngineResponse(
        answered=True,
        answer="The automatic deployment freeze lasts 999 hours.",
        claims=(
            RawClaim(
                claim_id="CLM-1",
                statement="The automatic deployment freeze lasts 999 hours.",
                verdict="SUPPORTED",
                citations=(
                    RawCitation(
                        doc_id="policies/sla_escalation.md",
                        page=1,
                        exact_quote="triggers an automatic deployment freeze for 72 hours.",
                    ),
                ),
            ),
        ),
    )
    verdict = ContextMaxAssistant(corpus, StubEngine(drifted), max_repairs=0).ask(
        "How long is the legacy deployment freeze?"
    )
    assert verdict.answered is False
    assert verdict.status == GateStatus.REFUSED_UNGROUNDED_VALUES
    assert "999" in verdict.ungrounded_values


def test_smart_anchors_ignore_conversational_cardinals_and_keep_tech_ids() -> None:
    """Closes Crack #4: 'Sev-1' extracts 'Sev-1' (not bare '1') and 'list 5' ignores '5'."""
    anchors = extract_anchors(
        "List 5 services affected by a Sev-1 breach under GOV-2026-09 after 48 hours."
    )
    assert "Sev-1" in anchors
    assert "GOV-2026-09" in anchors
    assert "48" in anchors
    assert "5" not in anchors
    assert "1" not in anchors


def test_verified_citation_reports_exact_line_span_and_sha256() -> None:
    corpus = pack_directory(CORPUS_DIR)
    valid = EngineResponse(
        answered=True,
        answer="Use PagerDuty policy PD-EXEC-48 after 48 hours.",
        citations=(
            RawCitation(
                doc_id="runbooks/escalation.md",
                page=1,
                exact_quote="If an incident remains unresolved after 48 hours, page the VP of Engineering via PagerDuty policy `PD-EXEC-48`",
            ),
        ),
    )
    verdict = ContextMaxAssistant(corpus, StubEngine(valid)).ask(
        "What PagerDuty policy must be used for escalation after 48 hours?"
    )
    assert verdict.answered is True
    assert verdict.status == GateStatus.VERIFIED
    cit = verdict.verified_citations[0]
    assert cit.line_start == 8
    assert cit.line_end >= 8
    assert len(cit.doc_sha256) == 64
    assert ":L8" in cit.cite_label()


def test_anchors_prevent_adjacent_section_confusion() -> None:
    corpus = pack_directory(CORPUS_DIR)
    wrong_section = EngineResponse(
        answered=True,
        answer="Notify the regional duty manager via Slack #ops-tier2.",
        citations=(
            RawCitation(
                doc_id="runbooks/escalation.md",
                page=1,
                exact_quote="If an incident remains unresolved after 24 hours, notify the regional duty manager via Slack `#ops-tier2`",
            ),
        ),
    )
    verdict = ContextMaxAssistant(corpus, StubEngine(wrong_section), max_repairs=0).ask(
        "What PagerDuty policy must be used for escalation after 48 hours?",
        anchors=("PD-EXEC-48",),
    )
    assert verdict.answered is False
    assert verdict.status == GateStatus.REFUSED_MISSING_ANCHORS
    assert "48" in verdict.missing_anchors
