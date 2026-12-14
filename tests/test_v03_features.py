"""Tests for v0.3 features: Supersession Graph, Zero-Leakage Benchmark Oracle, PR Diff Audit, and MCP Server."""

import io
import json
from pathlib import Path

from contextmax_gate import (
    ContextMaxAssistant,
    EngineResponse,
    GateStatus,
    MCPServer,
    PackedCorpus,
    RawCitation,
    RawClaim,
    TokenUsage,
    audit_git_diff,
    pack_directory,
)

ROOT = Path(__file__).resolve().parent.parent
CORPUS_DIR = ROOT / "examples" / "incident_corpus"
CASES_PATH = ROOT / "examples" / "cases.json"


def test_cases_json_has_zero_oracle_anchor_leakage() -> None:
    """Guarantees benchmark integrity: zero answer hints are passed via case['anchors']."""
    cases = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    assert len(cases) >= 8
    for c in cases:
        assert c.get("anchors") == [], f"Oracle leakage detected in {c['case_id']}: {c.get('anchors')}"


def test_packer_detects_supersession_edges() -> None:
    corpus = pack_directory(CORPUS_DIR)
    assert corpus.get_active_superseding_doc("policies/sla_escalation.md") == "governance/directive_2026_q4.md"
    assert corpus.get_active_superseding_doc("config/limits.json") == "governance/directive_2026_q4.md"
    assert corpus.get_active_superseding_doc("architecture/services.md") is None


class StaleSourceThenRepairStub:
    """Round 0 cites the real but superseded 2024 file (72h); Round 1 repairs using active 2026 directive (120h)."""

    def __init__(self) -> None:
        self.repairs = 0

    def ask(
        self,
        corpus: PackedCorpus,
        question: str,
        anchors: tuple[str, ...] = (),
    ) -> EngineResponse:
        return EngineResponse(
            answered=True,
            answer="The deployment freeze lasts 72 hours.",
            citations=(
                RawCitation(
                    doc_id="policies/sla_escalation.md",
                    page=1,
                    exact_quote="triggers an automatic deployment freeze for 72 hours.",
                ),
            ),
            usage=TokenUsage(prompt_tokens=200_000, cached_tokens=0, completion_tokens=80, cost_usd=0.02004),
        )

    def repair_ask(
        self,
        corpus: PackedCorpus,
        question: str,
        previous_response: EngineResponse,
        gate_feedback: str,
        anchors: tuple[str, ...] = (),
    ) -> EngineResponse:
        self.repairs += 1
        assert "REFUSED_SUPERSEDED_SOURCE" in gate_feedback
        assert "governance/directive_2026_q4.md" in gate_feedback
        return EngineResponse(
            answered=True,
            answer="Under active directive GOV-2026-09, the deployment freeze lasts 120 hours.",
            citations=(
                RawCitation(
                    doc_id="governance/directive_2026_q4.md",
                    page=1,
                    exact_quote="Following any retry-window **Sev-1** breach, the mandatory automatic deployment freeze is extended from the legacy 2024 duration to **120 hours**.",
                ),
            ),
            usage=TokenUsage(prompt_tokens=200_150, cached_tokens=199_800, completion_tokens=95, cost_usd=0.00208),
        )


def test_supersession_gate_blocks_stale_2024_citation_and_self_repairs() -> None:
    corpus = pack_directory(CORPUS_DIR)

    # Without repair: blocked deterministically as REFUSED_SUPERSEDED_SOURCE
    no_repair = ContextMaxAssistant(corpus, StaleSourceThenRepairStub(), max_repairs=0).ask(
        "Under current active rules, how many hours is the Sev-1 deployment freeze?"
    )
    assert no_repair.answered is False
    assert no_repair.status == GateStatus.REFUSED_SUPERSEDED_SOURCE

    # With repair: self-corrects to active 2026 directive (120 hours) over hot cache
    stub = StaleSourceThenRepairStub()
    repaired = ContextMaxAssistant(corpus, stub, max_repairs=1).ask(
        "Under current active rules, how many hours is the Sev-1 deployment freeze?"
    )
    assert stub.repairs == 1
    assert repaired.answered is True
    assert repaired.status == GateStatus.VERIFIED
    assert "120 hours" in repaired.answer
    assert repaired.usage.cached_tokens == 199_800


def test_supersession_gate_allows_explicit_legacy_query() -> None:
    corpus = pack_directory(CORPUS_DIR)
    verdict = ContextMaxAssistant(corpus, StaleSourceThenRepairStub(), max_repairs=0).ask(
        "What did the legacy 2024 baseline state for the deployment freeze?"
    )
    assert verdict.answered is True
    assert verdict.status == GateStatus.VERIFIED


class DiffAuditStub:
    def audit_diff(self, corpus: PackedCorpus, diff_text: str, repair_feedback: str = "") -> EngineResponse:
        return EngineResponse(
            answered=True,
            answer="PR introduces 2 compliance regressions and 1 aligned token constant.",
            claims=(
                RawClaim(
                    claim_id="DIFF-1",
                    statement="In config/limits.json, setting deployment_freeze_hours_on_sev1 to 72 violates active directive GOV-2026-09 (120 hours).",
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
                    statement="In architecture/services.md, disabling fips_140_3_enforced on billing-core violates its production mandate.",
                    verdict="CONTRADICTED",
                    citations=(
                        RawCitation(
                            doc_id="architecture/services.md",
                            page=1,
                            exact_quote="`billing-core`: primary payment ledger in `us-east-1`; sets `fips_140_3_enforced: true`",
                        ),
                    ),
                ),
                RawClaim(
                    claim_id="DIFF-3",
                    statement='In services/circuit_breaker.py, setting READ_ONLY_EXIT_TOKEN to "Blue-Check" matches the active dual-approval sign-off token.',
                    verdict="SUPPORTED",
                    citations=(
                        RawCitation(
                            doc_id="governance/directive_2026_q4.md",
                            page=1,
                            exact_quote="Dual-approval authority for the **Blue-Check** sign-off token (`On-Call Lead` and `Risk Officer`) remains unchanged.",
                        ),
                    ),
                ),
            ),
        )


def test_audit_git_diff_verifies_pr_regressions() -> None:
    corpus = pack_directory(CORPUS_DIR)
    diff_text = (ROOT / "examples" / "sample_pr_regression.diff").read_text(encoding="utf-8")
    rep = audit_git_diff(corpus, DiffAuditStub(), diff_text=diff_text, diff_name="pr_42.diff")
    assert rep.audit_kind == "git_diff"
    assert rep.contradicted_count == 2
    assert rep.verified_count == 1
    assert rep.gate_overrides_count == 0


def test_mcp_server_jsonrpc_lifecycle() -> None:
    server = MCPServer(engine_factory=lambda: StaleSourceThenRepairStub())
    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "contextmax_pack_info",
                "arguments": {"corpus_dir": str(CORPUS_DIR)},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "contextmax_ask_verified",
                "arguments": {
                    "corpus_dir": str(CORPUS_DIR),
                    "question": "Under current active rules, how many hours is the Sev-1 freeze?",
                },
            },
        },
    ]
    in_buf = io.StringIO("\n".join(json.dumps(r) for r in requests) + "\n")
    out_buf = io.StringIO()
    server.serve_stdio(in_stream=in_buf, out_stream=out_buf)

    responses = [json.loads(line) for line in out_buf.getvalue().splitlines() if line.strip()]
    assert len(responses) == 4  # notification produced no response
    assert responses[0]["result"]["serverInfo"]["version"] == "0.5.0"
    tool_names = [t["name"] for t in responses[1]["result"]["tools"]]
    assert "contextmax_audit_diff" in tool_names

    pack_info = json.loads(responses[2]["result"]["content"][0]["text"])
    assert pack_info["documents_packed"] == 14
    assert len(pack_info["supersession_edges"]) >= 3

    ask_info = json.loads(responses[3]["result"]["content"][0]["text"])
    assert ask_info["status"] == "VERIFIED"
    assert ask_info["repairs"] == 1
