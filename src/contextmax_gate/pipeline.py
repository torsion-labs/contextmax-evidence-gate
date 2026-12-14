"""End-to-end orchestration with Cache-Hot Self-Repair Loop (including Supersession recovery)."""

from __future__ import annotations

from pathlib import Path

from contextmax_gate.gate import evaluate_response
from contextmax_gate.packer import pack_directory
from contextmax_gate.ports import ReasoningEngine
from contextmax_gate.types import GateStatus, GateVerdict, PackedCorpus

_REPAIRABLE_STATUSES = frozenset({
    GateStatus.REFUSED_HALLUCINATED_QUOTES,
    GateStatus.REFUSED_UNGROUNDED_VALUES,
    GateStatus.REFUSED_SUPERSEDED_SOURCE,
    GateStatus.REFUSED_MISSING_ANCHORS,
    GateStatus.REFUSED_NO_EVIDENCE,
})


def build_gate_feedback(verdict: GateVerdict) -> str:
    """Format deterministic gate failure reasons for a targeted self-repair prompt."""
    lines = [f"Gate Status: {verdict.status.value}", f"Summary: {verdict.explanation}"]
    if verdict.superseded_sources:
        lines.append("Supersession Graph Violations (you cited a deprecated/superseded document):")
        for old, active in verdict.superseded_sources:
            lines.append(
                f'  - "{old}" is SUPERSEDED by active document "{active}". '
                f'Consult "{active}" and cite verbatim from "{active}".'
            )
    if verdict.rejected_citations:
        lines.append("Rejected Citations:")
        for rc in verdict.rejected_citations:
            lines.append(f'  - doc_id="{rc.doc_id}" p.{rc.page}: {rc.reason} | quote="{rc.exact_quote[:120]}"')
    if verdict.ungrounded_values:
        lines.append(
            "Ungrounded Numbers/Identifiers in claims (absent from verified quotes): "
            + ", ".join(verdict.ungrounded_values)
        )
    if verdict.missing_anchors:
        lines.append("Missing required question anchors in quotes: " + ", ".join(verdict.missing_anchors))
    return "\n".join(lines)


class ContextMaxAssistant:
    """Queries a full 4M-packed corpus and enforces the deterministic Evidence Gate + Self-Repair."""

    def __init__(
        self,
        corpus: PackedCorpus,
        engine: ReasoningEngine,
        max_repairs: int = 1,
    ) -> None:
        self.corpus = corpus
        self.engine = engine
        self.max_repairs = max(0, max_repairs)

    @classmethod
    def from_directory(
        cls,
        directory: str | Path,
        engine: ReasoningEngine,
        max_repairs: int = 1,
    ) -> ContextMaxAssistant:
        """Load and pack all supported files from a directory."""
        corpus = pack_directory(directory)
        return cls(corpus=corpus, engine=engine, max_repairs=max_repairs)

    def ask(
        self,
        question: str,
        anchors: tuple[str, ...] = (),
        max_repairs: int | None = None,
    ) -> GateVerdict:
        """Run full-corpus reasoning, zero-trust gate verification, and optional cache-hot repair."""
        allowed_repairs = self.max_repairs if max_repairs is None else max(0, max_repairs)
        raw = self.engine.ask(self.corpus, question, anchors=anchors)
        total_usage = raw.usage
        verdict = evaluate_response(
            corpus=self.corpus,
            question=question,
            response=raw,
            explicit_anchors=anchors,
            repair_attempts=0,
        )

        attempts = 0
        repair_fn = getattr(self.engine, "repair_ask", None)
        while (
            attempts < allowed_repairs
            and verdict.status in _REPAIRABLE_STATUSES
            and callable(repair_fn)
        ):
            attempts += 1
            feedback = build_gate_feedback(verdict)
            repaired_raw = repair_fn(
                self.corpus,
                question,
                raw,
                feedback,
                anchors=anchors,
            )
            total_usage = total_usage + repaired_raw.usage
            raw = repaired_raw
            verdict = evaluate_response(
                corpus=self.corpus,
                question=question,
                response=raw,
                explicit_anchors=anchors,
                repair_attempts=attempts,
            )

        if attempts > 0:
            return GateVerdict(
                status=verdict.status,
                answered=verdict.answered,
                answer=verdict.answer,
                verified_citations=verdict.verified_citations,
                rejected_citations=verdict.rejected_citations,
                verified_claims=verdict.verified_claims,
                rejected_claims=verdict.rejected_claims,
                missing_anchors=verdict.missing_anchors,
                ungrounded_values=verdict.ungrounded_values,
                superseded_sources=verdict.superseded_sources,
                repair_attempts=attempts,
                explanation=verdict.explanation,
                usage=total_usage,
                model=verdict.model,
            )
        return verdict
