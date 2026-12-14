# contextmax-evidence-gate (`v0.4.0`)

**Zero-trust `4M`-token codebase & compliance auditing on SubQ Savant (`subq-savant-1.4`) — verified live up to `4,148,510 / 4,194,304` tokens (`98.91%` window capacity) with `99.96%` prefix cache hits (`4,134,016` cached tokens @ `$0.01/M`), live `4.14M`-token Cache-Hot Self-Repair over real Python `stdlib` source code, a `43`-edge Supersession Graph, `100%` PR Diff File Coverage Gate, MCP server, and Live Web Studio.**

> Built for **SubQ Contextmaxxing** (`#BuiltWithSavant`) — pairing full `4M`-token single-pass reasoning (`$0.01/M` cached input) with a deterministic verification gate that checks every verbatim quote, 1-based line span, SHA-256 file hash, 1-digit numeric constant, modified PR diff file, and policy supersession edge before releasing an answer. Inspired by [`torsion-labs/evidence-gate`](https://github.com/torsion-labs/evidence-gate).

![ContextMax Evidence Gate v0.4 — 4.14M Live Studio & Source Inspector](docs/studio_4m_receipt.png)

---

## 1. Live `4.14M–4.15M`-Token Ceiling Telemetry on `subq-savant-1.4`

Using [`examples/generate_scale_corpus.py`](examples/generate_scale_corpus.py), any developer can assemble a **non-repetitive `1,022–1,024`-file, `15.44 MB` real corpus** in `< 4 seconds` offline (combining operational architecture/governance docs, `40` same-domain staging/historical decoys, and real installed open-source Python modules from `stdlib`, `pip`, and `_pytest` — **zero cloned filler paragraphs**).

All committed JSON telemetry receipts live in [`examples/receipts/`](examples/receipts/) and can be replayed offline in one click inside **Live Web Studio**:

| Live `4M` Ceiling Run (`subq-savant-1.4`) | Measured `prompt_tokens` | Output / Reasoning | Window Used (`4,194,304` max) | Measured `cached_tokens` | API Cost | Outcome & Verifiable Receipt |
|---|---|---|---|---|---|---|
| **1. Cross-Megacorpus Python `stdlib` Source + Live Self-Repair (`ask`)** | **`8,271,260`** *(2 passes × `4.136M`)* | `10,705` | **`4,141,112` (`98.73%`)** | **`4,134,016` (`99.96%` on repair)** | `$0.4604` | **`VERIFIED` (`repairs=1`, `12/12` Python lines)** across `urllib/request.py` & `http/client.py` >2M tokens apart ([receipt](examples/receipts/live_python_stdlib_4m.json)) |
| **2. Pull Request Diff Audit (`audit-diff`)** | **`4,135,895`** | `12,615` | **`4,148,510` (`98.91%`)** | `0` *(cold worker)* | `$0.4199` | **`4/4` PR changes audited** (`1 VERIFIED`, `3 CONTRADICTED` at `:L4, :L6, :L7, :L8`, `100%` file coverage; [receipt](examples/receipts/live_pr_diff_4m.json)) |
| **3. Full Postmortem Fact Audit (`audit`)** | **`4,134,947`** | `10,024` | **`4,144,971` (`98.82%`)** | `0` *(cold worker)* | `$0.4185` | **`9/9` atomic claims classified** (`3 VERIFIED`, `4 CONTRADICTED`, `2 UNSUPPORTED`; [receipt](examples/receipts/live_audit_4m.json)) |
| **4. 4-Hop Start→End→Mid Needle (`ask`)** | **`4,134,700`** | `2,814` | **`4,137,514` (`98.65%`)** | `0` *(cold worker)* | `$0.4149` | **`VERIFIED`** (`5` verbatim quotes + SHA-256 across Start, End & Middle, `0` hints; [receipt](examples/receipts/live_4hop_4m.json)) |

> **Why Evidence Gate + Cache-Hot Self-Repair Matters at `4.14M` Tokens (Empirical Proof):**
> In Run #1 ([`live_python_stdlib_4m.json`](examples/receipts/live_python_stdlib_4m.json)), `http/client.py` sat in the early half (`b_stdlib/`) while `2,700`-line `urllib/request.py` sat >`2,000,000` tokens deeper (`q_packages/`). On Round 0 (`repairs=0`), Savant found all `10` `(BaseHandler):` subclasses verbatim, **but misattributed their directory prefix as `b_stdlib/stdlib/urllib/request.py` (`0/10` valid file paths)**. The deterministic Evidence Gate rejected Round 0 (`REFUSED_HALLUCINATED_QUOTES`), emitted `(matching corpus doc_id: q_packages/stdlib/urllib/request.py)`, and **self-repaired over `4,134,016` cached tokens (`$0.01/M`)** to return **`12 / 12` `VERIFIED` line-pinned citations** (`:L592..:L1621`, `:L111`, `:L112`).

---

## 2. Complete `30`-Call Live `3`-Way LLM Benchmark (`Zero Extrapolation`, `Zero Strawman`)

To eliminate retrieval-only strawmen, [`examples/cases_scale_10.json`](examples/cases_scale_10.json) evaluates **all `3` modes live on the exact same `subq-savant-1.4` model** (`10` zero-leakage cases × `3` modes = **`30` live API calls** over `182` real files / `643,809` prompt tokens; full receipt in [`examples/receipts/live_benchmark_3way_v04.json`](examples/receipts/live_benchmark_3way_v04.json)):

1. **`bm25_top8_savant_rag` (Fair LLM-Backed RAG):** Okapi BM25 (`k1=1.5, b=0.75, top_k=8` chunks) fed to **`subq-savant-1.4`**, explicitly allowed to abstain (`answered=false`) on unanswerable/false-premise queries and exempted from chunk-boundary quote-clipping penalties.
2. **`savant_4m_vanilla` (Full-Context Ungated):** `subq-savant-1.4` over the full packed corpus without atomic claim decomposition, supersession gating, or self-repair.
3. **`savant_4m_gated` (Full-Context + Evidence Gate `v0.4.0`):** `subq-savant-1.4` + atomic claim verification + `43`-edge Supersession Graph + 1-digit word-bounded numeric grounding + Cache-Hot Self-Repair.

| Mode (`subq-savant-1.4` across all 3) | Score (`10` Cases) | Measured `prompt_tokens` | Measured `cached_tokens` | Total Cost (`10` cases) | Key Empirical Findings |
|---|---|---|---|---|---|
| **`bm25_top8_savant_rag`** *(Fair Top-8 RAG + Savant 1.4)* | **`7 / 10` (`70.0%`)** | `20,552` | `0` | `$0.00431` | **Passed all `3` abstentions (`C08–C10`)** and `4` localized lookups; **failed `C01` (4-hop enclave chain), `C04` (5-file FIPS census flooded by `40` staging decoys), and `C05` (`2,700`-line `urllib/request.py` 10-class census)** |
| **`savant_4m_vanilla`** *(Full-Context Ungated)* | **`10 / 10` (`100.0%`)** | `6,435,938` | `1,930,752` | `$0.47331` | Full-context `subq-savant-1.4` resolves `C01`, `C04`, and `C05` cleanly at `643k`, but has **no guard against 4.14M path drift, 1-digit numeric drift, or partial PR diff omissions** |
| **`savant_4m_gated`** *(Full-Context + Evidence Gate `v0.4`)* | **`10 / 10` (`100.0%`)** | `6,438,068` | `1,930,752` | `$0.48091` | **`35` verified verbatim line-pinned citations, `0` rejected**, + deterministic protection & self-repair at the `4.15M` ceiling |

---

## 3. Architecture (`v0.4.0`)

```mermaid
flowchart TB
    A["Repository + Docs + PR Diff (up to 4.15M tokens)"] --> B["CorpusPacker (SHA-256 + Boundary Guard + Header-Anchored Supersession Graph)"]
    B --> C["Byte-Identical 4M Prefix (Savant KV Cache @ $0.01/M)"]
    C --> D["SubQ Savant 1.4 (Atomic Claims + Verbatim Quotes)"]
    D --> E{"Deterministic Zero-Trust Gate v0.4"}
    B --> E
    E -->|"1. Exact doc_id & SHA-256\n2. Exact line span Lxx-Lyy\n3. Not superseded (43 edges)\n4. 1-digit numeric & ID grounding\n5. 100% PR diff +++ b/ coverage"| F["VERIFIED / CONTRADICTED Output + JSON Receipt"]
    E -->|"Misprefixed 4M path / stale policy / paraphrased quote / omitted diff file"| G["Cache-Hot Self-Repair Loop (4.13M cached @ $0.01/M)"]
    G --> D
    F --> H["CLI · XSS-Safe HTML · Localhost Web Studio (+ Instant 4.15M Replay) · MCP Server"]
```

### Core `v0.4.0` Capabilities
1. **Header-Anchored Supersession Graph (`packer.py` + `gate.py`):** Extracts `Supersedes:` / `Superseded-By:` governance edges (`43` edges in the `1,024`-file megacorpus, `0` false positives across ~`970` Python `stdlib`/`pip`/`_pytest` modules). Citing a superseded 2024 policy without active directive corroboration triggers `REFUSED_SUPERSEDED_SOURCE` and cache-hot self-repair.
2. **Word-Bounded 1-Digit Numeric & Technical-ID Grounding (`gate.py`):** Grounds even single-digit constants (`TRIP_MULTIPLIER = 3`) using strict token boundaries — blocking both `9` and substring collisions like `7` inside `Orion-7` or `ERR_CB_ORION_703`.
3. **Pull Request Diff Compliance Auditor with `100%` Modified-File Coverage Gate (`audit.py`):** Deterministically parses every `+++ b/<path>` in a unified git diff and forces self-repair or `GATE-DIFF-COV` override if any modified PR file is skipped.
4. **Interactive Localhost `4M` Web Studio with Instant `4.15M` Receipt Replay (`studio.py`):** Dark-mode localhost (`127.0.0.1:8765`) UI featuring live `subq-savant-1.4` execution **plus zero-API-key instant replay** of all `5` verified live receipts (`4.14M–4.15M` runs + `30`-call 3-way benchmark) and click-to-highlight source inspection.
5. **Zero-Dependency `MCP` Server (`mcp_server.py`):** Pure-Python JSON-RPC `2.0` (`stdio`) server exposing `contextmax_pack_info`, `contextmax_ask_verified`, `contextmax_audit_document`, and `contextmax_audit_diff` for **OpenCode, Claude Code, Cursor, and Antigravity**.

---

## 4. Quick Start (Zero Runtime Dependencies)

### 1. Run All `28` Deterministic Offline Tests (No API Key Needed)

```bash
git clone https://github.com/torsion-labs/contextmax-evidence-gate.git
cd contextmax-evidence-gate
pip install -e ".[dev]"
pytest -v
```

### 2. Launch the Interactive `4M` Web Studio (Inspect `4.15M` Live Receipts Offline or Run Live)

```bash
contextmax-gate studio examples/incident_corpus --port 8765
# Open http://127.0.0.1:8765 -> click "Inspect Verified Live Receipt" (no API key required!)
```

### 3. Assemble the Real `~4.14M`-Token Megacorpus (or `~650k` Benchmark Tier) & Run Live

```bash
export SUBQ_API_KEY="your_subq_api_key"

# Build the ~4.14M-token tier (~1,024 real files, zero cloned filler)
python examples/generate_scale_corpus.py --target-tokens 4135000
contextmax-gate pack examples/scale_corpus

# Query real Python stdlib across >2M tokens with deterministic line & numeric verification
contextmax-gate ask examples/scale_corpus \
  "In the packed Python stdlib modules urllib/request.py and http/client.py, list all 10 classes defined directly with (BaseHandler): inheritance in urllib/request.py, and state the exact integer values assigned to _MAXLINE and _MAXHEADERS in http/client.py." \
  --html examples/live_python_stdlib_4m.html \
  --json-out examples/receipts/live_python_stdlib_4m.json

# Audit a Pull Request git diff with 100% modified-file coverage enforcement
contextmax-gate audit-diff examples/scale_corpus examples/sample_pr_regression.diff \
  --html examples/live_pr_diff_4m.html

# Reproduce the 30-call live 3-way LLM benchmark (~650k tier)
python examples/generate_scale_corpus.py --out examples/scale_corpus_650k --target-tokens 650000
contextmax-gate benchmark examples/scale_corpus_650k examples/cases_scale_10.json \
  --top-k 8 --max-repairs 1 --html examples/live_benchmark_3way_v04.html
```

### 4. Connect as an `MCP` Tool Server (OpenCode / Claude Code / Cursor)

```json
{
  "mcpServers": {
    "contextmax-evidence-gate": {
      "command": "contextmax-gate",
      "args": ["mcp"],
      "env": {
        "SUBQ_API_KEY": "your_subq_api_key"
      }
    }
  }
}
```

---

## 5. Security & Hardening

See [`SECURITY.md`](SECURITY.md):
- Pure Python standard library (`0` third-party runtime dependencies).
- Blocks symlink escapes and receipt path traversal, ignores `.env*` / `.git`, caps per-file size (`10 MB`), and neutralizes `<<<DOC` / `<<<END_DOC>>>` tag spoofing.
- Enforces `https://`, disables HTTP redirects (protecting `Authorization: Bearer`), caps API responses (`4 MB`), binds Web Studio strictly to `127.0.0.1` (`1 MB` POST cap), and escapes all HTML/DOM outputs against XSS.

---

## License

MIT — see [`LICENSE`](LICENSE).
