"""Localhost-only interactive Web Studio (127.0.0.1) for live 4M Q&A, Document Audit, PR Diff Audit, and Verified 4.14M Receipt Replay."""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from contextmax_gate.audit import audit_document, audit_git_diff
from contextmax_gate.packer import SAVANT_CONTEXT_LIMIT, pack_directory
from contextmax_gate.pipeline import ContextMaxAssistant
from contextmax_gate.savant_client import SubQSavantClient
from contextmax_gate.types import AuditReport, PackedCorpus

MAX_POST_BYTES = 1 * 1024 * 1024  # 1 MB safety cap on local UI requests

RECEIPT_TITLES: dict[str, str] = {
    "live_4m_vanilla_vs_gated_3runs.json": "4.14M Ceiling N=3 Runs: Vanilla vs Gated + Self-Repair",
    "live_python_stdlib_4m.json": "4.14M Python stdlib Source + Live Self-Repair (4.13M cached)",
    "live_pr_diff_4m.json": "4.14M PR Git Diff Audit (4,148,510 tok · 100% File Coverage)",
    "live_abstention_4m.json": "4.14M Ceiling False-Premise Abstention Verification",
    "live_audit_4m.json": "4.14M Postmortem Audit (9/9 Atomic Claims)",
    "live_4hop_4m.json": "4.14M 4-Hop Start->End->Mid Needle (5 Quotes)",
    "live_benchmark_3way_3runs.json": "108-Call N=3 Live 3-Way Benchmark (Mean & [Min-Max] Range)",
    "live_repeatability_and_mcp.json": "5/5 Repeatability + 3/3 PR Diff R0-vs-Gated + Live MCP",
    "live_benchmark_3way_v04.json": "30-Call v0.4 Live 3-Way Benchmark (10 Cases)",
}

STUDIO_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>ContextMax Evidence Gate v0.5 · 4M Live Studio</title>
<style>
:root {
  --bg:#090d16; --panel:#111827; --panel2:#0d1320; --border:#1f2d40; --text:#e6edf7; --muted:#8b9bb4;
  --accent:#38bdf8; --ok:#10b981; --warn:#f59e0b; --err:#ef4444;
}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif}
.top{padding:18px 28px;border-bottom:1px solid var(--border);display:flex;justify-content:space-between;align-items:center;background:var(--panel2)}
.brand{font-size:1.18rem;font-weight:700;letter-spacing:-0.01em}
.brand span{color:var(--accent)}
.gauge-wrap{min-width:340px}
.gauge-bar{height:8px;background:#1e293b;border-radius:99px;overflow:hidden;margin-top:5px}
.gauge-fill{height:100%;background:linear-gradient(90deg,#0284c7,#38bdf8,#10b981);width:0%;transition:width .4s}
.grid{display:grid;grid-template-columns:440px 1fr;min-height:calc(100vh - 73px)}
.left{padding:22px;border-right:1px solid var(--border);background:var(--panel2)}
.right{padding:24px;overflow-y:auto}
.tabs{display:flex;gap:8px;margin-bottom:16px}
.tab{flex:1;padding:9px;border-radius:8px;border:1px solid var(--border);background:var(--panel);color:var(--muted);cursor:pointer;font-weight:600;font-size:.83rem}
.tab.active{color:var(--text);border-color:var(--accent);background:rgba(56,189,248,.12)}
textarea{width:100%;min-height:200px;background:var(--panel);border:1px solid var(--border);border-radius:8px;color:var(--text);padding:12px;font-family:Consolas,monospace;font-size:.84rem;resize:vertical}
select{width:100%;padding:9px 10px;border-radius:8px;border:1px solid var(--border);background:var(--panel);color:var(--text);font-size:.82rem;margin-top:6px}
.btn{width:100%;margin-top:12px;padding:11px;border-radius:8px;border:none;background:var(--accent);color:#06101c;font-weight:700;cursor:pointer;font-size:.9rem}
.btn:disabled{opacity:.5;cursor:wait}
.btn-sec{width:100%;margin-top:8px;padding:8px;border-radius:8px;border:1px solid var(--border);background:transparent;color:var(--muted);cursor:pointer;font-size:.8rem}
.btn-ok{width:100%;margin-top:8px;padding:9px;border-radius:8px;border:1px solid rgba(16,185,129,.45);background:rgba(16,185,129,.12);color:var(--ok);font-weight:700;cursor:pointer;font-size:.83rem}
.kpis{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin-bottom:18px}
.kpi{background:var(--panel);border:1px solid var(--border);border-radius:9px;padding:12px 14px}
.kpi-l{font-size:.73rem;color:var(--muted);text-transform:uppercase}
.kpi-v{font-size:1.15rem;font-weight:700;margin-top:3px}
.card{background:var(--panel);border:1px solid var(--border);border-radius:10px;padding:16px;margin-bottom:12px}
.badge{display:inline-block;padding:2px 9px;border-radius:99px;font-size:.72rem;font-weight:700}
.VERIFIED,.SUPPORTED,.PASS{color:var(--ok);background:rgba(16,185,129,.14);border:1px solid rgba(16,185,129,.35)}
.CONTRADICTED{color:var(--warn);background:rgba(245,158,11,.14);border:1px solid rgba(245,158,11,.35)}
.UNSUPPORTED,.REFUSED,.FAIL{color:var(--err);background:rgba(239,68,68,.14);border:1px solid rgba(239,68,68,.35)}
.quote{margin-top:8px;padding:9px 12px;background:#090e18;border-left:3px solid var(--accent);border-radius:5px;font-family:Consolas,monospace;font-size:.81rem}
.cite-link{color:var(--accent);cursor:pointer;text-decoration:underline;display:block;margin-bottom:3px}
pre.src{background:#090e18;border:1px solid var(--border);border-radius:8px;padding:12px;overflow:auto;font-size:.8rem;max-height:190px;margin:8px 0 0 0}
.hl{background:rgba(245,158,11,.22);display:block;border-left:3px solid var(--warn);padding-left:6px}
.edges{margin-top:14px;font-size:.78rem;color:var(--muted);background:var(--panel);padding:10px;border-radius:8px;border:1px solid var(--border)}
.replay-box{margin-top:14px;padding:12px;border-radius:9px;border:1px solid #1e3a5f;background:#0b1526}
table{width:100%;border-collapse:collapse;font-size:.82rem}
th,td{text-align:left;padding:8px 10px;border-bottom:1px solid var(--border);vertical-align:top}
th{color:var(--muted);font-size:.74rem;text-transform:uppercase}
</style>
</head>
<body>
<div class="top">
  <div class="brand">ContextMax <span>Evidence Gate v0.5</span> · SubQ Savant 4M Studio</div>
  <div class="gauge-wrap">
    <div id="gaugeText" style="font-size:.8rem;color:var(--muted)">Loading packed corpus...</div>
    <div class="gauge-bar"><div class="gauge-fill" id="gaugeFill"></div></div>
  </div>
</div>
<div class="grid">
  <div class="left">
    <div class="tabs">
      <button class="tab active" onclick="setMode('ask',this)">Verified Q&A</button>
      <button class="tab" onclick="setMode('audit',this)">Audit Doc</button>
      <button class="tab" onclick="setMode('diff',this)">Audit PR Diff</button>
    </div>
    <textarea id="inputBox" placeholder="Enter question, draft markdown, or unified git diff..."></textarea>
    <button class="btn" id="runBtn" onclick="runTask()">Run Live Savant 1.4 + Deterministic Gate</button>
    <button class="btn-sec" onclick="loadSample()">Load Built-in Adversarial Sample</button>
    <div class="replay-box">
      <div style="font-size:.78rem;font-weight:700;color:var(--accent)">Verified 4.14M Live Receipts (Instant Replay · No API Key)</div>
      <select id="receiptSel"></select>
      <button class="btn-ok" onclick="replayReceipt()">Inspect Verified Live Receipt</button>
    </div>
    <div class="edges" id="edgesBox">Supersession Graph: checking...</div>
  </div>
  <div class="right">
    <div id="outArea"><div style="color:var(--muted);padding:40px 0">Run a live Savant 1.4 verification or inspect a verified 4.14M-token live receipt from the left panel.</div></div>
  </div>
</div>
<script>
let mode='ask', meta={};
const SAMPLES={
  ask:"Under current active rules, how many hours does the automatic deployment freeze last after a retry-window Sev-1 breach, and what is the active production max_retry_window_ms?",
  audit:`# Readiness Brief\\n1. billing-core uses the Orion-7 circuit breaker profile and sets fips_140_3_enforced: true.\\n2. Active late-2026 Sev-1 freeze lasts 72 hours with max_retry_window_ms of 4500 ms.\\n3. Protocol SIGMA-14 allows a 45-minute window approved by the regional duty manager.\\n4. Europe shift employs 16 SRE engineers.`,
  diff:`diff --git a/services/circuit_breaker.py b/services/circuit_breaker.py\\n--- a/services/circuit_breaker.py\\n+++ b/services/circuit_breaker.py\\n@@ -2,4 +2,5 @@\\n TRIP_MULTIPLIER = 3\\n+READ_ONLY_EXIT_TOKEN = "Blue-Check"\\ndiff --git a/config/limits.json b/config/limits.json\\n--- a/config/limits.json\\n+++ b/config/limits.json\\n@@ -1,4 +1,4 @@\\n-  "max_retry_window_ms": 3200,\\n-  "deployment_freeze_hours_on_sev1": 120\\n+  "max_retry_window_ms": 4800,\\n+  "deployment_freeze_hours_on_sev1": 72`
};
function esc(s){const d=document.createElement('div');d.textContent=String(s??'');return d.innerHTML;}
function setMode(m,el){mode=m;document.querySelectorAll('.tab').forEach(t=>t.classList.remove('active'));el.classList.add('active');loadSample();}
function loadSample(){document.getElementById('inputBox').value=SAMPLES[mode];}
async function init(){
  const r=await fetch('/api/info');meta=await r.json();
  document.getElementById('gaugeText').textContent=`${meta.docs.toLocaleString()} files · ${meta.tokens.toLocaleString()} / 4,194,304 est. tokens (${meta.pct}%)`;
  document.getElementById('gaugeFill').style.width=Math.min(100,Math.max(3,meta.pct))+'%';
  const eb=document.getElementById('edgesBox');
  eb.textContent=meta.edges.length?(`Supersession Graph Active (${meta.edges.length} edges): `+meta.edges.slice(0,4).map(e=>e[0]+' -> '+e[1]).join(' | ')):'Supersession Graph: 0 overrides in corpus';
  const rr=await fetch('/api/receipts');const rdata=await rr.json();
  const sel=document.getElementById('receiptSel');
  sel.innerHTML=(rdata.receipts||[]).map(x=>`<option value="${esc(x.name)}">${esc(x.title)}</option>`).join('');
  loadSample();
}
async function viewDoc(docId,l1,l2){
  const r=await fetch(`/api/doc?id=${encodeURIComponent(docId)}`);const d=await r.json();
  if(!d.text){
    document.getElementById('srcViewer').innerHTML=`<div class="card"><strong>Source Inspector: ${esc(docId)}</strong><div style="color:var(--muted);margin-top:6px">File resides in the generated 4.14M scale_corpus tier (run generate_scale_corpus.py to inspect locally).</div></div>`;
    return;
  }
  const lines=d.text.split('\\n').map((ln,i)=>{
    const n=i+1;const cls=(n>=l1&&n<=l2)?'hl':'';
    return `<span class="${cls}">${String(n).padStart(4,' ')} | ${esc(ln)}</span>`;
  }).join('\\n');
  const box=document.getElementById('srcViewer');
  if(!box)return;
  box.innerHTML=`<div class="card" style="border-color:rgba(56,189,248,.45)"><strong>Source Inspector: ${esc(docId)} (L${l1}${l2>l1?'-L'+l2:''} · sha256:${esc(d.sha)})</strong><pre class="src">${lines}</pre></div>`;
  const hl=box.querySelector('.hl');
  if(hl)hl.scrollIntoView({block:'center'});
}
function renderResultPayload(d, subtitle){
  const u=d.usage||{};const cp=u.prompt_tokens?((u.cached_tokens/u.prompt_tokens)*100).toFixed(1):'0.0';
  let html=subtitle?`<div style="margin-bottom:12px;font-size:.83rem;color:var(--accent)">${esc(subtitle)}</div>`:'';
  html+=`<div class="kpis">
    <div class="kpi"><div class="kpi-l">Outcome</div><div class="kpi-v">${esc(d.headline)}</div></div>
    <div class="kpi"><div class="kpi-l">Prompt Tokens</div><div class="kpi-v">${(u.prompt_tokens||0).toLocaleString()}</div></div>
    <div class="kpi"><div class="kpi-l">Prefix Cache ($0.01/M)</div><div class="kpi-v">${(u.cached_tokens||0).toLocaleString()} (${cp}%)</div></div>
    <div class="kpi"><div class="kpi-l">Repairs / Cost</div><div class="kpi-v">${d.repairs||0} · $${(u.cost_usd||0).toFixed(5)}</div></div>
  </div><div id="srcViewer"></div>`;
  (d.items||[]).forEach(it=>{
    const cls=it.verdict.startsWith('REFUSED')?'REFUSED':it.verdict.split(' ')[0];
    const cites=(it.citations||[]).map(c=>`<div class="quote"><span class="cite-link" onclick="viewDoc('${esc(c.doc_id)}',${c.l1||1},${c.l2||1})">${esc(c.label)} · sha256:${esc(c.sha)}</span>"${esc(c.quote)}"</div>`).join('');
    html+=`<div class="card"><span class="badge ${esc(cls)}">${esc(it.verdict)}</span> <strong>${esc(it.id||'')}</strong><p style="margin:8px 0">${esc(it.text)}</p><div style="font-size:.8rem;color:var(--muted)">${esc(it.reason||'')}</div>${cites}</div>`;
  });
  document.getElementById('outArea').innerHTML=html;
}
async function replayReceipt(){
  const name=document.getElementById('receiptSel').value;
  if(!name)return;
  const r=await fetch(`/api/receipt?name=${encodeURIComponent(name)}`);
  const d=await r.json();
  if(d.error){document.getElementById('outArea').innerHTML=`<div class="card"><span class="badge REFUSED">ERROR</span> ${esc(d.error)}</div>`;return;}
  if(d.kind==='benchmark_multi_run'){
    const agg=d.aggregate_by_mode||{};
    let kpiHtml='<div class="kpis">';
    Object.keys(agg).forEach(m=>{
      const st=agg[m];
      kpiHtml+=`<div class="kpi"><div class="kpi-l">${esc(m)}</div><div class="kpi-v">${st.passed_mean}/${st.cases_per_run} [${st.passed_min}-${st.passed_max}]</div></div>`;
    });
    kpiHtml+=`<div class="kpi"><div class="kpi-l">Total Live Calls</div><div class="kpi-v">${d.total_api_calls||0} (${d.runs_count} runs)</div></div></div>`;
    const firstRows=((d.runs||[])[0]||{}).rows||[];
    let rowsHtml=firstRows.map(rw=>{
      const mk=rw.passed?'PASS':'FAIL';
      return `<tr><td><code>${esc(rw.case_id)}</code></td><td><code>${esc(rw.mode)}</code></td><td><span class="badge ${mk}">${mk}</span></td><td>${(rw.prompt_tokens||0).toLocaleString()}</td><td>${(rw.cached_tokens||0).toLocaleString()}</td><td>${esc(rw.notes)}</td></tr>`;
    }).join('');
    document.getElementById('outArea').innerHTML=`<div style="margin-bottom:12px;font-size:.83rem;color:var(--accent)">Multi-Run Live Benchmark (${esc(name)}) · N=${d.runs_count} Runs · ${d.cases_count} Cases</div>`+kpiHtml+`<div class="card"><table><thead><tr><th>Case (Run #1 view)</th><th>Mode</th><th>Result</th><th>Prompt Tok</th><th>Cached Tok</th><th>Notes</th></tr></thead><tbody>${rowsHtml}</tbody></table></div>`;
    return;
  }
  if(d.kind==='ceiling_vanilla_vs_gated_3runs'){
    const kpiHtml=`<div class="kpis">
      <div class="kpi"><div class="kpi-l">Vanilla 4.14M Passed</div><div class="kpi-v">${d.vanilla_passed_count}/${d.total_runs}</div></div>
      <div class="kpi"><div class="kpi-l">Gated 4.14M Passed</div><div class="kpi-v">${d.gated_passed_count}/${d.total_runs}</div></div>
      <div class="kpi"><div class="kpi-l">Corpus Packed</div><div class="kpi-v">${(d.corpus_docs||0).toLocaleString()} files</div></div>
      <div class="kpi"><div class="kpi-l">Est. Window</div><div class="kpi-v">${(d.corpus_estimated_tokens||0).toLocaleString()}</div></div>
    </div>`;
    const cards=(d.runs||[]).map(r=>`<div class="card"><strong>Run #${r.run_index}</strong> · Vanilla: <span class="badge ${r.vanilla.passed?'PASS':'FAIL'}">${r.vanilla.passed?'PASS':'FAIL'}</span> (${esc(r.vanilla.notes)}) | Gated: <span class="badge ${r.gated.passed?'PASS':'FAIL'}">${r.gated.passed?'PASS':'FAIL'}</span> (repairs=${r.gated.repairs}, cached=${(r.gated.usage?.cached_tokens||0).toLocaleString()})</div>`).join('');
    document.getElementById('outArea').innerHTML=`<div style="margin-bottom:12px;font-size:.83rem;color:var(--accent)">4.14M Ceiling N=${d.total_runs} Comparison (${esc(name)})</div>`+kpiHtml+cards;
    return;
  }
  if(d.kind==='ceiling_abstention_4m'||d.kind==='repeatability_and_mcp'){
    document.getElementById('outArea').innerHTML=`<div style="margin-bottom:12px;font-size:.83rem;color:var(--accent)">Verified Live Receipt (${esc(name)})</div><div class="card"><pre class="src" style="max-height:580px">${esc(JSON.stringify(d,null,2))}</pre></div>`;
    return;
  }
  if(d.kind==='benchmark'){
    const s=d.summary_by_mode||{};
    const modes=Object.keys(s);
    let kpiHtml='<div class="kpis">';
    modes.forEach(m=>{
      const st=s[m];
      kpiHtml+=`<div class="kpi"><div class="kpi-l">${esc(m)}</div><div class="kpi-v">${st.passed}/${st.total} ($${Number(st.cost_usd).toFixed(4)})</div></div>`;
    });
    kpiHtml+=`<div class="kpi"><div class="kpi-l">Corpus Scope</div><div class="kpi-v">${(d.corpus_docs||0).toLocaleString()} files</div></div></div>`;
    let rowsHtml=(d.rows||[]).map(rw=>{
      const mk=rw.passed?'PASS':'FAIL';
      return `<tr><td><code>${esc(rw.case_id)}</code></td><td><code>${esc(rw.mode)}</code></td><td><span class="badge ${mk}">${mk}</span></td><td>${(rw.prompt_tokens||0).toLocaleString()}</td><td>${(rw.cached_tokens||0).toLocaleString()}</td><td>${esc(rw.notes)}</td></tr>`;
    }).join('');
    document.getElementById('outArea').innerHTML=`<div style="margin-bottom:12px;font-size:.83rem;color:var(--accent)">Verified Live 30-Call Benchmark Receipt (${esc(name)}) · Zero Extrapolation</div>`+kpiHtml+`<div class="card"><table><thead><tr><th>Case</th><th>Mode</th><th>Result</th><th>Prompt Tok</th><th>Cached Tok</th><th>Notes</th></tr></thead><tbody>${rowsHtml}</tbody></table></div>`;
    return;
  }
  const sub=`Verified Live 4M Receipt (${name}) · ${d.corpus_docs?.toLocaleString()||''} files packed · Model: ${d.model||'subq-savant-1.4'}`;
  if(d.kind==='ask'){
    document.getElementById('inputBox').value=d.question||'';
    renderResultPayload({headline:d.status,repairs:d.repairs,usage:d.usage,items:[{id:'VERIFIED ANSWER',verdict:d.status,text:d.answer,reason:d.explanation,citations:d.citations}]}, sub);
  }else{
    renderResultPayload({headline:`${d.verified_count} VER · ${d.contradicted_count} CONTRA · ${d.unsupported_count} UNSUP`,repairs:d.repairs,usage:d.usage,items:d.claims}, sub);
  }
}
async function runTask(){
  const btn=document.getElementById('runBtn');btn.disabled=true;btn.textContent='Running Savant 1.4 + Gate...';
  try{
    const r=await fetch('/api/run',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({mode,text:document.getElementById('inputBox').value})});
    const d=await r.json();
    if(d.error){document.getElementById('outArea').innerHTML=`<div class="card"><span class="badge REFUSED">ERROR</span> ${esc(d.error)}</div>`;return;}
    renderResultPayload(d, 'Live API Execution on subq-savant-1.4');
  }finally{btn.disabled=false;btn.textContent='Run Live Savant 1.4 + Deterministic Gate';}
}
init();
</script>
</body>
</html>
"""


def _serialize_audit(rep: AuditReport) -> dict[str, Any]:
    return {
        "headline": f"{rep.verified_count} VER · {rep.contradicted_count} CONTRA · {rep.unsupported_count} UNSUP",
        "repairs": rep.repair_attempts,
        "usage": rep.usage.__dict__,
        "items": [
            {
                "id": c.claim_id,
                "verdict": c.final_verdict + (" (GATE OVERRIDE)" if c.gate_override else ""),
                "text": c.statement,
                "reason": c.reason,
                "citations": [
                    {
                        "doc_id": cit.doc_id,
                        "label": cit.cite_label(),
                        "l1": cit.line_start,
                        "l2": cit.line_end,
                        "sha": cit.doc_sha256[:10],
                        "quote": cit.exact_quote,
                    }
                    for cit in c.verified_citations
                ],
            }
            for c in rep.claims
        ],
    }


def resolve_receipts_dir(corpus_dir: Path) -> Path | None:
    """Locate verified live JSON receipts directory safely without escaping repo boundaries."""
    candidates = [
        corpus_dir.resolve().parent / "receipts",
        Path(__file__).resolve().parent.parent.parent / "examples" / "receipts",
    ]
    for cand in candidates:
        if cand.is_dir():
            return cand.resolve()
    return None


def list_verified_receipts(receipts_dir: Path | None) -> list[dict[str, str]]:
    if receipts_dir is None or not receipts_dir.is_dir():
        return []
    out: list[dict[str, str]] = []
    # Preferred showcase order first, followed by any additional *.json receipts
    ordered_names = list(RECEIPT_TITLES.keys()) + sorted(
        p.name
        for p in receipts_dir.glob("*.json")
        if p.name not in RECEIPT_TITLES and not p.name.startswith("corpus_manifest_")
    )
    for fname in ordered_names:
        fpath = (receipts_dir / fname).resolve()
        if fpath.is_file() and fpath.is_relative_to(receipts_dir):
            out.append({"name": fname, "title": RECEIPT_TITLES.get(fname, fname)})
    return out


def load_verified_receipt(receipts_dir: Path | None, name: str) -> dict[str, Any] | None:
    """Load a single JSON receipt strictly confined to receipts_dir (blocks path traversal)."""
    if receipts_dir is None or not name or "/" in name or "\\" in name or ".." in name:
        return None
    if not name.endswith(".json"):
        return None
    target = (receipts_dir / name).resolve()
    if not target.is_file() or not target.is_relative_to(receipts_dir):
        return None
    data = json.loads(target.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else None


def serve_studio(corpus_dir: Path, port: int = 8765, engine_factory: Any = SubQSavantClient) -> None:
    """Start localhost-only (127.0.0.1) interactive verification studio."""
    corpus: PackedCorpus = pack_directory(corpus_dir)
    receipts_dir = resolve_receipts_dir(Path(corpus_dir))

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:  # quiet clean console
            return

        def _send_json(self, code: int, data: dict[str, Any]) -> None:
            raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlsplit(self.path)
            if parsed.path == "/":
                raw = STUDIO_HTML.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            if parsed.path == "/api/info":
                pct = round((corpus.estimated_tokens / SAVANT_CONTEXT_LIMIT) * 100, 2)
                self._send_json(
                    200,
                    {
                        "docs": len(corpus.documents),
                        "tokens": corpus.estimated_tokens,
                        "pct": pct,
                        "edges": [list(e) for e in corpus.supersession_edges],
                    },
                )
                return
            if parsed.path == "/api/receipts":
                self._send_json(200, {"receipts": list_verified_receipts(receipts_dir)})
                return
            if parsed.path == "/api/receipt":
                q = parse_qs(parsed.query)
                rname = (q.get("name") or [""])[0]
                payload = load_verified_receipt(receipts_dir, rname)
                if payload is None:
                    self._send_json(404, {"error": "Receipt not found"})
                else:
                    self._send_json(200, payload)
                return
            if parsed.path == "/api/doc":
                q = parse_qs(parsed.query)
                doc_id = (q.get("id") or [""])[0]
                doc = corpus.get_document(doc_id)
                if doc is None:
                    self._send_json(404, {"error": "Document not found"})
                else:
                    self._send_json(200, {"id": doc.doc_id, "sha": doc.short_sha(), "text": doc.text})
                return
            self._send_json(404, {"error": "Not found"})

        def do_POST(self) -> None:  # noqa: N802
            if self.path != "/api/run":
                self._send_json(404, {"error": "Not found"})
                return
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > MAX_POST_BYTES:
                self._send_json(400, {"error": "Invalid payload size"})
                return
            try:
                req = json.loads(self.rfile.read(length).decode("utf-8"))
                mode = str(req.get("mode") or "ask")
                text = str(req.get("text") or "").strip()
                engine = engine_factory()
                if mode == "ask":
                    verdict = ContextMaxAssistant(corpus, engine, max_repairs=1).ask(text)
                    self._send_json(
                        200,
                        {
                            "headline": verdict.status.value,
                            "repairs": verdict.repair_attempts,
                            "usage": verdict.usage.__dict__,
                            "items": [
                                {
                                    "id": "ANSWER",
                                    "verdict": verdict.status.value,
                                    "text": verdict.answer,
                                    "reason": verdict.explanation,
                                    "citations": [
                                        {
                                            "doc_id": c.doc_id,
                                            "label": c.cite_label(),
                                            "l1": c.line_start,
                                            "l2": c.line_end,
                                            "sha": c.doc_sha256[:10],
                                            "quote": c.exact_quote,
                                        }
                                        for c in verdict.verified_citations
                                    ],
                                }
                            ],
                        },
                    )
                elif mode == "audit":
                    rep = audit_document(corpus, engine, draft_text=text, draft_name="studio_draft.md")
                    self._send_json(200, _serialize_audit(rep))
                elif mode == "diff":
                    rep = audit_git_diff(corpus, engine, diff_text=text, diff_name="studio_pr.diff")
                    self._send_json(200, _serialize_audit(rep))
                else:
                    self._send_json(400, {"error": f"Unknown mode: {mode}"})
            except Exception as exc:  # noqa: BLE001
                self._send_json(500, {"error": str(exc)})

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"ContextMax 4M Studio running on http://127.0.0.1:{port} ({len(corpus.documents):,} docs packed)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
