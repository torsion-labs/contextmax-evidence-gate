"""Full-document and Git Pull Request (diff) compliance auditor against a 4M-token corpus."""

from __future__ import annotations

import re
from typing import Any

from contextmax_gate.gate import verify_claim
from contextmax_gate.types import AuditReport, PackedCorpus, VerifiedClaim

_DIFF_PLUS_FILE_RE = re.compile(r"(?m)^\+\+\+\s+b/(\S+)")
_DIFF_MINUS_FILE_RE = re.compile(r"(?m)^---\s+a/(\S+)")


def extract_diff_modified_files(diff_text: str) -> tuple[str, ...]:
    """Deterministically extract all unique relative file paths modified in a unified git diff."""
    found: list[str] = []
    seen: set[str] = set()
    for candidate in _DIFF_PLUS_FILE_RE.findall(diff_text) + _DIFF_MINUS_FILE_RE.findall(diff_text):
        clean = candidate.strip().lstrip("./")
        if clean and clean != "/dev/null" and clean not in seen:
            seen.add(clean)
            found.append(clean)
    return tuple(found)


def _find_uncovered_diff_files(
    modified_files: tuple[str, ...],
    claims: list[VerifiedClaim],
) -> tuple[str, ...]:
    """Check which modified PR files were completely omitted from the audited claims."""
    if not modified_files:
        return ()
    covered_blob = " ".join(
        clm.statement.lower()
        + " "
        + " ".join(c.doc_id.lower() for c in clm.verified_citations)
        + " "
        + " ".join(c.doc_id.lower() for c in clm.rejected_citations)
        for clm in claims
    )
    uncovered: list[str] = []
    for fpath in modified_files:
        fl = fpath.lower()
        basename = fl.rsplit("/", 1)[-1]
        if fl not in covered_blob and basename not in covered_blob:
            uncovered.append(fpath)
    return tuple(uncovered)


def _run_verified_audit(
    corpus: PackedCorpus,
    call_fn: Any,
    target_text: str,
    target_name: str,
    audit_kind: str,
    max_repairs: int,
    required_diff_files: tuple[str, ...] = (),
) -> AuditReport:
    raw = call_fn(corpus, target_text)
    total_usage = raw.usage
    verified_claims: list[VerifiedClaim] = [
        verify_claim(corpus, clm, enforce_value_grounding=True, enforce_supersession=True)
        for clm in raw.claims
    ]
    uncovered = _find_uncovered_diff_files(required_diff_files, verified_claims)

    attempts = 0
    while attempts < max_repairs and (
        any(not vc.gate_passed for vc in verified_claims) or bool(uncovered)
    ):
        attempts += 1
        feedback_parts: list[str] = []
        failed_lines = [
            f'- {vc.claim_id} ("{vc.statement}"): {vc.reason}'
            for vc in verified_claims
            if not vc.gate_passed
        ]
        if failed_lines:
            feedback_parts.append(
                "Rejected audit claims (fix with exact verbatim quotes from active CORPUS files or mark UNSUPPORTED):\n"
                + "\n".join(failed_lines)
            )
        if uncovered:
            feedback_parts.append(
                "Deterministic Diff Coverage Gate: you omitted auditing modified PR file(s): "
                + ", ".join(uncovered)
                + ". Emit at least one explicit claim per modified file."
            )
        repaired_raw = call_fn(corpus, target_text, repair_feedback="\n\n".join(feedback_parts))
        total_usage = total_usage + repaired_raw.usage
        verified_claims = [
            verify_claim(corpus, clm, enforce_value_grounding=True, enforce_supersession=True)
            for clm in repaired_raw.claims
        ]
        uncovered = _find_uncovered_diff_files(required_diff_files, verified_claims)

    # Hard deterministic enforcement if any PR file remains unaudited after max_repairs
    if uncovered:
        verified_claims.append(
            VerifiedClaim(
                claim_id="GATE-DIFF-COV",
                statement=f"Unaudited modified PR file(s): {', '.join(uncovered)}",
                model_verdict="OMITTED",
                final_verdict="UNSUPPORTED",
                gate_passed=False,
                gate_override=True,
                reason=f"Deterministic Diff Coverage Gate blocked incomplete PR audit; missing: {', '.join(uncovered)}",
            )
        )

    return AuditReport(
        draft_name=target_name,
        claims=tuple(verified_claims),
        audit_kind=audit_kind,
        repair_attempts=attempts,
        usage=total_usage,
        model=raw.model,
        corpus_docs=len(corpus.documents),
        corpus_tokens=corpus.estimated_tokens,
    )


def audit_document(
    corpus: PackedCorpus,
    engine: Any,
    draft_text: str,
    draft_name: str = "draft.md",
    max_repairs: int = 1,
) -> AuditReport:
    """Audit every factual claim in draft_text against corpus with deterministic gating."""
    if not hasattr(engine, "audit_draft"):
        raise TypeError("Provided engine does not implement audit_draft(corpus, draft_text, ...)")
    return _run_verified_audit(
        corpus=corpus,
        call_fn=engine.audit_draft,
        target_text=draft_text,
        target_name=draft_name,
        audit_kind="document",
        max_repairs=max_repairs,
    )


def audit_git_diff(
    corpus: PackedCorpus,
    engine: Any,
    diff_text: str,
    diff_name: str = "pull_request.diff",
    max_repairs: int = 1,
) -> AuditReport:
    """Audit a unified git diff / PR patch with deterministic 100% modified-file coverage gating."""
    if not hasattr(engine, "audit_diff"):
        raise TypeError("Provided engine does not implement audit_diff(corpus, diff_text, ...)")
    modified_files = extract_diff_modified_files(diff_text)
    return _run_verified_audit(
        corpus=corpus,
        call_fn=engine.audit_diff,
        target_text=diff_text,
        target_name=diff_name,
        audit_kind="git_diff",
        max_repairs=max_repairs,
        required_diff_files=modified_files,
    )
