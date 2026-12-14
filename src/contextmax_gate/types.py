"""Core immutable types and status enums for contextmax-evidence-gate v0.3."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class GateStatus(str, Enum):
    """Deterministic outcome of the Evidence Gate."""

    VERIFIED = "VERIFIED"
    REFUSED_NO_EVIDENCE = "REFUSED_NO_EVIDENCE"
    REFUSED_HALLUCINATED_QUOTES = "REFUSED_HALLUCINATED_QUOTES"
    REFUSED_UNGROUNDED_VALUES = "REFUSED_UNGROUNDED_VALUES"
    REFUSED_SUPERSEDED_SOURCE = "REFUSED_SUPERSEDED_SOURCE"
    REFUSED_MISSING_ANCHORS = "REFUSED_MISSING_ANCHORS"
    REFUSED_MODEL_DECLINED = "REFUSED_MODEL_DECLINED"


class ClaimVerdictType(str, Enum):
    """Classification for atomic claims in Q&A, Document Audit, and PR Diff Audit modes."""

    SUPPORTED = "SUPPORTED"
    CONTRADICTED = "CONTRADICTED"
    UNSUPPORTED = "UNSUPPORTED"


@dataclass(frozen=True)
class Document:
    """Single addressable unit in the packed corpus with SHA-256 provenance."""

    doc_id: str
    page: int
    text: str
    source_type: str = "text"
    sha256: str = ""

    def short_sha(self) -> str:
        return self.sha256[:12] if self.sha256 else "unhashed"

    def cite_label(self) -> str:
        return f"{self.doc_id} p.{self.page}"


@dataclass(frozen=True)
class PackedCorpus:
    """Full corpus packed for 4M-token context reasoning with deterministic supersession graph."""

    documents: tuple[Document, ...]
    prompt_text: str
    estimated_tokens: int
    total_chars: int
    skipped_files: tuple[str, ...] = ()
    # Pairs of (superseded_doc_id, superseding_active_doc_id)
    supersession_edges: tuple[tuple[str, str], ...] = ()

    def get_document(self, doc_id: str, page: int = 1) -> Document | None:
        """Look up an exact (doc_id, page) document, falling back to unique doc_id match."""
        clean_id = doc_id.strip().lstrip("./")
        exact = next(
            (d for d in self.documents if d.doc_id == clean_id and d.page == page),
            None,
        )
        if exact is not None:
            return exact
        matches = [d for d in self.documents if d.doc_id == clean_id]
        if len(matches) == 1:
            return matches[0]
        return None

    def get_active_superseding_doc(self, doc_id: str) -> str | None:
        """Follow supersession_edges transitively (cycle-safe) to find the active replacement doc."""
        edge_map = dict(self.supersession_edges)
        curr = doc_id.strip().lstrip("./")
        if curr not in edge_map:
            return None
        visited: set[str] = {curr}
        while curr in edge_map:
            nxt = edge_map[curr]
            if nxt in visited:
                break
            visited.add(nxt)
            curr = nxt
        return curr


@dataclass(frozen=True)
class RawCitation:
    """Citation proposed by the reasoning model (untrusted until gated)."""

    doc_id: str
    page: int
    exact_quote: str


@dataclass(frozen=True)
class VerifiedCitation:
    """Citation verified against the packed corpus with exact 1-based line coordinates."""

    doc_id: str
    page: int
    exact_quote: str
    verified: bool
    reason: str = "OK"
    line_start: int = 0
    line_end: int = 0
    doc_sha256: str = ""
    superseded_by: str = ""

    def cite_label(self) -> str:
        if self.line_start > 0:
            if self.line_end > self.line_start:
                return f"{self.doc_id}:L{self.line_start}-L{self.line_end}"
            return f"{self.doc_id}:L{self.line_start}"
        return f"{self.doc_id} p.{self.page}"


@dataclass(frozen=True)
class RawClaim:
    """Atomic claim proposed by the model with its supporting/contradicting citations."""

    claim_id: str
    statement: str
    verdict: str = "SUPPORTED"
    citations: tuple[RawCitation, ...] = ()
    explanation: str = ""


@dataclass(frozen=True)
class VerifiedClaim:
    """Atomic claim after zero-trust verification of quotes, supersession, and numeric values."""

    claim_id: str
    statement: str
    model_verdict: str
    final_verdict: str  # VERIFIED | CONTRADICTED | UNSUPPORTED
    gate_passed: bool
    gate_override: bool = False
    verified_citations: tuple[VerifiedCitation, ...] = ()
    rejected_citations: tuple[VerifiedCitation, ...] = ()
    ungrounded_values: tuple[str, ...] = ()
    superseded_sources: tuple[tuple[str, str], ...] = ()
    reason: str = "OK"


@dataclass(frozen=True)
class TokenUsage:
    """Token counts and USD cost across one or more engine calls."""

    prompt_tokens: int = 0
    cached_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: float = 0.0

    def __add__(self, other: TokenUsage) -> TokenUsage:
        return TokenUsage(
            prompt_tokens=self.prompt_tokens + other.prompt_tokens,
            cached_tokens=self.cached_tokens + other.cached_tokens,
            completion_tokens=self.completion_tokens + other.completion_tokens,
            cost_usd=round(self.cost_usd + other.cost_usd, 6),
            latency_ms=round(self.latency_ms + other.latency_ms, 2),
        )

    @property
    def cache_hit_ratio(self) -> float:
        if self.prompt_tokens <= 0:
            return 0.0
        return self.cached_tokens / self.prompt_tokens


@dataclass(frozen=True)
class EngineResponse:
    """Raw structured response returned by a ReasoningEngine."""

    answered: bool
    answer: str
    citations: tuple[RawCitation, ...] = ()
    claims: tuple[RawClaim, ...] = ()
    reasoning_notes: str = ""
    usage: TokenUsage = field(default_factory=TokenUsage)
    model: str = "unknown"


@dataclass(frozen=True)
class GateVerdict:
    """Final verified Q&A output after passing through the Deterministic Evidence Gate."""

    status: GateStatus
    answered: bool
    answer: str
    verified_citations: tuple[VerifiedCitation, ...] = ()
    rejected_citations: tuple[VerifiedCitation, ...] = ()
    verified_claims: tuple[VerifiedClaim, ...] = ()
    rejected_claims: tuple[VerifiedClaim, ...] = ()
    missing_anchors: tuple[str, ...] = ()
    ungrounded_values: tuple[str, ...] = ()
    superseded_sources: tuple[tuple[str, str], ...] = ()
    repair_attempts: int = 0
    explanation: str = ""
    usage: TokenUsage = field(default_factory=TokenUsage)
    model: str = "unknown"


@dataclass(frozen=True)
class AuditReport:
    """Full document or git-diff compliance audit report against a 4M corpus."""

    draft_name: str
    claims: tuple[VerifiedClaim, ...]
    audit_kind: str = "document"  # "document" | "git_diff"
    repair_attempts: int = 0
    usage: TokenUsage = field(default_factory=TokenUsage)
    model: str = "unknown"
    corpus_docs: int = 0
    corpus_tokens: int = 0

    @property
    def verified_count(self) -> int:
        return sum(1 for c in self.claims if c.final_verdict == "VERIFIED")

    @property
    def contradicted_count(self) -> int:
        return sum(1 for c in self.claims if c.final_verdict == "CONTRADICTED")

    @property
    def unsupported_count(self) -> int:
        return sum(1 for c in self.claims if c.final_verdict == "UNSUPPORTED")

    @property
    def gate_overrides_count(self) -> int:
        return sum(1 for c in self.claims if c.gate_override)


@dataclass(frozen=True)
class EvaluationCase:
    """Zero-leakage acceptance test case: question + private ground-truth oracle."""

    case_id: str
    question: str
    category: str
    expects_answer: bool
    expected_docs: tuple[str, ...] = ()
    # NOTE: anchors are optional question-derived constraints ONLY (never answer hints).
    anchors: tuple[str, ...] = ()
    expected_substrings: tuple[str, ...] = ()
    forbidden_substrings: tuple[str, ...] = ()


@dataclass(frozen=True)
class BenchmarkRow:
    """Single row of benchmark comparison output."""

    case_id: str
    category: str
    mode: str
    passed: bool
    answered: bool
    status: str
    verified_count: int
    rejected_count: int
    repairs: int = 0
    prompt_tokens: int = 0
    cached_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: float = 0.0
    notes: str = ""
