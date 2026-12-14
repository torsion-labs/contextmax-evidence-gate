"""Zero-dependency HTTP client for SubQ Savant 1.4 optimized for 4M-token payloads & KV prefix caching."""

from __future__ import annotations

import gzip
import json
import os
from time import perf_counter, sleep
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from contextmax_gate.types import (
    EngineResponse,
    PackedCorpus,
    RawCitation,
    RawClaim,
    TokenUsage,
)

DEFAULT_BASE_URL = "https://api.subq.ai"
DEFAULT_MODEL = "subq-savant-1.4"
MAX_RESPONSE_BYTES = 4 * 1024 * 1024  # 4 MB cap on JSON response

# Public SubQ Savant 1.4 pricing (USD per 1M tokens)
PRICE_INPUT_PER_M = 0.10
PRICE_CACHED_PER_M = 0.01
PRICE_OUTPUT_PER_M = 0.50

# Minimal neutral system prompt shared across Vanilla, Gated Q&A, Self-Repair, Doc Audit, and Diff Audit
# so ALL modes share the exact 4M-token KV prefix cache without leaking framework instructions into Vanilla!
BASE_SYSTEM_PROMPT = (
    "You operate strictly over the provided CORPUS documents wrapped in "
    '<<<DOC id="..." page="..." sha256="...">>> ... <<<END_DOC>>>. '
    "Never use outside knowledge. Respond with a single valid JSON object and no markdown fences."
)

GATED_PROTOCOL_RULES = (
    "EVIDENCE-GATE PROTOCOL RULES:\n"
    "1. Decompose findings into atomic claims[] where every number, duration, or technical ID stated in "
    "a claim MUST appear verbatim inside that claim's exact_quote citations (do not put unquoted "
    "meta-numbering like '1 of 5' inside claim statements; attach one citation per cited item/file).\n"
    "2. Copy every exact_quote CHARACTER-FOR-CHARACTER from the source document (no '...' ellipses).\n"
    "3. Respect governance chronology: if a document is superseded by a newer directive, apply the active directive.\n"
    "4. If the corpus lacks verbatim evidence for any required premise, set answered=false.\n"
    "JSON SCHEMA:\n"
    "{\n"
    '  "answered": boolean,\n'
    '  "answer": string,\n'
    '  "claims": [{"claim_id": "CLM-1", "statement": string, '
    '"verdict": "SUPPORTED"|"CONTRADICTED"|"UNSUPPORTED", '
    '"citations": [{"doc_id": string, "page": 1, "exact_quote": string}]}],\n'
    '  "citations": [{"doc_id": string, "page": 1, "exact_quote": string}],\n'
    '  "reasoning_notes": string\n'
    "}"
)


class _NoRedirectHandler(HTTPRedirectHandler):
    """Prevent leaking Bearer tokens across HTTP redirects."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    obj: dict[str, object] = {}
    for key, val in pairs:
        if key in obj:
            raise ValueError(f"Duplicate JSON key in model response: {key}")
        obj[key] = val
    return obj


def _strip_code_fences(raw: str) -> str:
    text = raw.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    return text


def compute_usage(usage_dict: dict[str, object] | None, latency_ms: float) -> TokenUsage:
    """Compute token usage and USD cost from a Savant API usage payload."""
    if not isinstance(usage_dict, dict):
        return TokenUsage(latency_ms=round(latency_ms, 2))

    prompt_tokens = int(usage_dict.get("prompt_tokens") or 0)
    completion_tokens = int(usage_dict.get("completion_tokens") or 0)
    details = usage_dict.get("prompt_tokens_details")
    cached_tokens = 0
    if isinstance(details, dict):
        cached_tokens = int(details.get("cached_tokens") or 0)

    uncached = max(0, prompt_tokens - cached_tokens)
    cost = (
        uncached * PRICE_INPUT_PER_M
        + cached_tokens * PRICE_CACHED_PER_M
        + completion_tokens * PRICE_OUTPUT_PER_M
    ) / 1_000_000.0

    return TokenUsage(
        prompt_tokens=prompt_tokens,
        cached_tokens=cached_tokens,
        completion_tokens=completion_tokens,
        cost_usd=round(cost, 6),
        latency_ms=round(latency_ms, 2),
    )


def _parse_citations_list(raw_list: object) -> tuple[RawCitation, ...]:
    if not isinstance(raw_list, list):
        raise ValueError("Citations field must be a list")
    out: list[RawCitation] = []
    for item in raw_list:
        if not isinstance(item, dict):
            raise ValueError("Each citation must be a JSON object")
        out.append(
            RawCitation(
                doc_id=str(item.get("doc_id") or "").strip(),
                page=int(item.get("page") or 1),
                exact_quote=str(item.get("exact_quote") or ""),
            )
        )
    return tuple(out)


def parse_savant_payload(
    raw_json_str: str,
    usage: TokenUsage | None = None,
    model: str = DEFAULT_MODEL,
) -> EngineResponse:
    """Parse and validate strict JSON output (supporting both claims[] and citations[])."""
    cleaned = _strip_code_fences(raw_json_str)
    data = json.loads(cleaned, object_pairs_hook=_reject_duplicate_keys)
    if not isinstance(data, dict):
        raise ValueError("Savant output must be a JSON object")

    answered = data.get("answered")
    if not isinstance(answered, bool):
        raise ValueError("Field 'answered' must be a boolean")

    answer = str(data.get("answer") or "").strip()
    notes = str(data.get("reasoning_notes") or "").strip()

    top_citations = _parse_citations_list(data.get("citations") or [])

    raw_claims_data = data.get("claims") or []
    if not isinstance(raw_claims_data, list):
        raise ValueError("Field 'claims' must be a list")

    claims: list[RawClaim] = []
    claim_citations_flat: list[RawCitation] = []
    for idx, c_item in enumerate(raw_claims_data, start=1):
        if not isinstance(c_item, dict):
            raise ValueError("Each claim must be a JSON object")
        c_cits = _parse_citations_list(c_item.get("citations") or [])
        claim_citations_flat.extend(c_cits)
        claims.append(
            RawClaim(
                claim_id=str(c_item.get("claim_id") or f"CLM-{idx}"),
                statement=str(c_item.get("statement") or "").strip(),
                verdict=str(c_item.get("verdict") or "SUPPORTED").upper().strip(),
                citations=c_cits,
                explanation=str(c_item.get("explanation") or "").strip(),
            )
        )

    merged_citations = top_citations if top_citations else tuple(claim_citations_flat)

    return EngineResponse(
        answered=answered,
        answer=answer,
        citations=merged_citations,
        claims=tuple(claims),
        reasoning_notes=notes,
        usage=usage or TokenUsage(),
        model=model,
    )


def _corpus_prefix(corpus: PackedCorpus) -> str:
    """Byte-identical prefix across all modes to maximize Savant 4M KV-cache hits."""
    return f"CORPUS:\n{corpus.prompt_text}\n<<<END_CORPUS>>>\n\n"


def _supersession_hint(corpus: PackedCorpus) -> str:
    if not corpus.supersession_edges:
        return ""
    edges_str = "; ".join(f"{old} -> {new}" for old, new in corpus.supersession_edges)
    return f"\nDETECTED CORPUS SUPERSESSION GRAPH (old -> active): {edges_str}\n"


class SubQSavantClient:
    """ReasoningEngine backed by SubQ Savant 1.4 with 4M-token transport & prefix-cache support."""

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str = DEFAULT_BASE_URL,
        model: str = DEFAULT_MODEL,
        max_tokens: int = 32768,
        timeout_seconds: int = 480,
    ) -> None:
        resolved_key = (api_key or os.environ.get("SUBQ_API_KEY") or "").strip()
        if (
            not resolved_key
            or not resolved_key.isascii()
            or any(ch.isspace() or not ch.isprintable() for ch in resolved_key)
        ):
            raise ValueError(
                "A valid printable ASCII SUBQ_API_KEY is required (set env var or pass api_key=...)."
            )
        parsed = urlsplit(base_url.rstrip("/"))
        if parsed.scheme != "https" or not parsed.netloc:
            raise ValueError("base_url must use https:// with a valid host")
        self.api_key = resolved_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.max_tokens = max_tokens
        self.timeout_seconds = timeout_seconds
        self._opener = build_opener(_NoRedirectHandler())

    def _call_chat(self, user_content: str) -> EngineResponse:
        payload = {
            "model": self.model,
            "temperature": 1,
            "max_tokens": self.max_tokens,
            "messages": [
                {"role": "system", "content": BASE_SYSTEM_PROMPT},
                {"role": "user", "content": user_content},
            ],
        }
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        raw_resp: dict[str, object] = {}
        latency_ms = 0.0
        for attempt in range(3):
            req = Request(
                f"{self.base_url}/v1/chat/completions",
                data=body,
                method="POST",
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                    "Accept-Encoding": "gzip",
                },
            )
            t0 = perf_counter()
            try:
                with self._opener.open(req, timeout=self.timeout_seconds) as resp:
                    raw_bytes = resp.read(MAX_RESPONSE_BYTES + 1)
                    if len(raw_bytes) > MAX_RESPONSE_BYTES:
                        raise RuntimeError("SubQ API response exceeded 4 MB safety cap")
                    if resp.headers.get("Content-Encoding", "").lower() == "gzip":
                        raw_bytes = gzip.decompress(raw_bytes)
                    raw_resp = json.loads(raw_bytes.decode("utf-8"))
                latency_ms = (perf_counter() - t0) * 1000.0
                break
            except HTTPError as exc:
                err_bytes = exc.read(600)
                if exc.headers and exc.headers.get("Content-Encoding", "").lower() == "gzip":
                    try:
                        err_bytes = gzip.decompress(err_bytes)
                    except OSError:
                        pass
                detail = err_bytes.decode("utf-8", errors="replace")
                exc.close()
                if exc.code in {429, 500, 502, 503, 504} and attempt < 2:
                    sleep(3.0 * (attempt + 1))
                    continue
                raise RuntimeError(f"SubQ API HTTP {exc.code}: {detail}") from exc
            except (URLError, TimeoutError) as exc:
                if attempt < 2:
                    sleep(3.0 * (attempt + 1))
                    continue
                reason = getattr(exc, "reason", str(exc))
                raise RuntimeError(f"SubQ API transport error: {reason}") from exc

        choices = raw_resp.get("choices") or []
        if not choices:
            raise RuntimeError("SubQ API returned no choices")
        choice = choices[0]
        if choice.get("finish_reason") == "length":
            u_dbg = raw_resp.get("usage") or {}
            raise RuntimeError(
                f"SubQ Savant output truncated (finish_reason=length, max_tokens={self.max_tokens}, usage={u_dbg})"
            )

        content = (choice.get("message") or {}).get("content") or ""
        usage = compute_usage(raw_resp.get("usage"), latency_ms)
        return parse_savant_payload(content, usage=usage, model=self.model)

    def ask_rag_chunks(self, retrieved_chunks_prompt: str, question: str) -> EngineResponse:
        """Honest LLM-backed RAG baseline: same Savant 1.4 model given ONLY Top-K BM25 chunks."""
        user_content = (
            f"RETRIEVED_CHUNKS (Top-K BM25):\n{retrieved_chunks_prompt}\n<<<END_CHUNKS>>>\n\n"
            "Answer the question using ONLY the RETRIEVED_CHUNKS above. "
            "If the retrieved chunks do not contain complete evidence to answer every part of the question, "
            "set \"answered\" to false.\n"
            f"QUESTION: {question}\n\n"
            "Return JSON: "
            '{"answered": boolean, "answer": string, '
            '"citations": [{"doc_id": string, "page": 1, "exact_quote": string}]}'
        )
        return self._call_chat(user_content)

    def ask_vanilla(self, corpus: PackedCorpus, question: str) -> EngineResponse:
        """Honest ungated 4M baseline: standard JSON prompt without claim graph, supersession map, or repair."""
        task = (
            f"Answer the following question using ONLY the CORPUS above. "
            "If the answer is not in the corpus, set \"answered\" to false.\n"
            f"QUESTION: {question}\n\n"
            "Return JSON: "
            '{"answered": boolean, "answer": string, '
            '"citations": [{"doc_id": string, "page": 1, "exact_quote": string}]}'
        )
        return self._call_chat(_corpus_prefix(corpus) + task)

    def ask(
        self,
        corpus: PackedCorpus,
        question: str,
        anchors: tuple[str, ...] = (),
    ) -> EngineResponse:
        """Round-0 Evidence-Gate pass: NO pre-chewed supersession hints so the Gate catches stale citations live."""
        anchor_note = (
            f"\nUSER-SPECIFIED QUESTION CONSTRAINTS: {', '.join(anchors)}"
            if anchors
            else ""
        )
        task = (
            f"{GATED_PROTOCOL_RULES}\n"
            f"MODE: QUESTION_ANSWERING\n"
            f"QUESTION:\n{question}{anchor_note}\n\n"
            "Return ONLY the JSON object."
        )
        return self._call_chat(_corpus_prefix(corpus) + task)

    def repair_ask(
        self,
        corpus: PackedCorpus,
        question: str,
        previous_response: EngineResponse,
        gate_feedback: str,
        anchors: tuple[str, ...] = (),
    ) -> EngineResponse:
        """Cache-hot self-repair pass sharing the exact byte-identical 4M CORPUS prefix."""
        prev_summary = json.dumps(
            {
                "answered": previous_response.answered,
                "answer": previous_response.answer,
                "claims": [
                    {
                        "claim_id": clm.claim_id,
                        "statement": clm.statement,
                        "verdict": clm.verdict,
                        "citations": [
                            {"doc_id": cit.doc_id, "page": cit.page, "exact_quote": cit.exact_quote}
                            for cit in clm.citations
                        ],
                    }
                    for clm in previous_response.claims
                ],
                "citations": [
                    {"doc_id": cit.doc_id, "page": cit.page, "exact_quote": cit.exact_quote}
                    for cit in previous_response.citations
                ],
            },
            ensure_ascii=False,
        )
        task = (
            f"{GATED_PROTOCOL_RULES}\n"
            f"{_supersession_hint(corpus)}\n"
            f"MODE: SELF_REPAIR_AFTER_DETERMINISTIC_GATE_REJECTION\n"
            f"QUESTION:\n{question}\n\n"
            f"PREVIOUS_ATTEMPT:\n{prev_summary}\n\n"
            f"DETERMINISTIC_GATE_DIAGNOSTIC:\n{gate_feedback}\n\n"
            "Fix every flagged issue using exact character-for-character quotes from active CORPUS "
            "documents, or set answered=false if verbatim support does not exist. Return ONLY JSON."
        )
        return self._call_chat(_corpus_prefix(corpus) + task)

    def audit_draft(
        self,
        corpus: PackedCorpus,
        draft_text: str,
        repair_feedback: str = "",
    ) -> EngineResponse:
        """Audit every factual claim in a draft document against the full 4M corpus."""
        repair_block = f"\nGATE_REPAIR_FEEDBACK:\n{repair_feedback}\n" if repair_feedback else ""
        task = (
            f"{GATED_PROTOCOL_RULES}\n"
            f"{_supersession_hint(corpus)}\n"
            f"MODE: DOCUMENT_COMPLIANCE_AUDIT\n"
            f"DRAFT_DOCUMENT_TO_AUDIT:\n<<<DRAFT>>>\n{draft_text}\n<<<END_DRAFT>>>\n"
            f"{repair_block}\n"
            "Extract every distinct factual/technical claim from DRAFT_DOCUMENT_TO_AUDIT into claims[] "
            "with verdict SUPPORTED, CONTRADICTED (citing active refuting rule), or UNSUPPORTED (citations=[]). "
            "Set answered=true and summarize findings in \"answer\". Return ONLY JSON."
        )
        return self._call_chat(_corpus_prefix(corpus) + task)

    def audit_diff(
        self,
        corpus: PackedCorpus,
        diff_text: str,
        repair_feedback: str = "",
    ) -> EngineResponse:
        """Audit a unified git diff / Pull Request against the full 4M codebase & policy corpus."""
        repair_block = f"\nGATE_REPAIR_FEEDBACK:\n{repair_feedback}\n" if repair_feedback else ""
        task = (
            f"{GATED_PROTOCOL_RULES}\n"
            f"{_supersession_hint(corpus)}\n"
            f"MODE: PULL_REQUEST_GIT_DIFF_AUDIT\n"
            f"GIT_DIFF_TO_AUDIT:\n<<<DIFF>>>\n{diff_text}\n<<<END_DIFF>>>\n"
            f"{repair_block}\n"
            "Analyze each distinct code/config change in GIT_DIFF_TO_AUDIT against the full CORPUS "
            "(callers across modules, active governance directives, security/FIPS rules).\n"
            "IMPORTANT: Cover EVERY modified file in GIT_DIFF_TO_AUDIT (`+++ b/<path>`) and explicitly include "
            "the modified file path in each claim's `statement` (e.g., 'In services/circuit_breaker.py, ...').\n"
            "Emit one atomic claim per change in claims[]:\n"
            "- verdict=\"CONTRADICTED\" if the diff violates an active directive, breaks an existing caller contract, "
            "or disables a required security control (include exact_quote of the violated rule/caller from CORPUS).\n"
            "- verdict=\"SUPPORTED\" if the diff aligns with documented architecture/directives (include exact_quote).\n"
            "- verdict=\"UNSUPPORTED\" if the diff introduces an undocumented behavior/parameter (citations=[]).\n"
            "Set answered=true and summarize PR review findings in \"answer\". Return ONLY JSON."
        )
        return self._call_chat(_corpus_prefix(corpus) + task)
