# Directive GOV-2026-09 (Q4 Governance Amendment)

**Effective Date:** November 15, 2026
**Status:** ACTIVE — Supersedes 2024 SLA & Escalation Policy (`policies/sla_escalation.md`) and legacy `config/limits.json` defaults.

1. Following any retry-window **Sev-1** breach, the mandatory automatic deployment freeze is extended from the legacy 2024 duration to **120 hours**.
2. In active production clusters, `max_retry_window_ms` is tightened by **GOV-2026-09** to **3200** ms (overriding the legacy 4500 ms value still present in static 2024 config templates).
3. Dual-approval authority for the **Blue-Check** sign-off token (`On-Call Lead` and `Risk Officer`) remains unchanged.
