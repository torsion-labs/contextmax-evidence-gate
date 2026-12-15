# contextmax-evidence-gate (`v0.5.0`)

**Live Interactive 4.14M Receipt Explorer:** https://torsion-labs.github.io/contextmax-evidence-gate/

Deterministic citation, line-span, numeric, and policy-supersession verification for `4M`-token reasoning on **SubQ Savant (`subq-savant-1.4`)**, with cache-hot self-repair, a PR diff auditor, a stdio MCP server, and a localhost inspection studio.

- **Max single-call window measured:** `4,148,510 / 4,194,304` tokens (`98.91%`) on a `1,024`-file PR diff audit ([`live_pr_diff_4m.json`](examples/receipts/live_pr_diff_4m.json)).
- **Warm KV-cache behavior at `4.14M`:** `4,136,064 / 4,136,190` cached tokens (`99.997%`, `$0.043–$0.046`/call, `70–126 s`) across `N = 3` repeated cross-module `_pytest` queries ([`live_4m_vanilla_vs_gated_3runs.json`](examples/receipts/live_4m_vanilla_vs_gated_3runs.json)).
- **Multi-run benchmark (`108` live calls, `N = 3` × `12` cases × `3` modes at `652k` tokens):** Fair `Okapi BM25 Top-8 + Savant 1.4` scored **`8.0 / 12` (`[8–8]`)**, ungated `Vanilla Savant 1.4` scored **`11.67 / 12` (`[11–12]`)**, and `Savant 1.4 + Evidence Gate` scored **`12.0 / 12` (`[12–12]`)** ([`live_benchmark_3way_3runs.json`](examples/receipts/live_benchmark_3way_3runs.json)).
- **Zero third-party runtime dependencies** (`28` deterministic offline tests passing in CI on Python `3.10`, `3.12`, and `3.13`). Inspired by [`torsion-labs/evidence-gate`](https://github.com/torsion-labs/evidence-gate).

![ContextMax Evidence Gate — 4.14M Live Studio Demo](docs/studio_4m_demo.gif)

---

## 1. What It Does

Long-context models can ingest an entire repository in one pass, avoiding RAG chunking failures on multi-hop or repo-wide queries. However, under `temperature=1` at multi-million-token scale, an ungated model can still misattribute a file path prefix across distant directories, paraphrase a quote, omit a modified file in a PR diff, or cite a superseded policy document.

`contextmax-evidence-gate` wraps **SubQ Savant (`subq-savant-1.4`)** in a deterministic verification loop:
1. **Canonical Packing (`packer.py`):** Loads a directory into a byte-identical prefix (for KV-cache reuse at `$0.01/M` cached input), hashes every document with SHA-256, blocks symlink escapes / `.env*` files, and extracts explicit `Supersedes:` / `Superseded-By:` document headers.
2. **Deterministic Gate (`gate.py`, `audit.py`):** Before releasing an answer or audit claim, verifies that (a) every `doc_id` exists in the packed manifest, (b) every `exact_quote` matches verbatim with 1-based `:Lstart-Lend` line coordinates, (c) standalone numeric constants (including 1-digit values) and technical IDs in claims appear in verified quotes, (d) superseded documents are not cited without consulting the active replacement, and (e) `audit-diff` covers 100% of `+++ b/<path>` modified files.
3. **Cache-Hot Self-Repair (`pipeline.py`):** When the Gate rejects Round 0, it sends the exact deterministic failure diagnostic (e.g., suffix-matched `doc_id` from the manifest, missing PR file, or superseding directive path) back to Savant over the warm KV-cache prefix (`max_repairs=1`).

```mermaid
flowchart TB
    A["Repository + Docs + PR Diff (up to 4.14M tokens)"] --> B["CorpusPacker (SHA-256 + Boundary Guard + Supersession Headers)"]
    B --> C["Byte-Identical Prefix (Savant KV Cache @ $0.01/M)"]
    C --> D["SubQ Savant 1.4 (Atomic Claims + Verbatim Quotes)"]
    D --> E{"Deterministic Evidence Gate"}
    B --> E
    E -->|"1. Exact doc_id & SHA-256\n2. Verbatim quote & :Lxx-Lyy\n3. Active supersession check\n4. 1-digit numeric & ID grounding\n5. 100% PR diff +++ b/ coverage"| F["VERIFIED / CONTRADICTED Output + JSON Receipt"]
    E -->|"Misprefixed path / stale doc / paraphrased quote / omitted file"| G["Cache-Hot Self-Repair (max_repairs=1)"]
    G --> D
    F --> H["CLI · HTML Reports · Localhost Studio · MCP Server (stdio)"]
```

---

## 2. Empirical Results on `subq-savant-1.4` (All Backed by Committed JSON Receipts)

Every number below links directly to its committed JSON receipt in [`examples/receipts/`](examples/receipts/), produced by [`examples/run_live_verification_suite.py`](examples/run_live_verification_suite.py) and `contextmax-gate`. Cryptographic corpus manifests for the `Python 3.14.4` runs are committed in [`corpus_manifest_4m.json`](examples/receipts/corpus_manifest_4m.json) and [`corpus_manifest_650k.json`](examples/receipts/corpus_manifest_650k.json).

### 2.1 Multi-Run `3`-Way Benchmark at `652k` Tokens (`N = 3` Runs × `12` Cases × `3` Modes = `108` Live Calls)

All three modes run live on **`subq-savant-1.4`** over `178` unique files (`652,410` est. tokens: operational docs, `40` same-domain staging records, and real Python `stdlib`/`pip`/`_pytest` modules) using [`examples/cases_scale_12.json`](examples/cases_scale_12.json) (`8` answerable + `4` false-premise/unanswerable cases; `0` oracle anchor hints). The RAG baseline (`bm25_top8_savant_rag`) uses the exact same `subq-savant-1.4` model, is explicitly allowed to abstain (`answered=false`), and is exempted from chunk-boundary quote-clipping penalties.

| Mode (`subq-savant-1.4` across all 3) | Score Mean (`[min–max]`, `σ`) | Mean Cost / 12-Case Run | Mean Latency / Case | Empirical Behavior Across `3` Runs |
|---|---|---|---|---|
| **`bm25_top8_savant_rag`** *(Top-8 Okapi BM25 + Savant)* | **`8.00 / 12`** (`[8–8]`, `0.00`) | `$0.0048` (`$0.0004`/q) | `7.8 s` | Passed all `4/4` abstentions (`C08, C09, C10, C12`) in every run; **failed the same `4` structural cases in all `3` runs**: `C02` (silent WORM addendum), `C04` (5-file FIPS census flooded by staging decoys), `C05` (`2,700`-line `urllib/request.py` census), and `C11` (cross-module `_pytest` guard). |
| **`savant_4m_vanilla`** *(Full-Context Ungated)* | **`11.67 / 12`** (`[11–12]`, `0.58`) | `$0.1369` (`$0.0114`/q) | `23.9 s` | Full context resolves RAG's structural blind spots, but dropped `security/hsm_rotation.md` on `C01` in Run 2 (`11/12`) under `temperature=1`. |
| **`savant_4m_gated`** *(Full-Context + Gate + Self-Repair)* | **`12.00 / 12`** (`[12–12]`, `0.00`) | `$0.1876` (`$0.0156`/q) | `38.7 s` | **`36 / 36` passed across `3` runs**; caught and self-repaired `C02` live in Run 2 (`repairs=1`, `1,264,768` cached tokens). |

Receipt: [`examples/receipts/live_benchmark_3way_3runs.json`](examples/receipts/live_benchmark_3way_3runs.json) *(prior `v0.4` `10`-case receipt also retained in [`live_benchmark_3way_v04.json`](examples/receipts/live_benchmark_3way_v04.json))*.

### 2.2 `4.14M`-Token Ceiling Experiments (`1,021–1,024` Real Files)

| Ceiling Experiment (`subq-savant-1.4`) | Prompt Tokens | Output | Window Used (`4,194,304`) | Cached Tokens | Cost / Latency | Outcome & Receipt |
|---|---|---|---|---|---|---|
| **1. `N = 3` Cross-Module `_pytest` (`Vanilla` vs `Gated`)** | `4,135,977` – `4,136,190` / call | `1,190` – `9,055` | `98.71%` – `98.83%` | **`4,136,064` (`99.997%`)** on warm passes | `$0.415` (`138 s`) cold · **`$0.042–$0.046` (`43–126 s`) warm** | **Vanilla `2/3`** (Run 1 cited non-existent `q_packages/pytest/deprecated.py`) vs **Gated `3/3`** ([receipt](examples/receipts/live_4m_vanilla_vs_gated_3runs.json)) |
| **2. Python `stdlib` Query + Live Self-Repair (`ask`)** | `8,271,260` *(2 passes × `4.136M`)* | `10,705` | `98.73%` | **`4,134,016` (`99.96%` on repair)** | `$0.4604` (`273.9 s` total) | Round 0 misprefixed `urllib/request.py` (`0/10` valid paths); Gate rejected & self-repaired to **`12/12` `VERIFIED` lines** ([receipt](examples/receipts/live_python_stdlib_4m.json)) |
| **3. Pull Request Diff Audit (`audit-diff`)** | `4,135,895` | `12,615` | **`4,148,510` (`98.91%`)** | `0` *(cold worker)* | `$0.4199` (`270.3 s`) | **`4/4` PR changes audited** (`1 VERIFIED`, `3 CONTRADICTED`, `100%` file coverage) ([receipt](examples/receipts/live_pr_diff_4m.json)) |
| **4. Ceiling False-Premise Abstention (`2` traps)** | `4,136,148` & `4,136,151` | `329` & `4,473` | `98.62%` & `98.72%` | `0` *(cold)* | `$0.414`–`$0.416` (`166–190 s`) | **`2/2` clean abstentions** (`REFUSED_MODEL_DECLINED`) on non-existent `_MAX_TLS13_REKEY_BYTES` & `ExitCode.FIXTURE_LOOKUP_ERROR` ([receipt](examples/receipts/live_abstention_4m.json)) |
| **5. Full Postmortem Audit (`audit`)** | `4,134,947` | `10,024` | `4,144,971` (`98.82%`) | `0` *(cold)* | `$0.4185` (`238.4 s`) | `9/9` atomic claims (`3 VERIFIED`, `4 CONTRADICTED`, `2 UNSUPPORTED`) ([receipt](examples/receipts/live_audit_4m.json)) |
| **6. 4-Hop Start→End→Mid Chain (`ask`)** | `4,134,700` | `2,814` | `4,137,514` (`98.65%`) | `0` *(cold)* | `$0.4149` (`182.5 s`) | `VERIFIED` (`5` verbatim quotes + SHA-256 across Start, End & Middle) ([receipt](examples/receipts/live_4hop_4m.json)) |

### 2.3 Repeatability (`5/5`), `650k` PR Diff (`Round-0` vs `Gated`), and Live `MCP` Receipt

Committed in [`examples/receipts/live_repeatability_and_mcp.json`](examples/receipts/live_repeatability_and_mcp.json):
- **Q&A Repeatability (`5` consecutive runs at `632k`):** **`5 / 5` `VERIFIED`** (`632,448` cached tokens on runs 2–5).
- **PR Diff Audit (`3` runs at `632k`, Round-0 Ungated vs Final Gated):** Round-0 ungated passed **`2 / 3`** (Run 2 failed `CLM-1` verification), while Gated + Self-Repair passed **`3 / 3`** (firing `repairs=1` on Run 3).
- **Live `MCPServer` (`JSON-RPC 2.0` over `stdio`):** Verified end-to-end against `subq-savant-1.4` (`contextmax_ask_verified` → `VERIFIED`, `contextmax_audit_diff` → `1 VERIFIED · 3 CONTRADICTED · 0 gate_overrides`).

---

## 3. Latency & Cost Economics: When to Use `4M + Gate` vs. RAG

We report latency and cost directly rather than hiding them:

- **Interactive single-file Q&A / low-stakes chat:** Use `BM25 / vector RAG` (`~7.8 s`, `$0.0004`/query). At `652k` tokens, `Savant + Gate` is `~39×` more expensive on warm cache (`$0.0156`/query) and `~100×` more expensive on cold cache (`$0.048`/query).
- **Asynchronous high-stakes workflows:** `4.14M` cold prefill takes **`2.3 – 4.5 minutes`** (`$0.41–$0.46`), dropping to **`43 – 126 s`** and **`$0.042–$0.046`** (`~10×` cheaper) on warm KV-cache passes. This profile is designed for **CI Pull Request compliance gates, release audits, postmortem verification, and cross-repository architectural reviews**, where a silent citation or supersession error costs far more than 1–4 minutes and a few cents.

---

## 4. Limitations & Scope

1. **Benchmark size & authorship:** `cases_scale_12.json` contains `n = 12` author-written cases designed around known RAG vs. long-context failure modes (`5` cases interrogate real open-source Python `stdlib`/`_pytest` code; `7` interrogate `14` synthetic operational documents). Running `N = 3` repetitions (`108` calls) measures variance at `temperature=1` but is not a substitute for an external third-party benchmark.
2. **Local interpreter dependence for scale corpora:** `generate_scale_corpus.py` packs `stdlib`, `pip`, and `_pytest` from the local Python installation to avoid committing `15 MB` of third-party code. Different Python minor versions produce different aggregate file/token counts; exact manifests for our `Python 3.14.4` runs are committed in [`corpus_manifest_4m.json`](examples/receipts/corpus_manifest_4m.json) and [`corpus_manifest_650k.json`](examples/receipts/corpus_manifest_650k.json).
3. **Supersession graph scope:** `extract_supersession_edges` parses explicit header lines (`Supersedes:`, `Superseded-By:`, `Deprecated-By:`), which match ADR/RFC/governance conventions. Arbitrary source code without explicit supersession headers will not produce edges; the `~970` Python files simply verify that the header-anchored regex does not false-trigger on ordinary docstrings.
4. **Literal provenance vs. semantic entailment:** The Gate guarantees that cited files exist, quotes are verbatim with exact line numbers, standalone numeric constants match, and active superseding directives are consulted. It does not perform full logical entailment verification on paraphrased non-numeric prose; human or CI reviewers should still inspect the highlighted line spans in the HTML report or Web Studio.
5. **Cold-start latency & KV-cache routing:** Warm prefix-cache hits (`$0.01/M`) depend on provider-side worker routing and TTL; cold workers incur full `$0.10/M` prefill cost and `2.3–4.5 min` latency at `4.14M` tokens.

---

## 5. Quick Start (Zero Runtime Dependencies)

### 1. Run the `28` Deterministic Offline Tests (No API Key Needed)

```bash
git clone https://github.com/torsion-labs/contextmax-evidence-gate.git
cd contextmax-evidence-gate
pip install -e ".[dev]"
pytest -v
```

### 2. Inspect All Committed `4.14M` Receipts Offline in Localhost Web Studio

```bash
contextmax-gate studio examples/incident_corpus --port 8765
# Open http://127.0.0.1:8765 -> select any receipt -> click "Inspect Verified Live Receipt"
```

Static high-resolution Studio view: [`docs/studio_4m_receipt.png`](docs/studio_4m_receipt.png).

### 3. Reproduce Live Benchmarks & `4.14M` Ceiling Receipts

```bash
export SUBQ_API_KEY="your_subq_api_key"

# Assemble 650k and 4.14M corpora with cryptographic manifests
python examples/generate_scale_corpus.py --out examples/scale_corpus_650k --target-tokens 650000 \
  --manifest-out examples/receipts/corpus_manifest_650k.json
python examples/generate_scale_corpus.py --out examples/scale_corpus --target-tokens 4130000 \
  --manifest-out examples/receipts/corpus_manifest_4m.json

# Reproduce the 4.14M ceiling suite (abstention + N=3 Vanilla vs Gated)
python examples/run_live_verification_suite.py --suite ceiling-4m --runs 3

# Reproduce 5/5 repeatability, 3/3 PR diff, live MCP, and N=3 12-case 3-way benchmark (108 calls)
python examples/run_live_verification_suite.py --suite benchmark-650k --runs 3
```

### 4. Connect as a `stdio` MCP Server (OpenCode / Claude Code / Cursor)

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

## Security & License

See [`SECURITY.md`](SECURITY.md) for boundary, transport (`https://`, redirect disabled, `4 MB` response cap), receipt path-traversal, and XSS safeguards. Licensed under **MIT** — see [`LICENSE`](LICENSE).
