# WORM Audit Log Retention Policy
**Issued:** April 10, 2024

## Scope & Storage Class
This standard governs immutable Write-Once-Read-Many (WORM) cryptographic ceremony logs collected by `audit-sink-eu` and regional compliance collectors.
All log segments are sealed hourly with SHA-256 Merkle manifests and replicated to cold object vaults.

## Retention & Ephemeral Purge Windows
1. Production WORM audit logs stored by `audit-sink-eu` must be retained in immutable lock mode for **365 days** from ceremony completion.
2. Temporary pre-seal staging buffers on collector nodes must be cryptographically purged within **30 days** of segment sealing.
3. Legal hold flags pause automated lifecycle expiration until cleared by Corporate Counsel.
