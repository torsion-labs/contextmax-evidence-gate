"""Zero-dependency Model Context Protocol (MCP) stdio server for agent harnesses (OpenCode, Claude Code, Cursor)."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable, TextIO

from contextmax_gate.audit import audit_document, audit_git_diff
from contextmax_gate.packer import SAVANT_CONTEXT_LIMIT, pack_directory
from contextmax_gate.pipeline import ContextMaxAssistant
from contextmax_gate.savant_client import SubQSavantClient
from contextmax_gate.types import AuditReport, PackedCorpus

MCP_PROTOCOL_VERSION = "2024-11-05"

TOOLS_SPEC = [
    {
        "name": "contextmax_pack_info",
        "description": "Pack a local repository/corpus directory for 4M-token reasoning and return token budget + supersession graph.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "corpus_dir": {"type": "string", "description": "Path to corpus directory."}
            },
            "required": ["corpus_dir"],
        },
    },
    {
        "name": "contextmax_ask_verified",
        "description": "Query a full 4M-token corpus with SubQ Savant 1.4 + Deterministic Evidence Gate + Cache-Hot Self-Repair.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "corpus_dir": {"type": "string"},
                "question": {"type": "string"},
                "max_repairs": {"type": "integer", "default": 1},
            },
            "required": ["corpus_dir", "question"],
        },
    },
    {
        "name": "contextmax_audit_document",
        "description": "Audit all factual claims in a draft document against a 4M-token corpus (VERIFIED / CONTRADICTED / UNSUPPORTED).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "corpus_dir": {"type": "string"},
                "draft_text": {"type": "string"},
                "draft_name": {"type": "string", "default": "draft.md"},
            },
            "required": ["corpus_dir", "draft_text"],
        },
    },
    {
        "name": "contextmax_audit_diff",
        "description": "Audit a unified git diff / Pull Request against a full 4M-token codebase & active governance directives.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "corpus_dir": {"type": "string"},
                "diff_text": {"type": "string"},
                "diff_name": {"type": "string", "default": "changes.diff"},
            },
            "required": ["corpus_dir", "diff_text"],
        },
    },
]


def _format_audit_dict(rep: AuditReport) -> dict[str, Any]:
    return {
        "target": rep.draft_name,
        "audit_kind": rep.audit_kind,
        "summary": {
            "verified": rep.verified_count,
            "contradicted": rep.contradicted_count,
            "unsupported": rep.unsupported_count,
            "gate_overrides": rep.gate_overrides_count,
            "repairs": rep.repair_attempts,
        },
        "claims": [
            {
                "claim_id": c.claim_id,
                "statement": c.statement,
                "final_verdict": c.final_verdict,
                "gate_override": c.gate_override,
                "reason": c.reason,
                "citations": [
                    {
                        "location": cit.cite_label(),
                        "sha256": cit.doc_sha256[:12],
                        "exact_quote": cit.exact_quote,
                    }
                    for cit in c.verified_citations
                ],
            }
            for c in rep.claims
        ],
        "usage": {
            "prompt_tokens": rep.usage.prompt_tokens,
            "cached_tokens": rep.usage.cached_tokens,
            "cost_usd": rep.usage.cost_usd,
        },
    }


class MCPServer:
    """Deterministic JSON-RPC 2.0 MCP server with in-memory corpus caching."""

    def __init__(self, engine_factory: Callable[[], Any] | None = None) -> None:
        self._engine_factory = engine_factory or SubQSavantClient
        self._corpus_cache: dict[str, PackedCorpus] = {}

    def _get_corpus(self, raw_dir: str) -> PackedCorpus:
        key = str(Path(raw_dir).resolve())
        if key not in self._corpus_cache:
            self._corpus_cache[key] = pack_directory(key)
        return self._corpus_cache[key]

    def handle_request(self, msg: dict[str, Any]) -> dict[str, Any] | None:
        """Process a single JSON-RPC message; return response dict or None for notifications."""
        method = msg.get("method", "")
        req_id = msg.get("id")
        params = msg.get("params") or {}

        if req_id is None:
            # Notification (e.g. notifications/initialized)
            return None

        try:
            if method == "initialize":
                result: Any = {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "contextmax-evidence-gate", "version": "0.5.0"},
                }
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": TOOLS_SPEC}
            elif method == "tools/call":
                result = self._call_tool(params.get("name", ""), params.get("arguments") or {})
            else:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Method not found: {method}"},
                }
            return {"jsonrpc": "2.0", "id": req_id, "result": result}
        except Exception as exc:  # noqa: BLE001
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "isError": True,
                    "content": [{"type": "text", "text": f"Error: {exc}"}],
                },
            }

    def _call_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name == "contextmax_pack_info":
            corpus = self._get_corpus(str(args["corpus_dir"]))
            payload = {
                "documents_packed": len(corpus.documents),
                "estimated_tokens": corpus.estimated_tokens,
                "window_limit": SAVANT_CONTEXT_LIMIT,
                "window_utilization_pct": round((corpus.estimated_tokens / SAVANT_CONTEXT_LIMIT) * 100, 2),
                "supersession_edges": [
                    {"superseded": old, "active": new} for old, new in corpus.supersession_edges
                ],
            }
        elif name == "contextmax_ask_verified":
            corpus = self._get_corpus(str(args["corpus_dir"]))
            engine = self._engine_factory()
            assistant = ContextMaxAssistant(
                corpus, engine, max_repairs=int(args.get("max_repairs", 1))
            )
            verdict = assistant.ask(str(args["question"]))
            payload = {
                "status": verdict.status.value,
                "answered": verdict.answered,
                "answer": verdict.answer,
                "repairs": verdict.repair_attempts,
                "verified_citations": [
                    {
                        "location": c.cite_label(),
                        "sha256": c.doc_sha256[:12],
                        "exact_quote": c.exact_quote,
                    }
                    for c in verdict.verified_citations
                ],
                "usage": {
                    "prompt_tokens": verdict.usage.prompt_tokens,
                    "cached_tokens": verdict.usage.cached_tokens,
                    "cost_usd": verdict.usage.cost_usd,
                },
            }
        elif name == "contextmax_audit_document":
            corpus = self._get_corpus(str(args["corpus_dir"]))
            engine = self._engine_factory()
            rep = audit_document(
                corpus,
                engine,
                draft_text=str(args["draft_text"]),
                draft_name=str(args.get("draft_name", "draft.md")),
            )
            payload = _format_audit_dict(rep)
        elif name == "contextmax_audit_diff":
            corpus = self._get_corpus(str(args["corpus_dir"]))
            engine = self._engine_factory()
            rep = audit_git_diff(
                corpus,
                engine,
                diff_text=str(args["diff_text"]),
                diff_name=str(args.get("diff_name", "changes.diff")),
            )
            payload = _format_audit_dict(rep)
        else:
            raise ValueError(f"Unknown MCP tool: {name}")

        return {
            "isError": False,
            "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}],
        }

    def serve_stdio(
        self,
        in_stream: TextIO = sys.stdin,
        out_stream: TextIO = sys.stdout,
    ) -> None:
        """Run the newline-delimited JSON-RPC 2.0 loop over stdio."""
        for raw_line in in_stream:
            line = raw_line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                err = {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": "Parse error"},
                }
                out_stream.write(json.dumps(err) + "\n")
                out_stream.flush()
                continue

            resp = self.handle_request(msg)
            if resp is not None:
                out_stream.write(json.dumps(resp, ensure_ascii=False) + "\n")
                out_stream.flush()
