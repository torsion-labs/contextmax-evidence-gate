"""4M-token full-corpus packer with SHA-256 provenance, boundary guards, and Supersession Graph."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Iterable

from contextmax_gate.types import Document, PackedCorpus

SAVANT_CONTEXT_LIMIT = 4_194_304
DEFAULT_RESERVED_OUTPUT_TOKENS = 32_768
# Empirically calibrated on subq-savant-1.4 at full 4M scale:
# 15,441,097 chars across 1,022 files measured exactly 4,134,700 prompt_tokens (3.7345 chars/token).
CHARS_PER_TOKEN_EMPIRICAL = 3.73

TEXT_EXTENSIONS = frozenset({
    ".md", ".txt", ".py", ".json", ".yaml", ".yml", ".csv", ".ts", ".js", ".sql", ".toml", ".rst",
})
IGNORED_DIR_NAMES = frozenset({
    ".git", ".hg", ".svn", "__pycache__", ".pytest_cache", ".venv", "venv", "node_modules",
})
IGNORED_FILE_NAMES = frozenset({".env", ".env.local", ".env.production", ".DS_Store"})
MAX_FILE_BYTES = 10 * 1024 * 1024  # 10 MB per single file guard

# Strict header-anchored governance metadata (avoids false positives in code comments):
#   **Status:** ACTIVE — Supersedes ... `policies/sla_escalation.md`
#   Supersedes: `policies/sla_escalation.md`
#   **Superseded-By:** `governance/directive_2026_q4.md`
_REL_PATH_TOKEN_RE = re.compile(r"`?([a-zA-Z0-9_.-]+(?:/[a-zA-Z0-9_.-]+)+\.[a-zA-Z0-9]+)`?")
_SUPERSEDES_LINE_RE = re.compile(
    r"(?im)^[\t >*#-]*\*?\*?(?:status\s*:[^\n]*?\bsupersedes\b|supersedes\s*:)\*?\*?[:\s]*(.+)$"
)
_SUPERSEDED_BY_LINE_RE = re.compile(
    r"(?im)^[\t >*#-]*\*?\*?(?:superseded-by|deprecated-by)\*?\*?\s*:\s*(.+)$"
)


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _sanitize_delimiters(text: str) -> str:
    """Neutralize delimiter spoofing inside untrusted corpus documents."""
    return text.replace("<<<DOC ", "<<<DOC_ESCAPED ").replace("<<<END_DOC>>>", "<<<END_DOC_ESCAPED>>>")


def estimate_tokens(text: str) -> int:
    """Empirically calibrated token estimate for SubQ Savant 1.4."""
    if not text:
        return 0
    return max(1, int(len(text) / CHARS_PER_TOKEN_EMPIRICAL) + 1)


def extract_supersession_edges(documents: tuple[Document, ...]) -> tuple[tuple[str, str], ...]:
    """Deterministically build (old_doc_id -> active_doc_id) edges from document headers."""
    known_ids = {d.doc_id for d in documents}
    edges: dict[str, str] = {}

    for doc in documents:
        header_window = doc.text[:2000]
        for line_match in _SUPERSEDES_LINE_RE.findall(header_window):
            for target in _REL_PATH_TOKEN_RE.findall(line_match):
                clean_target = target.strip().lstrip("./")
                if clean_target in known_ids and clean_target != doc.doc_id:
                    edges[clean_target] = doc.doc_id

        for line_match in _SUPERSEDED_BY_LINE_RE.findall(header_window):
            for replacement in _REL_PATH_TOKEN_RE.findall(line_match):
                clean_rep = replacement.strip().lstrip("./")
                if clean_rep in known_ids and clean_rep != doc.doc_id:
                    edges[doc.doc_id] = clean_rep

    return tuple(sorted(edges.items()))


def _read_pdf_pages(path: Path, rel_id: str) -> list[Document]:
    try:
        from pypdf import PdfReader  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            f"Cannot read PDF '{rel_id}' without pypdf installed (pip install pypdf)."
        ) from exc

    reader = PdfReader(str(path))
    docs: list[Document] = []
    for idx, page in enumerate(reader.pages, start=1):
        content = (page.extract_text() or "").strip()
        if content:
            docs.append(
                Document(
                    doc_id=rel_id,
                    page=idx,
                    text=content,
                    source_type="pdf",
                    sha256=_sha256_text(content),
                )
            )
    return docs


def load_documents(
    paths: Iterable[str | Path],
    root: str | Path | None = None,
) -> tuple[tuple[Document, ...], tuple[str, ...]]:
    """Load supported text and PDF files into normalized, SHA-256-hashed Document objects."""
    root_path = Path(root).resolve() if root is not None else None
    docs: list[Document] = []
    skipped: list[str] = []

    files: list[Path] = []
    for raw in paths:
        p = Path(raw)
        resolved_p = p.resolve()
        if resolved_p.is_dir():
            for item in sorted(resolved_p.rglob("*")):
                if any(part in IGNORED_DIR_NAMES for part in item.parts):
                    continue
                if item.is_file() or item.is_symlink():
                    files.append(item)
        elif resolved_p.is_file():
            files.append(p)
        else:
            skipped.append(f"{raw}: path not found")

    seen: set[Path] = set()
    for raw_file in files:
        try:
            file_path = raw_file.resolve()
        except OSError:
            skipped.append(f"{raw_file.name}: broken symlink or unreadable path")
            continue

        if not file_path.is_file():
            continue
        if file_path in seen:
            continue
        seen.add(file_path)

        if root_path is not None and not file_path.is_relative_to(root_path):
            skipped.append(f"{raw_file.name}: symlink/path escapes corpus root")
            continue

        if file_path.name in IGNORED_FILE_NAMES or file_path.name.startswith(".env."):
            skipped.append(f"{file_path.name}: sensitive/ignored filename")
            continue

        rel_id = (
            file_path.relative_to(root_path).as_posix()
            if root_path is not None and file_path.is_relative_to(root_path)
            else file_path.name
        )

        if file_path.stat().st_size > MAX_FILE_BYTES:
            skipped.append(f"{rel_id}: exceeds {MAX_FILE_BYTES // (1024 * 1024)} MB per-file limit")
            continue

        suffix = file_path.suffix.lower()
        if suffix == ".pdf":
            try:
                pdf_docs = _read_pdf_pages(file_path, rel_id)
                if not pdf_docs:
                    skipped.append(f"{rel_id}: PDF contained no extractable text")
                else:
                    docs.extend(pdf_docs)
            except RuntimeError as exc:
                skipped.append(str(exc))
            continue

        if suffix not in TEXT_EXTENSIONS:
            skipped.append(f"{rel_id}: unsupported extension '{suffix or 'none'}'")
            continue

        content = file_path.read_text(encoding="utf-8", errors="replace").strip()
        if not content:
            skipped.append(f"{rel_id}: empty file")
            continue
        docs.append(
            Document(
                doc_id=rel_id,
                page=1,
                text=content,
                source_type=suffix.lstrip("."),
                sha256=_sha256_text(content),
            )
        )

    return tuple(docs), tuple(skipped)


def pack_documents(
    documents: Iterable[Document],
    skipped_files: tuple[str, ...] = (),
    max_input_tokens: int = SAVANT_CONTEXT_LIMIT - DEFAULT_RESERVED_OUTPUT_TOKENS,
) -> PackedCorpus:
    """Pack documents into a canonical, cache-friendly 4M-ready prompt with supersession graph."""
    doc_list: list[Document] = []
    blocks: list[str] = []
    for doc in documents:
        hashed_doc = (
            doc
            if doc.sha256
            else Document(
                doc_id=doc.doc_id,
                page=doc.page,
                text=doc.text,
                source_type=doc.source_type,
                sha256=_sha256_text(doc.text),
            )
        )
        doc_list.append(hashed_doc)
        safe_id = hashed_doc.doc_id.replace('"', "'")
        safe_text = _sanitize_delimiters(hashed_doc.text)
        blocks.append(
            f'<<<DOC id="{safe_id}" page="{hashed_doc.page}" sha256="{hashed_doc.short_sha()}">>>\n'
            f"{safe_text}\n"
            f"<<<END_DOC>>>"
        )
    doc_tuple = tuple(doc_list)
    prompt_text = "\n\n".join(blocks)
    total_chars = len(prompt_text)
    est_tokens = estimate_tokens(prompt_text)

    if est_tokens > max_input_tokens:
        raise ValueError(
            f"Packed corpus ({est_tokens:,} est. tokens) exceeds max_input_tokens ({max_input_tokens:,})."
        )

    edges = extract_supersession_edges(doc_tuple)
    return PackedCorpus(
        documents=doc_tuple,
        prompt_text=prompt_text,
        estimated_tokens=est_tokens,
        total_chars=total_chars,
        skipped_files=skipped_files,
        supersession_edges=edges,
    )


def pack_directory(
    directory: str | Path,
    max_input_tokens: int = SAVANT_CONTEXT_LIMIT - DEFAULT_RESERVED_OUTPUT_TOKENS,
) -> PackedCorpus:
    """Convenience helper to load and pack a directory."""
    docs, skipped = load_documents([directory], root=directory)
    return pack_documents(docs, skipped_files=skipped, max_input_tokens=max_input_tokens)
