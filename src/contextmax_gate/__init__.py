"""Public package exports for contextmax-evidence-gate v0.4."""

from contextmax_gate.audit import audit_document, audit_git_diff, extract_diff_modified_files
from contextmax_gate.benchmark import (
    BenchmarkReport,
    ChunkingTopKBaseline,
    OkapiBM25Baseline,
    run_benchmark,
)
from contextmax_gate.gate import (
    evaluate_response,
    extract_anchors,
    extract_claim_grounding_tokens,
    find_quote_line_span,
    verify_citation,
    verify_claim,
)
from contextmax_gate.html_report import (
    render_audit_html,
    render_benchmark_html,
    render_verdict_html,
)
from contextmax_gate.mcp_server import MCPServer
from contextmax_gate.packer import (
    SAVANT_CONTEXT_LIMIT,
    estimate_tokens,
    extract_supersession_edges,
    load_documents,
    pack_directory,
    pack_documents,
)
from contextmax_gate.pipeline import ContextMaxAssistant, build_gate_feedback
from contextmax_gate.ports import ReasoningEngine
from contextmax_gate.savant_client import SubQSavantClient
from contextmax_gate.studio import serve_studio
from contextmax_gate.types import (
    AuditReport,
    BenchmarkRow,
    ClaimVerdictType,
    Document,
    EngineResponse,
    EvaluationCase,
    GateStatus,
    GateVerdict,
    PackedCorpus,
    RawCitation,
    RawClaim,
    TokenUsage,
    VerifiedCitation,
    VerifiedClaim,
)

__all__ = [
    "AuditReport",
    "BenchmarkReport",
    "BenchmarkRow",
    "ChunkingTopKBaseline",
    "ClaimVerdictType",
    "ContextMaxAssistant",
    "Document",
    "EngineResponse",
    "EvaluationCase",
    "GateStatus",
    "GateVerdict",
    "MCPServer",
    "OkapiBM25Baseline",
    "PackedCorpus",
    "RawCitation",
    "RawClaim",
    "ReasoningEngine",
    "SAVANT_CONTEXT_LIMIT",
    "SubQSavantClient",
    "TokenUsage",
    "VerifiedCitation",
    "VerifiedClaim",
    "audit_document",
    "audit_git_diff",
    "build_gate_feedback",
    "estimate_tokens",
    "evaluate_response",
    "extract_anchors",
    "extract_claim_grounding_tokens",
    "extract_diff_modified_files",
    "extract_supersession_edges",
    "find_quote_line_span",
    "load_documents",
    "pack_directory",
    "pack_documents",
    "render_audit_html",
    "render_benchmark_html",
    "render_verdict_html",
    "run_benchmark",
    "serve_studio",
    "verify_citation",
    "verify_claim",
]
