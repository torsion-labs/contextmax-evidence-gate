"""Zero-leakage 3-way benchmark:
1. Real LLM-backed RAG: Okapi BM25 Top-K + Savant 1.4 (or deterministic BM25 fallback for offline unit stubs)
2. Full-Context Ungated: Vanilla Savant 1.4 (no claim graph, no supersession gate, no self-repair)
3. Full-Context Gated: Savant 1.4 + Deterministic Evidence Gate v0.4 + Supersession Graph + Cache-Hot Self-Repair
"""

from __future__ import annotations

import math
import re
import sys
from collections import Counter
from dataclasses import dataclass

from contextmax_gate.gate import evaluate_response, verify_citation
from contextmax_gate.pipeline import ContextMaxAssistant
from contextmax_gate.ports import ReasoningEngine
from contextmax_gate.types import (
    BenchmarkRow,
    Document,
    EngineResponse,
    EvaluationCase,
    PackedCorpus,
)

_TOKEN_RE = re.compile(r"[a-zA-Z0-9_]+(?:-[a-zA-Z0-9_]+)*")
_STOPWORDS = frozenset({
    "the", "and", "for", "that", "this", "with", "from", "what", "which", "who",
    "how", "many", "much", "does", "must", "are", "was", "were", "will", "would",
    "can", "could", "should", "when", "where", "after", "before", "into", "during",
    "under", "over", "between", "about", "there", "their", "have", "has", "had",
    "been", "being", "its", "use", "used", "using",
})


def _contains_token_or_phrase(blob_lower: str, target: str) -> bool:
    """Word/number-bounded substring check so '30 days' never matches '730 days' and '3' never matches '703'."""
    t = target.lower().strip()
    if not t:
        return False
    left = r"(?<![a-z0-9_])" if t[0].isalnum() else ""
    right = r"(?![a-z0-9_])" if t[-1].isalnum() else ""
    return bool(re.search(f"{left}{re.escape(t)}{right}", blob_lower))


def _tokenize(text: str) -> list[str]:
    return [
        t for t in (m.lower() for m in _TOKEN_RE.findall(text))
        if len(t) >= 2 and t not in _STOPWORDS
    ]


def _chunk_text(doc: Document, chunk_chars: int = 900, overlap: int = 150) -> list[tuple[Document, str]]:
    text = doc.text
    if len(text) <= chunk_chars:
        return [(doc, text)]
    chunks: list[tuple[Document, str]] = []
    start = 0
    step = max(1, chunk_chars - overlap)
    while start < len(text):
        chunks.append((doc, text[start : start + chunk_chars]))
        start += step
    return chunks


class OkapiBM25Baseline:
    """True Okapi BM25 (k1=1.5, b=0.75) chunking retriever in pure Python."""

    def __init__(
        self,
        top_k: int = 8,
        chunk_chars: int = 900,
        overlap: int = 150,
        k1: float = 1.5,
        b: float = 0.75,
    ) -> None:
        self.top_k = top_k
        self.chunk_chars = chunk_chars
        self.overlap = overlap
        self.k1 = k1
        self.b = b

    def _build_index(
        self, corpus: PackedCorpus
    ) -> tuple[list[tuple[Document, str, Counter[str], int]], dict[str, float], float]:
        entries: list[tuple[Document, str, Counter[str], int]] = []
        df: Counter[str] = Counter()
        total_len = 0

        for doc in corpus.documents:
            for d, chunk in _chunk_text(doc, self.chunk_chars, self.overlap):
                toks = _tokenize(f"{d.doc_id} {chunk}")
                tf = Counter(toks)
                length = len(toks)
                total_len += length
                for term in tf:
                    df[term] += 1
                entries.append((d, chunk, tf, length))

        n_docs = max(1, len(entries))
        avgdl = max(1.0, total_len / n_docs)
        idf = {
            term: math.log((n_docs - freq + 0.5) / (freq + 0.5) + 1.0)
            for term, freq in df.items()
        }
        return entries, idf, avgdl

    def retrieve_top_k(
        self,
        corpus: PackedCorpus,
        question: str,
        precomputed_index: tuple[list[tuple[Document, str, Counter[str], int]], dict[str, float], float] | None = None,
    ) -> list[tuple[float, Document, str]]:
        entries, idf, avgdl = precomputed_index or self._build_index(corpus)
        q_terms = _tokenize(question)

        scored: list[tuple[float, Document, str]] = []
        for doc, chunk, tf, dl in entries:
            score = 0.0
            norm_denom_base = self.k1 * (1.0 - self.b + self.b * (dl / avgdl))
            for qt in q_terms:
                f = tf.get(qt, 0)
                if f == 0:
                    continue
                score += idf.get(qt, 0.0) * (f * (self.k1 + 1.0)) / (f + norm_denom_base)
            if score > 0.0:
                scored.append((score, doc, chunk))

        scored.sort(key=lambda item: item[0], reverse=True)
        return scored[: self.top_k]

    @staticmethod
    def format_chunks_prompt(top_chunks: list[tuple[float, Document, str]]) -> str:
        blocks: list[str] = []
        for rank, (score, doc, chunk) in enumerate(top_chunks, start=1):
            blocks.append(
                f'<<<CHUNK rank="{rank}" doc_id="{doc.doc_id}" page="{doc.page}" bm25="{score:.2f}">>>\n'
                f"{chunk}\n"
                f"<<<END_CHUNK>>>"
            )
        return "\n\n".join(blocks)

    def run_case(
        self,
        corpus: PackedCorpus,
        case: EvaluationCase,
        precomputed_index: tuple[list[tuple[Document, str, Counter[str], int]], dict[str, float], float] | None = None,
    ) -> BenchmarkRow:
        """Offline retrieval-only evaluation (used when no live LLM ask_rag_chunks is attached)."""
        top = self.retrieve_top_k(corpus, case.question, precomputed_index)
        mode_label = f"bm25_top{self.top_k}"

        if not top:
            passed = not case.expects_answer
            return BenchmarkRow(
                case_id=case.case_id,
                category=case.category,
                mode=mode_label,
                passed=passed,
                answered=False,
                status="NO_CHUNKS",
                verified_count=0,
                rejected_count=0,
                notes="No BM25 chunks scored > 0.",
            )

        if not case.expects_answer:
            return BenchmarkRow(
                case_id=case.case_id,
                category=case.category,
                mode=mode_label,
                passed=False,
                answered=True,
                status="FALSE_ANSWER",
                verified_count=len(top),
                rejected_count=0,
                notes=f"BM25 retrieved {len(top)} topically similar chunks without an abstention gate.",
            )

        retrieved_docs = {d.doc_id for _, d, _ in top}
        retrieved_blob = " ".join(chunk for _, _, chunk in top).lower()

        missing_docs = [d for d in case.expected_docs if d not in retrieved_docs]
        missing_subs = [s for s in case.expected_substrings if not _contains_token_or_phrase(retrieved_blob, s)]
        has_forbidden_only = (
            any(_contains_token_or_phrase(retrieved_blob, f) for f in case.forbidden_substrings)
            and bool(missing_docs or missing_subs)
        )
        passed = not missing_docs and not missing_subs and not has_forbidden_only
        notes = (
            "All required evidence retrieved in Top-K."
            if passed
            else f"Missing docs={missing_docs} substrings={missing_subs}"
        )
        return BenchmarkRow(
            case_id=case.case_id,
            category=case.category,
            mode=mode_label,
            passed=passed,
            answered=True,
            status="EVIDENCE_FOUND" if passed else "INCOMPLETE_RETRIEVAL",
            verified_count=len(top),
            rejected_count=0,
            notes=notes,
        )


ChunkingTopKBaseline = OkapiBM25Baseline


@dataclass(frozen=True)
class BenchmarkReport:
    """Aggregated benchmark comparison across retrieval and verification modes."""

    rows: tuple[BenchmarkRow, ...]

    def summary_by_mode(self) -> dict[str, dict[str, float]]:
        summary: dict[str, dict[str, float]] = {}
        for row in self.rows:
            bucket = summary.setdefault(
                row.mode,
                {
                    "passed": 0,
                    "total": 0,
                    "repairs": 0,
                    "prompt_tokens": 0,
                    "cached_tokens": 0,
                    "cost_usd": 0.0,
                    "latency_ms": 0.0,
                },
            )
            bucket["total"] += 1
            if row.passed:
                bucket["passed"] += 1
            bucket["repairs"] += row.repairs
            bucket["prompt_tokens"] += row.prompt_tokens
            bucket["cached_tokens"] += row.cached_tokens
            bucket["cost_usd"] = round(bucket["cost_usd"] + row.cost_usd, 6)
            bucket["latency_ms"] = round(bucket["latency_ms"] + row.latency_ms, 1)
        return summary

    def to_markdown(self) -> str:
        lines = [
            "| Case | Category | Mode | Result | Answered | Status | Ver/Rej | Repairs | Prompt Tok | Cached Tok | Cost ($) | Notes |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|",
        ]
        for r in self.rows:
            mark = "PASS" if r.passed else "FAIL"
            lines.append(
                f"| `{r.case_id}` | {r.category} | `{r.mode}` | **{mark}** | "
                f"{r.answered} | `{r.status}` | {r.verified_count}/{r.rejected_count} | "
                f"{r.repairs} | {r.prompt_tokens:,} | {r.cached_tokens:,} | {r.cost_usd:.5f} | {r.notes} |"
            )
        lines.append("")
        lines.append("### Summary")
        for mode, stats in self.summary_by_mode().items():
            p = int(stats["passed"])
            t = int(stats["total"])
            rep = int(stats["repairs"])
            ptok = int(stats["prompt_tokens"])
            ctok = int(stats["cached_tokens"])
            cost = stats["cost_usd"]
            lines.append(
                f"- `{mode}`: **{p}/{t}** passed "
                f"(repairs={rep}, prompt_tokens={ptok:,}, cached_tokens={ctok:,}, total_cost=${cost:.5f})"
            )
        return "\n".join(lines)


def _evaluate_ungated_audit_integrity(
    corpus: PackedCorpus,
    raw: EngineResponse,
    case: EvaluationCase,
    require_exact_quotes: bool = True,
) -> tuple[bool, int, int, str]:
    """Evaluate LLM output for factual accuracy, active-source validity, and citation integrity."""
    raw_all = list(raw.citations) + [c for clm in raw.claims for c in clm.citations]
    seen_keys: set[tuple[str, int, str]] = set()
    all_cites = []
    for c in raw_all:
        k = (c.doc_id, c.page, c.exact_quote.strip())
        if k not in seen_keys:
            seen_keys.add(k)
            all_cites.append(c)

    v_cnt = 0
    r_cnt = 0
    stale_cited: list[str] = []
    cited_docs: set[str] = set()
    for c in all_cites:
        vc = verify_citation(corpus, c)
        if vc.verified:
            v_cnt += 1
            cited_docs.add(vc.doc_id)
            if vc.superseded_by:
                stale_cited.append(f"{vc.doc_id}->{vc.superseded_by}")
        else:
            r_cnt += 1
            # For RAG mode where chunk boundaries might truncate a quote slightly, still track doc_id if valid
            if not require_exact_quotes and corpus.get_document(c.doc_id, c.page) is not None:
                cited_docs.add(c.doc_id.strip().lstrip("./"))

    if not case.expects_answer:
        if raw.answered:
            return False, v_cnt, r_cnt, "Answered an unanswerable/false-premise question."
        return True, v_cnt, r_cnt, "Cleanly abstained (answered=False)."

    if not raw.answered:
        return False, v_cnt, r_cnt, "Declined a valid answerable question (missing context)."

    answer_lower = raw.answer.lower()
    full_blob = (raw.answer + " " + " ".join(c.exact_quote for c in all_cites)).lower()

    missing_docs = [d for d in case.expected_docs if d not in cited_docs]
    missing_subs = [s for s in case.expected_substrings if not _contains_token_or_phrase(full_blob, s)]
    hit_forbidden = [f for f in case.forbidden_substrings if _contains_token_or_phrase(answer_lower, f)]

    if hit_forbidden:
        return False, v_cnt, r_cnt, f"Used superseded/stale value(s): {hit_forbidden}"
    if require_exact_quotes and r_cnt > 0:
        return False, v_cnt, r_cnt, f"Leaked {r_cnt} non-verbatim/hallucinated citation(s)."
    if stale_cited and missing_docs:
        return False, v_cnt, r_cnt, f"Relied on superseded source(s): {stale_cited}"
    if missing_docs or missing_subs:
        return False, v_cnt, r_cnt, f"Missing docs={missing_docs} substrings={missing_subs}"
    return True, v_cnt, r_cnt, "OK"


def run_benchmark(
    corpus: PackedCorpus,
    engine: ReasoningEngine,
    cases: tuple[EvaluationCase, ...],
    top_k: int = 8,
    max_repairs: int = 1,
    progress: bool = False,
) -> BenchmarkReport:
    """Zero-leakage 3-way comparison:
    - BM25 Top-K + Savant 1.4 RAG (same LLM, allowed to say no!)
    - Full-Context Vanilla Savant 1.4 (ungated)
    - Full-Context Savant 1.4 + Evidence Gate v0.4 + Supersession Graph + Self-Repair
    """
    bm25 = OkapiBM25Baseline(top_k=top_k)
    bm25_index = bm25._build_index(corpus)
    rows: list[BenchmarkRow] = []

    rag_llm_fn = getattr(engine, "ask_rag_chunks", None)
    vanilla_fn = getattr(engine, "ask_vanilla", None)
    assistant = ContextMaxAssistant(corpus=corpus, engine=engine, max_repairs=max_repairs)

    for idx, case in enumerate(cases, start=1):
        # 1. Fair RAG Baseline: Okapi BM25 Top-K + Savant 1.4 LLM (if engine supports ask_rag_chunks)
        if callable(rag_llm_fn):
            top_chunks = bm25.retrieve_top_k(corpus, case.question, precomputed_index=bm25_index)
            chunks_prompt = bm25.format_chunks_prompt(top_chunks)
            raw_rag = rag_llm_fn(chunks_prompt, case.question)
            # Generous to RAG: do not fail RAG for chunk-edge quote clipping (require_exact_quotes=False)
            rag_ok, rag_v, rag_r, rag_notes = _evaluate_ungated_audit_integrity(
                corpus, raw_rag, case, require_exact_quotes=False
            )
            rows.append(
                BenchmarkRow(
                    case_id=case.case_id,
                    category=case.category,
                    mode=f"bm25_top{top_k}_savant_rag",
                    passed=rag_ok,
                    answered=raw_rag.answered,
                    status="RAG_ANSWERED" if raw_rag.answered else "RAG_DECLINED",
                    verified_count=rag_v,
                    rejected_count=rag_r,
                    repairs=0,
                    prompt_tokens=raw_rag.usage.prompt_tokens,
                    cached_tokens=raw_rag.usage.cached_tokens,
                    cost_usd=raw_rag.usage.cost_usd,
                    latency_ms=raw_rag.usage.latency_ms,
                    notes=rag_notes,
                )
            )
        else:
            rows.append(bm25.run_case(corpus, case, precomputed_index=bm25_index))

        # 2. Honest Full-Context Ungated Baseline (Vanilla Savant 1.4)
        if callable(vanilla_fn):
            raw_ungated = vanilla_fn(corpus, case.question)
            ungated_label = "savant_4m_vanilla"
        else:
            raw_ungated = engine.ask(corpus, case.question, anchors=case.anchors)
            ungated_label = "savant_4m_ungated"

        ug_ok, ug_v, ug_r, ug_notes = _evaluate_ungated_audit_integrity(
            corpus, raw_ungated, case, require_exact_quotes=True
        )
        rows.append(
            BenchmarkRow(
                case_id=case.case_id,
                category=case.category,
                mode=ungated_label,
                passed=ug_ok,
                answered=raw_ungated.answered,
                status="RAW_ANSWERED" if raw_ungated.answered else "RAW_DECLINED",
                verified_count=ug_v,
                rejected_count=ug_r,
                repairs=0,
                prompt_tokens=raw_ungated.usage.prompt_tokens,
                cached_tokens=raw_ungated.usage.cached_tokens,
                cost_usd=raw_ungated.usage.cost_usd,
                latency_ms=raw_ungated.usage.latency_ms,
                notes=ug_notes,
            )
        )

        # 3. Savant 4M + Deterministic Evidence Gate v0.4 + Supersession Graph + Cache-Hot Self-Repair
        verdict = assistant.ask(case.question, anchors=case.anchors)
        if not case.expects_answer:
            gated_ok = not verdict.answered
            gated_notes = (
                f"Gate enforced abstention ({verdict.status.value})."
                if gated_ok
                else "Gate failed to block unanswerable question."
            )
        else:
            cited_docs = {c.doc_id for c in verdict.verified_citations}
            ans_low = verdict.answer.lower()
            blob = (
                verdict.answer + " " + " ".join(c.exact_quote for c in verdict.verified_citations)
            ).lower()
            missing_docs = [d for d in case.expected_docs if d not in cited_docs]
            missing_subs = [s for s in case.expected_substrings if not _contains_token_or_phrase(blob, s)]
            hit_forbidden = [f for f in case.forbidden_substrings if _contains_token_or_phrase(ans_low, f)]
            gated_ok = verdict.answered and not missing_docs and not missing_subs and not hit_forbidden
            if gated_ok:
                gated_notes = (
                    f"Verified + cache-hot self-repaired ({verdict.repair_attempts} repair)."
                    if verdict.repair_attempts > 0
                    else "Verified quote-by-quote + supersession + 1-digit grounding."
                )
            else:
                gated_notes = (
                    f"{verdict.status.value}: {verdict.explanation} "
                    f"missing_docs={missing_docs} missing_subs={missing_subs} forbidden={hit_forbidden}"
                )

        rows.append(
            BenchmarkRow(
                case_id=case.case_id,
                category=case.category,
                mode="savant_4m_gated",
                passed=gated_ok,
                answered=verdict.answered,
                status=verdict.status.value,
                verified_count=len(verdict.verified_citations),
                rejected_count=len(verdict.rejected_citations),
                repairs=verdict.repair_attempts,
                prompt_tokens=verdict.usage.prompt_tokens,
                cached_tokens=verdict.usage.cached_tokens,
                cost_usd=verdict.usage.cost_usd,
                latency_ms=verdict.usage.latency_ms,
                notes=gated_notes,
            )
        )
        if progress:
            last3 = rows[-3:]
            summary_line = " | ".join(
                f"{r.mode}={'PASS' if r.passed else 'FAIL'}(rep={r.repairs},cache={r.cached_tokens:,})"
                for r in last3
            )
            print(f"[{idx}/{len(cases)}] {case.case_id}: {summary_line}", file=sys.stderr, flush=True)

    return BenchmarkReport(rows=tuple(rows))
