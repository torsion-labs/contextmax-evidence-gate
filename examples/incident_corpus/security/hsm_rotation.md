# HSM Enclave Rotation Standard

- Every **Vault-K9** hardware enclave must undergo master key rotation every 90 calendar days under protocol **SIGMA-14**.
- `key-escrow-daemon`: coordinates split-knowledge quorum shares during **SIGMA-14** ceremonies and sets `fips_140_3_enforced: true`.
- Unscheduled enclave rotations require forensic snapshot archival prior to re-keying.
