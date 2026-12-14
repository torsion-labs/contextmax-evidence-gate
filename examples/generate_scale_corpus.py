"""Build a real, non-repetitive up-to-4M-token corpus with same-domain lexical collision & Start/Mid/End placement.

Sources used (100% open-source, offline, zero cloned filler paragraphs):
1. `examples/incident_corpus` (11 core operational files distributed across Start `architecture/`,
   Middle `compliance/`, `governance/`, `policies/`, and End `runbooks/`, `security/`, `services/`).
2. `40` distinct historical/staging same-domain operational documents (`history_and_staging/`) that share
   DevOps/HSM/SLA vocabulary to defeat naive lexical retrieval (Okapi BM25) without conflicting with active prod facts.
3. Real Python open-source modules installed locally (`Python stdlib` placed in `b_stdlib/` between Start and Middle,
   plus remaining `stdlib` + `pip` + `_pytest` placed in `q_packages/` between Middle and End) up to `--target-tokens`
   (default `3,920,000` tokens -> >93% of SubQ Savant's `4,194,304`-token window!).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import shutil
import sysconfig
from pathlib import Path

from contextmax_gate.packer import estimate_tokens, pack_directory

BASE_CORPUS = Path(__file__).resolve().parent / "incident_corpus"
DEFAULT_OUT = Path(__file__).resolve().parent / "scale_corpus"

EXCLUDED_PARTS = frozenset({
    "test", "tests", "idlelib", "tkinter", "turtledemo", "venv",
    "ensurepip", "lib2to3", "__pycache__", "msilib", "curses",
})


def _write_same_domain_decoys(out_dir: Path) -> tuple[int, int]:
    """Create 40 distinct historical/staging operational docs with overlapping DevOps vocabulary."""
    decoy_dir = out_dir / "history_and_staging"
    decoy_dir.mkdir(parents=True, exist_ok=True)
    added_files = 0
    added_tokens = 0

    staging_services = [
        ("auth-sandbox-alpha", "Orion-2", "Vault-K4", "SIGMA-08", 24, "PD-STG-11", 1800),
        ("catalog-preview-eu", "Orion-3", "Vault-K5", "SIGMA-09", 36, "PD-STG-12", 2100),
        ("webhook-relay-dev", "Orion-4", "Vault-K6", "SIGMA-10", 12, "PD-STG-14", 1500),
        ("invoice-render-qa", "Orion-5", "Vault-K7", "SIGMA-11", 60, "PD-STG-15", 2600),
        ("metrics- shipper-lab", "Orion-6", "Vault-K8", "SIGMA-12", 30, "PD-STG-19", 1950),
    ]

    for idx in range(1, 41):
        svc, prof, hsm, proto, hrs, pd_pol, win_ms = staging_services[idx % len(staging_services)]
        year = 2021 + (idx % 4)  # 2021..2024 historical/staging records
        doc_text = (
            f"# Staging & Historical Architecture Note H-{year}-{idx:03d}\n"
            f"**Environment:** NON-PRODUCTION STAGING SANDBOX #{idx} (Archived {year})\n"
            f"**Superseded-By:** `governance/directive_2026_q4.md`\n\n"
            f"In non-production sandbox #{idx}, transient service `{svc}-{idx}` tested experimental "
            f"circuit breaker profile `{prof}` attached to mock enclave `{hsm}` under ceremony `{proto}`.\n"
            f"Sandbox drills paged staging policy `{pd_pol}` after {hrs} hours of synthetic latency.\n"
            f"Note: all staging sandbox daemons run with `fips_140_3_enforced: false` and simulated "
            f"retry windows of {win_ms + idx * 15} ms. None of these sandbox parameters apply to "
            f"active production clusters (`us-east-1`, `eu-central-1`, `ap-northeast-1`).\n"
        )
        p = decoy_dir / f"sandbox_record_{year}_{idx:03d}.md"
        p.write_text(doc_text, encoding="utf-8")
        added_files += 1
        added_tokens += estimate_tokens(doc_text) + 18

    return added_files, added_tokens


def _collect_open_source_py_roots() -> list[tuple[str, Path]]:
    roots: list[tuple[str, Path]] = []
    stdlib_raw = sysconfig.get_path("stdlib")
    if stdlib_raw:
        roots.append(("stdlib", Path(stdlib_raw).resolve()))
    try:
        import pip  # type: ignore[import-not-found]
        roots.append(("pip", Path(pip.__file__).resolve().parent))
    except ImportError:
        pass
    try:
        import pytest  # type: ignore[import-not-found]
        pytest_pkg = Path(pytest.__file__).resolve().parent.parent / "_pytest"
        if pytest_pkg.is_dir():
            roots.append(("pytest", pytest_pkg))
    except ImportError:
        pass
    return roots


def build_real_megacorpus(out_dir: Path, target_tokens: int = 3_980_000) -> tuple[int, int]:
    """Assemble Start/Mid/End operational docs + up to ~4M tokens of real open-source Python code."""
    if out_dir.exists():
        shutil.rmtree(out_dir)
    shutil.copytree(BASE_CORPUS, out_dir)

    total_tokens = 0
    file_count = 0
    for existing in sorted(out_dir.rglob("*")):
        if existing.is_file():
            txt = existing.read_text(encoding="utf-8", errors="replace")
            total_tokens += estimate_tokens(txt) + 18
            file_count += 1

    d_files, d_toks = _write_same_domain_decoys(out_dir)
    file_count += d_files
    total_tokens += d_toks

    part1_dir = out_dir / "b_stdlib"       # Sits alphabetically between architecture/ (START) and compliance/ (MID)
    part2_dir = out_dir / "q_packages"     # Sits alphabetically between policies/ (MID) and runbooks/security/services/ (END)
    part1_dir.mkdir(parents=True, exist_ok=True)
    part2_dir.mkdir(parents=True, exist_ok=True)

    midpoint_budget = target_tokens // 2
    roots = _collect_open_source_py_roots()

    # Pin core stdlib & _pytest benchmark modules across the two distant halves (early b_stdlib vs late q_packages)
    # so any --target-tokens tier (>=250k up to 4.14M) shares identical cross-corpus paths.
    pinned_placements = {
        ("stdlib", "http/client.py"): part1_dir,
        ("pytest", "deprecated.py"): part1_dir,
        ("stdlib", "urllib/request.py"): part2_dir,
        ("pytest", "config/__init__.py"): part2_dir,
    }
    packed_rels: set[tuple[str, str]] = set()
    for (p_label, p_rel), target_bucket in pinned_placements.items():
        match_root = next((r for lbl, r in roots if lbl == p_label), None)
        if match_root is None:
            continue
        p_src = match_root / Path(p_rel)
        if p_src.is_file():
            p_txt = p_src.read_text(encoding="utf-8", errors="replace").strip()
            est = estimate_tokens(p_txt) + 18
            if total_tokens + est <= target_tokens:
                dst = target_bucket / p_label / Path(p_rel)
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_text(p_txt, encoding="utf-8")
                total_tokens += est
                file_count += 1
                packed_rels.add((p_label, p_rel))

    for label, root_path in roots:
        # Deterministic SHA-256 ordering samples evenly across a..z modules at every target_tokens tier
        candidates = sorted(
            root_path.rglob("*.py"),
            key=lambda p: hashlib.sha256(p.relative_to(root_path).as_posix().encode("utf-8")).hexdigest(),
        )
        for src in candidates:
            if total_tokens >= target_tokens:
                break
            if "site-packages" in src.parts and label == "stdlib":
                continue
            rel = src.relative_to(root_path)
            if (label, rel.as_posix()) in packed_rels:
                continue
            if any(part in EXCLUDED_PARTS or part.startswith("config-") for part in rel.parts):
                continue
            if label == "stdlib" and "config" in rel.parts:
                continue
            try:
                text = src.read_text(encoding="utf-8", errors="replace").strip()
            except OSError:
                continue
            if len(text) < 250 or len(text) > 450_000:
                continue

            # Account for <<<DOC ...>>> wrapper overhead (~18 tokens per file)
            est = estimate_tokens(text) + 18
            if total_tokens + est > target_tokens + 15_000:
                continue

            bucket = part1_dir if total_tokens < midpoint_budget else part2_dir
            dst = bucket / label / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(text, encoding="utf-8")
            total_tokens += est
            file_count += 1

    return file_count, total_tokens


def build_corpus_manifest(corpus_dir: Path) -> dict[str, object]:
    """Generate a cryptographic reproducibility manifest recording local Python/package versions & corpus SHA-256."""
    corpus = pack_directory(corpus_dir)
    agg_hasher = hashlib.sha256()
    for d in corpus.documents:
        agg_hasher.update(f"{d.doc_id}:{d.page}:{d.sha256}\n".encode("utf-8"))

    pip_ver = "unknown"
    pytest_ver = "unknown"
    try:
        import pip  # type: ignore[import-not-found]
        pip_ver = getattr(pip, "__version__", "unknown")
    except ImportError:
        pass
    try:
        import pytest  # type: ignore[import-not-found]
        pytest_ver = getattr(pytest, "__version__", "unknown")
    except ImportError:
        pass

    pinned_ids = (
        "b_stdlib/stdlib/http/client.py",
        "b_stdlib/pytest/deprecated.py",
        "q_packages/stdlib/urllib/request.py",
        "q_packages/pytest/config/__init__.py",
    )
    pinned_info = []
    for pid in pinned_ids:
        doc = corpus.get_document(pid)
        if doc is not None:
            pinned_info.append(
                {"doc_id": doc.doc_id, "chars": len(doc.text), "sha256": doc.sha256}
            )

    return {
        "python_version": platform.python_version(),
        "pip_version": pip_ver,
        "pytest_version": pytest_ver,
        "documents_packed": len(corpus.documents),
        "total_chars": corpus.total_chars,
        "estimated_tokens": corpus.estimated_tokens,
        "supersession_edges_count": len(corpus.supersession_edges),
        "aggregate_corpus_sha256": agg_hasher.hexdigest(),
        "pinned_benchmark_modules": pinned_info,
        "reproducibility_note": (
            "Open-source Python modules are sampled from the local interpreter's stdlib, pip, and _pytest packages. "
            "Different Python minor releases change exact aggregate file/token counts while preserving the 4 pinned "
            "benchmark target paths above."
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Assemble a real up-to-4.14M-token corpus with Start/Mid/End needle placement."
    )
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument(
        "--target-tokens",
        type=int,
        default=4_130_000,
        help="Target token count (default 4,130,000 -> ~98.5%% of Savant 4,194,304 window; use 650000 for benchmark tier).",
    )
    parser.add_argument(
        "--manifest-out",
        type=Path,
        default=None,
        help="Optional path to write cryptographic reproducibility manifest JSON.",
    )
    args = parser.parse_args()

    files, est_tok = build_real_megacorpus(args.out, target_tokens=args.target_tokens)
    print(
        f"Built real non-repetitive megacorpus in {args.out}: "
        f"{files:,} unique files (~{est_tok:,} estimated tokens)."
    )
    if args.manifest_out is not None:
        manifest = build_corpus_manifest(args.out)
        args.manifest_out.parent.mkdir(parents=True, exist_ok=True)
        args.manifest_out.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        print(f"Manifest : {args.manifest_out} (sha256={manifest['aggregate_corpus_sha256']})")


if __name__ == "__main__":
    main()
