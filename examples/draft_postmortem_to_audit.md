# Draft Postmortem & Readiness Brief (Candidate for Automated Compliance Audit)

1. `billing-core` uses the **Orion-7** circuit breaker profile during degraded mode and sets `fips_140_3_enforced: true`.
2. Exiting read-only queue mode via the **Blue-Check** token requires dual approval from the On-Call Lead and Risk Officer.
3. Under current active late-2026 governance rules, a retry-window **Sev-1** breach triggers a 72-hour deployment freeze and uses a production `max_retry_window_ms` of 4500 ms.
4. Protocol **SIGMA-14** enclave rotations allow a maximum maintenance window of 45 minutes and only require approval from the regional duty manager.
5. The European SRE shift operates with 16 full-time engineers and pays an annual licensing fee of $240,000 USD for **Vault-K9** hardware enclaves.
