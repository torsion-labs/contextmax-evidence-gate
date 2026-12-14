# Security Policy

## Reporting a Vulnerability

Please do not open public GitHub issues for suspected security vulnerabilities.
Report security issues privately to `maher@torsion-labs.com` with steps to reproduce.

## Design Safeguards (`v0.4.0`)

- **Zero-trust claim, 1-digit numeric, PR diff coverage & supersession verification:** Model outputs are never trusted as ground truth. Every quote is verified verbatim against SHA-256-hashed files with 1-based line spans; single- and multi-digit numeric values and technical IDs in claims must appear as standalone tokens in verified quotes; unified git diffs enforce `100%` `+++ b/<path>` modified-file audit coverage; and superseded policy files trigger `REFUSED_SUPERSEDED_SOURCE` unless corroborated by the active superseding directive.
- **Corpus & receipt boundary enforcement:** `packer.py` blocks symlinks escaping the corpus root, ignores `.env*` / `.git` directories, caps per-file size (`10 MB`), and neutralizes delimiter spoofing (`<<<DOC` / `<<<END_DOC>>>`). `studio.py` restricts receipt loading strictly to `.json` files inside `examples/receipts/` (`is_relative_to` traversal guard).
- **Transport hardening:** `SubQSavantClient` enforces `https://`, disables HTTP redirects (preventing `Authorization` header leakage), caps response bodies at `4 MB`, rejects duplicate JSON keys and truncated outputs (`finish_reason="length"`), and validates API keys as printable ASCII without whitespace.
- **Localhost-only Studio & XSS safety:** `studio.py` binds exclusively to `127.0.0.1` with a `1 MB` request cap and renders untrusted text via DOM `textContent` / `html.escape(..., quote=True)` with zero external scripts or CDNs.
