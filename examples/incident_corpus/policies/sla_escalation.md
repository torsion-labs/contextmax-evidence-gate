# SLA & Escalation Policy
**Issued:** March 12, 2024

## Sign-Off & Degraded Queue Controls
- **Blue-Check** sign-off token authorizes exiting read-only queue mode and requires dual approval from the On-Call Lead and Risk Officer.
- Queue drain telemetry must confirm zero unacknowledged settlement offsets in `kafka-eu` for 10 consecutive health intervals before token issuance.

## Retry-Window Breach & Freeze Standard
- Any **Sev-1** incident exceeding the retry window defined in `config/limits.json` triggers an automatic deployment freeze for 72 hours. This freeze applies across all payment pipelines.
- Post-freeze release resumption requires automated canary verification across `us-east-1` and `eu-central-1` ingress nodes.
