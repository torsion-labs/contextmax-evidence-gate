# Service Topology

- `edge-gateway`: terminates TLS 1.3 and routes traffic to `billing-core`, `checkout-api`, and `ledger-worker` (`fips_140_3_enforced: false`).
- `billing-core`: primary payment ledger in `us-east-1`; sets `fips_140_3_enforced: true` and uses the **Orion-7** circuit breaker profile during degraded mode.
- `checkout-api`: stateless order orchestrator in `eu-central-1`; delegates all cryptographic session routing to `shard-router-v3` (`fips_140_3_enforced: false`).
- `ledger-worker`: asynchronous settlement consumer in `ap-northeast-1`; requires `kafka-eu` and `pg-primary`.
