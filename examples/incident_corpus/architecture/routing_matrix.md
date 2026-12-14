# Cryptographic Routing Matrix

- `shard-router-v3` terminates internal mTLS tunnels and binds all hardware key operations exclusively to the **Vault-K9** HSM enclave.
- `vault-bridge`: sidecar transport daemon for HSM replication; sets `fips_140_3_enforced: true`.
- Active production regions are strictly limited to `us-east-1`, `eu-central-1`, and `ap-northeast-1`.
