"""Self-contained, XSS-safe dark-mode HTML report generator for Q&A, Audits, and Benchmarks."""

from __future__ import annotations

import html

from contextmax_gate.benchmark import BenchmarkReport
from contextmax_gate.types import AuditReport, GateVerdict, PackedCorpus, VerifiedCitation

_CSS = """
:root {
  --bg: #0b0f17; --panel: #131a26; --border: #233044; --text: #e6edf7; --muted: #8b9bb4;
  --ok: #10b981; --ok-bg: rgba(16,185,129,0.12);
  --warn: #f59e0b; --warn-bg: rgba(245,158,11,0.12);
  --err: #ef4444; --err-bg: rgba(239,68,68,0.12);
  --accent: #38bdf8;
}
* { box-sizing: border-box; }
body {
  margin: 0; padding: 32px; background: var(--bg); color: var(--text);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  line-height: 1.55;
}
.container { max-width: 1120px; margin: 0 auto; }
header { border-bottom: 1px solid var(--border); padding-bottom: 18px; margin-bottom: 24px; }
h1 { margin: 0 0 6px 0; font-size: 1.65rem; letter-spacing: -0.02em; }
.subtitle { color: var(--muted); font-size: 0.95rem; }
.kpis { display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 14px; margin-bottom: 24px; }
.kpi { background: var(--panel); border: 1px solid var(--border); border-radius: 10px; padding: 14px 16px; }
.kpi-label { color: var(--muted); font-size: 0.78rem; text-transform: uppercase; letter-spacing: 0.05em; }
.kpi-val { font-size: 1.35rem; font-weight: 700; margin-top: 4px; color: var(--text); }
.card { background: var(--panel); border: 1px solid var(--border); border-radius: 10px; padding: 18px 20px; margin-bottom: 16px; }
.badge {
  display: inline-block; padding: 3px 10px; border-radius: 999px; font-size: 0.75rem;
  font-weight: 700; letter-spacing: 0.04em; text-transform: uppercase;
}
.b-ok { color: var(--ok); background: var(--ok-bg); border: 1px solid rgba(16,185,129,0.35); }
.b-warn { color: var(--warn); background: var(--warn-bg); border: 1px solid rgba(245,158,11,0.35); }
.b-err { color: var(--err); background: var(--err-bg); border: 1px solid rgba(239,68,68,0.35); }
code, pre { font-family: "JetBrains Mono", Consolas, monospace; font-size: 0.86rem; }
.quote {
  margin-top: 10px; padding: 10px 14px; background: #0e1420; border-left: 3px solid var(--accent);
  border-radius: 6px; color: #cbd5e1;
}
.cite-meta { font-size: 0.8rem; color: var(--accent); margin-bottom: 4px; font-family: Consolas, monospace; }
table { width: 100%; border-collapse: collapse; font-size: 0.88rem; }
th, td { text-align: left; padding: 10px 12px; border-bottom: 1px solid var(--border); vertical-align: top; }
th { color: var(--muted); font-weight: 600; font-size: 0.78rem; text-transform: uppercase; }
"""


def _esc(val: object) -> str:
    return html.escape(str(val), quote=True)


def _badge(status: str) -> str:
    up = status.upper()
    if up in ("VERIFIED", "PASS", "SUPPORTED", "EVIDENCE_FOUND"):
        cls = "b-ok"
    elif up in ("CONTRADICTED",):
        cls = "b-warn"
    else:
        cls = "b-err"
    return f'<span class="badge {cls}">{_esc(status)}</span>'


def _render_citations(cites: tuple[VerifiedCitation, ...]) -> str:
    if not cites:
        return ""
    blocks: list[str] = []
    for c in cites:
        sha_tag = f" · sha256:{c.doc_sha256[:10]}" if c.doc_sha256 else ""
        blocks.append(
            f'<div class="quote">'
            f'<div class="cite-meta">{_esc(c.cite_label())}{_esc(sha_tag)}</div>'
            f'"{_esc(c.exact_quote)}"'
            f"</div>"
        )
    return "".join(blocks)


def _wrap_page(title: str, subtitle: str, body_html: str) -> str:
    return (
        "<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\">"
        f"<title>{_esc(title)}</title><style>{_CSS}</style></head><body>"
        "<div class=\"container\"><header>"
        f"<h1>{_esc(title)}</h1><div class=\"subtitle\">{_esc(subtitle)}</div>"
        f"</header>{body_html}</div></body></html>"
    )


def render_verdict_html(verdict: GateVerdict, question: str, corpus: PackedCorpus) -> str:
    cache_pct = verdict.usage.cache_hit_ratio * 100.0
    kpis = (
        '<div class="kpis">'
        f'<div class="kpi"><div class="kpi-label">Gate Verdict</div><div class="kpi-val">{_badge(verdict.status.value)}</div></div>'
        f'<div class="kpi"><div class="kpi-label">Corpus Packed</div><div class="kpi-val">{len(corpus.documents):,} docs · {corpus.estimated_tokens:,} tok</div></div>'
        f'<div class="kpi"><div class="kpi-label">Savant Prefix Cache</div><div class="kpi-val">{verdict.usage.cached_tokens:,} tok ({cache_pct:.0f}%)</div></div>'
        f'<div class="kpi"><div class="kpi-label">Self-Repairs / Cost</div><div class="kpi-val">{verdict.repair_attempts} · ${verdict.usage.cost_usd:.5f}</div></div>'
        "</div>"
    )
    card = (
        '<div class="card">'
        f"<div><strong>Question:</strong> {_esc(question)}</div>"
        f"<p><strong>Verified Answer:</strong> {_esc(verdict.answer)}</p>"
        f"{_render_citations(verdict.verified_citations)}"
        "</div>"
    )
    return _wrap_page(
        "ContextMax Evidence Gate · Q&A Verdict",
        f"Model: {verdict.model} · Deterministic Zero-Trust Verification",
        kpis + card,
    )


def render_audit_html(report: AuditReport) -> str:
    cache_pct = report.usage.cache_hit_ratio * 100.0
    kpis = (
        '<div class="kpis">'
        f'<div class="kpi"><div class="kpi-label">Corpus Scope</div><div class="kpi-val">{report.corpus_docs:,} docs · {report.corpus_tokens:,} tok</div></div>'
        f'<div class="kpi"><div class="kpi-label">Verified Claims</div><div class="kpi-val" style="color:var(--ok)">{report.verified_count} / {len(report.claims)}</div></div>'
        f'<div class="kpi"><div class="kpi-label">Contradicted / Unsupported</div><div class="kpi-val" style="color:var(--err)">{report.contradicted_count} / {report.unsupported_count}</div></div>'
        f'<div class="kpi"><div class="kpi-label">Prefix Cache / Cost</div><div class="kpi-val">{cache_pct:.0f}% · ${report.usage.cost_usd:.5f}</div></div>'
        "</div>"
    )
    cards: list[str] = []
    for clm in report.claims:
        override_note = (
            f' <span class="badge b-err">GATE OVERRIDE ({_esc(clm.reason)})</span>'
            if clm.gate_override
            else ""
        )
        cards.append(
            '<div class="card">'
            f"<div>{_badge(clm.final_verdict)}{override_note} <code>{_esc(clm.claim_id)}</code></div>"
            f"<p style=\"margin:8px 0\">{_esc(clm.statement)}</p>"
            f'<div class="subtitle">{_esc(clm.reason)}</div>'
            f"{_render_citations(clm.verified_citations)}"
            "</div>"
        )
    title_prefix = (
        "Pull Request Git Diff Audit" if report.audit_kind == "git_diff" else "Compliance & Fact Audit"
    )
    return _wrap_page(
        f"{title_prefix} · {report.draft_name}",
        f"Audited against {report.corpus_docs:,} files ({report.corpus_tokens:,} est. tokens) with {report.model} + Deterministic Evidence Gate",
        kpis + "".join(cards),
    )


def render_benchmark_html(bench: BenchmarkReport, corpus: PackedCorpus) -> str:
    summary = bench.summary_by_mode()
    kpi_blocks: list[str] = [
        f'<div class="kpi"><div class="kpi-label">Corpus Size</div><div class="kpi-val">{len(corpus.documents):,} docs · {corpus.estimated_tokens:,} tok</div></div>'
    ]
    for mode, st in summary.items():
        p, t = int(st["passed"]), int(st["total"])
        kpi_blocks.append(
            f'<div class="kpi"><div class="kpi-label">{_esc(mode)}</div>'
            f'<div class="kpi-val">{p} / {t} PASS</div>'
            f'<div class="subtitle">cached: {int(st["cached_tokens"]):,} · ${st["cost_usd"]:.4f}</div></div>'
        )

    rows_html: list[str] = []
    for r in bench.rows:
        res_badge = _badge("PASS" if r.passed else "FAIL")
        rows_html.append(
            "<tr>"
            f"<td><code>{_esc(r.case_id)}</code></td>"
            f"<td>{_esc(r.category)}</td>"
            f"<td><code>{_esc(r.mode)}</code></td>"
            f"<td>{res_badge}</td>"
            f"<td><code>{_esc(r.status)}</code></td>"
            f"<td>{r.verified_count} / {r.rejected_count}</td>"
            f"<td>{r.repairs}</td>"
            f"<td>{r.cached_tokens:,}</td>"
            f"<td>{_esc(r.notes)}</td>"
            "</tr>"
        )
    table = (
        '<div class="card"><table><thead><tr>'
        "<th>Case</th><th>Category</th><th>Mode</th><th>Result</th><th>Status</th>"
        "<th>Ver/Rej</th><th>Repairs</th><th>Cached Tok</th><th>Notes</th>"
        f"</tr></thead><tbody>{''.join(rows_html)}</tbody></table></div>"
    )
    return _wrap_page(
        "ContextMax Evidence Gate · Benchmark Report",
        "Okapi BM25 Top-K vs. SubQ Savant 1.4 (Ungated) vs. SubQ Savant 1.4 + Deterministic Gate & Self-Repair",
        f'<div class="kpis">{"".join(kpi_blocks)}</div>{table}',
    )
