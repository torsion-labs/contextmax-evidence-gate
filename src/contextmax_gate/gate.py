"""Deterministic zero-trust Evidence Gate v0.4: line spans, 1-digit numeric grounding & Supersession Graph."""

from __future__ import annotations

import re

from contextmax_gate.types import (
    Document,
    EngineResponse,
    GateStatus,
    GateVerdict,
    PackedCorpus,
    RawCitation,
    RawClaim,
    VerifiedCitation,
    VerifiedClaim,
)

_WS_RE = re.compile(r"\s+")
_QUOTED_RE = re.compile(r'"([^"]{2,})"')
_TECH_ID_RE = re.compile(
    r"\b(?!(?:early|mid|late|pre|post)-\d{4}\b)(?:[A-Za-z][A-Za-z0-9]*-[A-Za-z0-9-]*\d[A-Za-z0-9-]*|[A-Z]{2,}_[A-Z0-9_]*\d[A-Z0-9_]*)\b",
    re.IGNORECASE,
)
_CARDINAL_Q_RE = re.compile(
    r"\b(?:top|first|last|list|list\s+all|all|name|give|show|what\s+are\s+the|how\s+many)\s+(\d+)\b",
    re.IGNORECASE,
)
_STANDALONE_NUM_RE = re.compile(r"(?<![A-Za-z0-9_-])\d+(?:[.,]\d+)?%?(?![A-Za-z0-9_-])")
_HISTORICAL_QUERY_HINT_RE = re.compile(r"\b(?:legacy|historical|deprecated|old|prior|former|baseline)\b", re.IGNORECASE)


def normalize_text(text: str) -> str:
    """Collapse whitespace and normalize typographic quotes for deterministic literal matching."""
    cleaned = text.replace("\u201c", '"').replace("\u201d", '"').replace("\u2019", "'")
    return _WS_RE.sub(" ", cleaned).strip()


def _normalize_with_line_map(text: str) -> tuple[str, list[int]]:
    """Normalize text while tracking the 1-based source line number of every normalized char."""
    cleaned = text.replace("\u201c", '"').replace("\u201d", '"').replace("\u2019", "'")
    out_chars: list[str] = []
    out_lines: list[int] = []
    line_no = 1
    in_ws = True

    for ch in cleaned:
        if ch == "\n":
            if not in_ws and out_chars:
                out_chars.append(" ")
                out_lines.append(line_no)
                in_ws = True
            line_no += 1
        elif ch.isspace():
            if not in_ws and out_chars:
                out_chars.append(" ")
                out_lines.append(line_no)
                in_ws = True
        else:
            out_chars.append(ch)
            out_lines.append(line_no)
            in_ws = False

    if out_chars and out_chars[-1] == " ":
        out_chars.pop()
        out_lines.pop()

    return "".join(out_chars), out_lines


def find_quote_line_span(doc: Document, raw_quote: str) -> tuple[int, int] | None:
    """Return 1-based (line_start, line_end) if raw_quote exists literally in doc.text."""
    norm_quote = normalize_text(raw_quote)
    if not norm_quote:
        return None
    norm_doc, line_map = _normalize_with_line_map(doc.text)
    pos = norm_doc.find(norm_quote)
    if pos < 0:
        return None
    end_pos = pos + len(norm_quote) - 1
    return line_map[pos], line_map[end_pos]


def extract_anchors(question: str, explicit_anchors: tuple[str, ...] = ()) -> tuple[str, ...]:
    """Extract explicit, quoted, technical-ID, and non-cardinal numeric anchors from a question."""
    found: list[str] = []
    seen: set[str] = set()

    def _add(item: str) -> None:
        norm = item.strip()
        key = norm.lower()
        if norm and key not in seen:
            seen.add(key)
            found.append(norm)

    for anchor in explicit_anchors:
        _add(anchor)
    for quoted in _QUOTED_RE.findall(question):
        _add(quoted)
    for tech_id in _TECH_ID_RE.findall(question):
        _add(tech_id)

    ignored_cardinals = {m.lower() for m in _CARDINAL_Q_RE.findall(question)}
    for num in _STANDALONE_NUM_RE.findall(question):
        if num.lower() not in ignored_cardinals:
            _add(num)

    return tuple(found)


def extract_claim_grounding_tokens(statement: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Return (numeric_tokens, tech_id_tokens) asserted in a claim statement (including 1-digit constants)."""
    # Strip leading list numbering like "1. " or "2) " so outline bullets aren't treated as factual constants
    body = re.sub(r"^\s*\d+[.)]\s+", "", statement)
    nums: list[str] = []
    ids: list[str] = []
    seen_n: set[str] = set()
    seen_i: set[str] = set()

    for tech_id in _TECH_ID_RE.findall(body):
        clean = tech_id.strip()
        if clean and clean.lower() not in seen_i:
            seen_i.add(clean.lower())
            ids.append(clean)

    for num in _STANDALONE_NUM_RE.findall(body):
        clean = num.strip()
        digits_only = clean.replace(",", "").replace(".", "").replace("%", "")
        if len(digits_only) >= 1 and clean.lower() not in seen_n:
            seen_n.add(clean.lower())
            nums.append(clean)

    return tuple(nums), tuple(ids)


def _strip_numeric_commas(text: str) -> str:
    return re.sub(r"(?<=\d),(?=\d)", "", text)


def _token_present_in_evidence(
    token: str,
    evidence_blob_lower: str,
    verified_count: int,
    total_response_citations: int = 0,
) -> bool:
    """Check if a numeric/technical token appears as a standalone value in verified quotes (or matches citation cardinality)."""
    low = _strip_numeric_commas(token.lower().strip())
    norm_blob = _strip_numeric_commas(evidence_blob_lower)

    num_core = low[:-1] if low.endswith("%") else low
    if num_core.replace(".", "", 1).isdigit():
        # Match standalone number: never match '7' inside 'Orion-7', 'ERR_CB_ORION_703', or '72'
        if low.endswith("%"):
            pat = rf"(?<![a-z0-9_])(?<![a-z0-9]-){re.escape(num_core)}\s*%"
        else:
            pat = rf"(?<![a-z0-9_])(?<![a-z0-9]-){re.escape(num_core)}(?![a-z0-9_])"
        if re.search(pat, norm_blob):
            return True
    elif low in norm_blob:
        return True

    if low.isdigit():
        val = int(low)
        if verified_count >= 2 and val == verified_count:
            return True
        if total_response_citations >= 2 and val == total_response_citations:
            return True
    return False


def verify_citation(corpus: PackedCorpus, raw: RawCitation) -> VerifiedCitation:
    """Verify that a citation points to a real document and contains an exact verbatim quote."""
    if not raw.doc_id.strip():
        return VerifiedCitation(
            doc_id=raw.doc_id,
            page=raw.page,
            exact_quote=raw.exact_quote,
            verified=False,
            reason="Empty doc_id",
        )
    if not raw.exact_quote.strip():
        return VerifiedCitation(
            doc_id=raw.doc_id,
            page=raw.page,
            exact_quote=raw.exact_quote,
            verified=False,
            reason="Empty exact_quote",
        )

    doc = corpus.get_document(raw.doc_id, raw.page)
    if doc is None:
        raw_clean = raw.doc_id.strip().lstrip("./").replace("\\", "/")
        tail2 = "/".join(raw_clean.split("/")[-2:]) if "/" in raw_clean else raw_clean
        basename = raw_clean.rsplit("/", 1)[-1]
        candidates = list(
            dict.fromkeys(
                d.doc_id
                for d in corpus.documents
                if (tail2 and d.doc_id.endswith(tail2))
                or (basename and (d.doc_id == basename or d.doc_id.endswith("/" + basename)))
            )
        )
        hint = (
            f" (matching corpus doc_id: {', '.join(candidates[:4])})"
            if candidates
            else ""
        )
        return VerifiedCitation(
            doc_id=raw.doc_id,
            page=raw.page,
            exact_quote=raw.exact_quote,
            verified=False,
            reason=f"Document not found in corpus: {raw.doc_id} p.{raw.page}{hint}",
        )

    norm_quote = normalize_text(raw.exact_quote)
    if len(norm_quote) < 8:
        return VerifiedCitation(
            doc_id=doc.doc_id,
            page=doc.page,
            exact_quote=raw.exact_quote,
            verified=False,
            reason="Quote too short (< 8 chars) to verify provenance",
            doc_sha256=doc.sha256,
        )

    span = find_quote_line_span(doc, raw.exact_quote)
    if span is None:
        return VerifiedCitation(
            doc_id=doc.doc_id,
            page=doc.page,
            exact_quote=raw.exact_quote,
            verified=False,
            reason=f"Quote not found literally in {doc.doc_id} p.{doc.page}",
            doc_sha256=doc.sha256,
        )

    sup_by = corpus.get_active_superseding_doc(doc.doc_id) or ""
    return VerifiedCitation(
        doc_id=doc.doc_id,
        page=doc.page,
        exact_quote=raw.exact_quote,
        verified=True,
        reason="OK",
        line_start=span[0],
        line_end=span[1],
        doc_sha256=doc.sha256,
        superseded_by=sup_by,
    )


def _find_unacknowledged_supersessions(
    verified_cites: list[VerifiedCitation] | tuple[VerifiedCitation, ...],
    context_text: str = "",
) -> tuple[tuple[str, str], ...]:
    """Detect verified citations pointing to superseded docs when the active replacement doc was NOT cited.

     Note: If a superseded document contains multiple rules and ONLY some were overridden (e.g., Blue-Check
    dual approval remained unchanged while Sev-1 freeze was overridden), citing BOTH or citing a rule not
    contested is handled cleanly: if the model relies SOLELY on a superseded document for a claim/answer
    without also verifying/citing the superseding directive (unless the query explicitly asks about
    legacy/historical files), the Gate flags the supersession edge so Self-Repair checks the active directive!
    """
    if _HISTORICAL_QUERY_HINT_RE.search(context_text):
        return ()

    cited_doc_ids = {c.doc_id for c in verified_cites}
    ctx_low = context_text.lower()
    flagged: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()

    for c in verified_cites:
        if c.superseded_by and c.superseded_by not in cited_doc_ids:
            # Allow if the user explicitly named the legacy file path in the question
            if c.doc_id.lower() in ctx_low:
                continue
            pair = (c.doc_id, c.superseded_by)
            if pair not in seen:
                seen.add(pair)
                flagged.append(pair)
    return tuple(flagged)


def verify_claim(
    corpus: PackedCorpus,
    claim: RawClaim,
    enforce_value_grounding: bool = True,
    enforce_supersession: bool = True,
    question_context: str = "",
    total_response_citations: int = 0,
) -> VerifiedClaim:
    """Verify an individual atomic claim (quotes + supersession + numeric/identifier grounding)."""
    v_cites: list[VerifiedCitation] = []
    r_cites: list[VerifiedCitation] = []
    for raw in claim.citations:
        checked = verify_citation(corpus, raw)
        if checked.verified:
            v_cites.append(checked)
        else:
            r_cites.append(checked)

    m_verdict = claim.verdict.upper().strip()

    if m_verdict == "UNSUPPORTED":
        return VerifiedClaim(
            claim_id=claim.claim_id,
            statement=claim.statement,
            model_verdict=m_verdict,
            final_verdict="UNSUPPORTED",
            gate_passed=True,
            gate_override=False,
            verified_citations=tuple(v_cites),
            rejected_citations=tuple(r_cites),
            reason="Confirmed unsupported (no evidence claimed).",
        )

    if not v_cites:
        reasons = "; ".join(c.reason for c in r_cites) or "Zero citations supplied"
        return VerifiedClaim(
            claim_id=claim.claim_id,
            statement=claim.statement,
            model_verdict=m_verdict,
            final_verdict="UNSUPPORTED",
            gate_passed=False,
            gate_override=True,
            verified_citations=(),
            rejected_citations=tuple(r_cites),
            reason=f"Gate blocked {m_verdict} claim: {reasons}",
        )

    if m_verdict == "CONTRADICTED":
        return VerifiedClaim(
            claim_id=claim.claim_id,
            statement=claim.statement,
            model_verdict=m_verdict,
            final_verdict="CONTRADICTED",
            gate_passed=True,
            gate_override=False,
            verified_citations=tuple(v_cites),
            rejected_citations=tuple(r_cites),
            reason="Contradiction backed by verified verbatim corpus quote.",
        )

    # Check Supersession Graph on SUPPORTED claims
    if enforce_supersession:
        stale_edges = _find_unacknowledged_supersessions(v_cites, context_text=question_context)
        if stale_edges:
            desc = ", ".join(f"{old} -> superseded by {new}" for old, new in stale_edges)
            return VerifiedClaim(
                claim_id=claim.claim_id,
                statement=claim.statement,
                model_verdict=m_verdict,
                final_verdict="UNSUPPORTED",
                gate_passed=False,
                gate_override=True,
                verified_citations=tuple(v_cites),
                rejected_citations=tuple(r_cites),
                superseded_sources=stale_edges,
                reason=f"Cited superseded source without active directive verification ({desc})",
            )

    # Check numeric (strictly in quote) & technical ID (in quote or cited doc)
    ungrounded: tuple[str, ...] = ()
    if enforce_value_grounding:
        quote_blob = " ".join(
            f"{c.doc_id} {normalize_text(c.exact_quote)}" for c in v_cites
        ).lower()
        cited_docs_blob = quote_blob + " " + " ".join(
            normalize_text(d.text).lower()
            for c in v_cites
            for d in [corpus.get_document(c.doc_id, c.page)]
            if d is not None
        )
        req_nums, req_ids = extract_claim_grounding_tokens(claim.statement)
        question_cardinals = {m.lower() for m in _CARDINAL_Q_RE.findall(question_context)}
        missing_nums = [
            tok
            for tok in req_nums
            if tok.lower() not in question_cardinals
            and not _token_present_in_evidence(
                tok,
                quote_blob,
                len(v_cites),
                total_response_citations=total_response_citations,
            )
        ]
        missing_ids = [
            tok for tok in req_ids if tok.lower() not in cited_docs_blob
        ]
        ungrounded = tuple(missing_nums + missing_ids)

    if ungrounded:
        return VerifiedClaim(
            claim_id=claim.claim_id,
            statement=claim.statement,
            model_verdict=m_verdict,
            final_verdict="UNSUPPORTED",
            gate_passed=False,
            gate_override=True,
            verified_citations=tuple(v_cites),
            rejected_citations=tuple(r_cites),
            ungrounded_values=ungrounded,
            reason=f"Claim asserts ungrounded value(s) absent from its verified quotes: {', '.join(ungrounded)}",
        )

    return VerifiedClaim(
        claim_id=claim.claim_id,
        statement=claim.statement,
        model_verdict=m_verdict,
        final_verdict="VERIFIED",
        gate_passed=True,
        gate_override=False,
        verified_citations=tuple(v_cites),
        rejected_citations=tuple(r_cites),
        reason="OK",
    )


def evaluate_response(
    corpus: PackedCorpus,
    question: str,
    response: EngineResponse,
    explicit_anchors: tuple[str, ...] = (),
    enforce_value_grounding: bool = True,
    enforce_supersession: bool = True,
    repair_attempts: int = 0,
) -> GateVerdict:
    """Apply deterministic Evidence Gate rules (claim-level + supersession + numeric + anchors)."""
    effective_claims: tuple[RawClaim, ...]
    if response.claims:
        effective_claims = response.claims
    elif response.answered and (response.citations or response.answer):
        effective_claims = (
            RawClaim(
                claim_id="CLM-1",
                statement=response.answer,
                verdict="SUPPORTED",
                citations=response.citations,
            ),
        )
    else:
        effective_claims = ()

    verified_cites: list[VerifiedCitation] = []
    rejected_cites: list[VerifiedCitation] = []
    seen_v: set[tuple[str, int, str]] = set()
    seen_r: set[tuple[str, int, str]] = set()

    all_raw_cites = list(response.citations) + [
        c for clm in effective_claims for c in clm.citations
    ]
    for raw in all_raw_cites:
        checked = verify_citation(corpus, raw)
        key = (checked.doc_id, checked.page, normalize_text(checked.exact_quote))
        if checked.verified:
            if key not in seen_v:
                seen_v.add(key)
                verified_cites.append(checked)
        else:
            if key not in seen_r:
                seen_r.add(key)
                rejected_cites.append(checked)

    if not response.answered:
        return GateVerdict(
            status=GateStatus.REFUSED_MODEL_DECLINED,
            answered=False,
            answer="Refused: the model found insufficient evidence in the corpus to answer.",
            verified_citations=tuple(verified_cites),
            rejected_citations=tuple(rejected_cites),
            repair_attempts=repair_attempts,
            explanation=response.answer or "Model declined to answer.",
            usage=response.usage,
            model=response.model,
        )

    if not all_raw_cites:
        return GateVerdict(
            status=GateStatus.REFUSED_NO_EVIDENCE,
            answered=False,
            answer="Refused: the model returned an answer with zero citations.",
            repair_attempts=repair_attempts,
            explanation="Deterministic gate requires at least one verified verbatim citation.",
            usage=response.usage,
            model=response.model,
        )

    if not verified_cites:
        reasons = "; ".join(c.reason for c in rejected_cites)
        return GateVerdict(
            status=GateStatus.REFUSED_HALLUCINATED_QUOTES,
            answered=False,
            answer="Refused: all citations failed literal verification against the source corpus.",
            verified_citations=(),
            rejected_citations=tuple(rejected_cites),
            repair_attempts=repair_attempts,
            explanation=reasons,
            usage=response.usage,
            model=response.model,
        )

    # Global Supersession check across the response's verified citations
    if enforce_supersession:
        global_stale = _find_unacknowledged_supersessions(verified_cites, context_text=question)
        if global_stale:
            desc = "; ".join(f"'{old}' is superseded by '{new}'" for old, new in global_stale)
            return GateVerdict(
                status=GateStatus.REFUSED_SUPERSEDED_SOURCE,
                answered=False,
                answer=f"Refused: response relies on superseded document(s) without consulting active replacement ({desc}).",
                verified_citations=tuple(verified_cites),
                rejected_citations=tuple(rejected_cites),
                superseded_sources=global_stale,
                repair_attempts=repair_attempts,
                explanation=f"Supersession Graph violation: {desc}",
                usage=response.usage,
                model=response.model,
            )

    v_claims: list[VerifiedClaim] = []
    r_claims: list[VerifiedClaim] = []
    all_ungrounded: list[str] = []
    all_stale: list[tuple[str, str]] = []

    for clm in effective_claims:
        vc = verify_claim(
            corpus,
            clm,
            enforce_value_grounding=enforce_value_grounding,
            # Global supersession was already checked across the combined response citations above
            enforce_supersession=False,
            question_context=question,
            total_response_citations=len(verified_cites),
        )
        if vc.gate_passed:
            v_claims.append(vc)
        else:
            r_claims.append(vc)
            for uv in vc.ungrounded_values:
                if uv not in all_ungrounded:
                    all_ungrounded.append(uv)
            for st in vc.superseded_sources:
                if st not in all_stale:
                    all_stale.append(st)

    if all_ungrounded:
        return GateVerdict(
            status=GateStatus.REFUSED_UNGROUNDED_VALUES,
            answered=False,
            answer=(
                "Refused: answer asserts specific numbers or identifiers not present in verified quotes: "
                + ", ".join(all_ungrounded)
            ),
            verified_citations=tuple(verified_cites),
            rejected_citations=tuple(rejected_cites),
            verified_claims=tuple(v_claims),
            rejected_claims=tuple(r_claims),
            ungrounded_values=tuple(all_ungrounded),
            repair_attempts=repair_attempts,
            explanation="Prevents claim-to-quote value drift (e.g. claiming 999h while citing 72h).",
            usage=response.usage,
            model=response.model,
        )

    if r_claims:
        reasons = "; ".join(c.reason for c in r_claims)
        return GateVerdict(
            status=GateStatus.REFUSED_HALLUCINATED_QUOTES,
            answered=False,
            answer="Refused: one or more atomic claims lacked verified verbatim citations.",
            verified_citations=tuple(verified_cites),
            rejected_citations=tuple(rejected_cites),
            verified_claims=tuple(v_claims),
            rejected_claims=tuple(r_claims),
            repair_attempts=repair_attempts,
            explanation=reasons,
            usage=response.usage,
            model=response.model,
        )

    anchors = extract_anchors(question, explicit_anchors)
    if anchors:
        evidence_blob = " ".join(
            f"{c.doc_id} {normalize_text(c.exact_quote)}" for c in verified_cites
        ).lower()
        cited_docs_text = " ".join(
            normalize_text(d.text).lower()
            for c in verified_cites
            for d in [corpus.get_document(c.doc_id, c.page)]
            if d is not None
        )
        missing: list[str] = []
        for a in anchors:
            alow = a.lower()
            is_year = bool(re.fullmatch(r"(?:19|20)\d{2}", a))
            if _STANDALONE_NUM_RE.fullmatch(a) and not is_year:
                if not _token_present_in_evidence(
                    a,
                    evidence_blob,
                    len(verified_cites),
                    total_response_citations=len(verified_cites),
                ):
                    missing.append(a)
            else:
                if alow not in evidence_blob and alow not in cited_docs_text:
                    missing.append(a)
        if missing:
            missing_tuple = tuple(missing)
            return GateVerdict(
                status=GateStatus.REFUSED_MISSING_ANCHORS,
                answered=False,
                answer=(
                    "Refused: verified quotes do not contain required question anchors: "
                    + ", ".join(missing_tuple)
                ),
                verified_citations=tuple(verified_cites),
                rejected_citations=tuple(rejected_cites),
                verified_claims=tuple(v_claims),
                rejected_claims=tuple(r_claims),
                missing_anchors=missing_tuple,
                repair_attempts=repair_attempts,
                explanation=(
                    "Prevents adjacent-section confusion (e.g., answering from 24h section "
                    "when question pinned 48h)."
                ),
                usage=response.usage,
                model=response.model,
            )

    return GateVerdict(
        status=GateStatus.VERIFIED,
        answered=True,
        answer=response.answer,
        verified_citations=tuple(verified_cites),
        rejected_citations=tuple(rejected_cites),
        verified_claims=tuple(v_claims),
        rejected_claims=(),
        repair_attempts=repair_attempts,
        explanation="All gate checks passed (provenance + line span + supersession graph + numeric grounding + anchors).",
        usage=response.usage,
        model=response.model,
    )
