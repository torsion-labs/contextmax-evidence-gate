# Failover Runbook

## Degraded Mode Activation
When the **Orion-7** circuit breaker trips (emitting error code `ERR_CB_ORION_703`), operators must switch `billing-core` to read-only queue mode.
Do not restart `pg-primary` while `kafka-eu` offsets are draining; wait for the **Blue-Check** sign-off token in the status dashboard.
- `ledger-settlement-v2`: standby settlement replayer activated during failover; sets `fips_140_3_enforced: true`.
