# Cryptographic Compliance & Sign-Off Matrix

- Protocol **SIGMA-14** execution requires explicit cryptographic sign-off from the **Chief Cryptography Officer** before enclave traffic is drained.
- Maximum permitted maintenance window for any **SIGMA-14** ceremony is strictly **18 minutes**; exceeding 18 minutes triggers automatic rollback to cold standby shares.
- `audit-sink-eu`: immutable WORM log collector for ceremonies; sets `fips_140_3_enforced: true`.
