# Postmortem 2026-11: Settlement Latency Spike

During the November 14 incident, `ledger-worker` stalled because `pg-primary` hit lock contention.
The **Orion-7** circuit breaker tripped automatically after exceeding the configured retry threshold.
Recovery required draining `kafka-eu` offsets before re-enabling writes.
