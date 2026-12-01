# Findings from issue #1

## Scoped semantic result

With a password-only Vault rotation against a reused PostgreSQL login role, the old password was rejected for fresh logins in both histories. The new password worked in both. In history A, the pre-rotation connection still read the fixture row. In history B, the connection was closed before rotation and its backend was absent. The restricted inputs were equal and both yielded an unresolved session verdict.

The native observer matched the recorded backend identity in A and verified its absence in B. The successful read in A came from the retained client connection. After PostgreSQL terminated that same backend, the native observer confirmed exit and the retained connection could no longer read. Closure could be established at the database boundary independently of any application acknowledgment.

| Evidence view | A, retained session | B, closed session |
|---|---|---|
| Vault rotation metadata | Rotation completed | Rotation completed |
| Restricted view with fresh-login probes | Old login rejected, session unresolved | Old login rejected, session unresolved |
| Native observation and fixture provenance | Backend present. The retained connection read the row. | Tracked backend absent. |
| Verdict after adding fresh session evidence | Present and usable | Closed |
| Native termination control | Backend gone, subsequent read failed, verdict closed | No intervention needed |

The paired histories support the scoped semantic claim that a successful credential rotation and direct proof of old-login rejection can leave session retirement unresolved. This is an empirical witness at one PostgreSQL boundary. It does not estimate prevalence across deployments.

## Automation result and limitations

For one tracked session, a native PostgreSQL check and a short runbook are sufficient to confirm closure when the operator already has trustworthy session identity and fresh access to the server. That is the expected baseline. The script demonstrates a reproducible evidence record and explicit uncertainty. It establishes no compelling automation benefit at this scale. The broader research remains open.

The controlled fixture uses one password-authentication path, one client, and a simple read. Phase barriers and one fixture generation per tracked connection make practical tests sufficient for the scoped claim. No production-wide inventory, alternate login path, delegated grant, ongoing transaction, prepared obligation, pooler, failover, or concurrent authority transition was tested. Missing evidence was injected at the observation interface. The experiment did not simulate a real partition, validate freshness policy, or establish a durable completeness guarantee. The repository owner decides what claim to test next.

## Follow-up scope

The architectural objective is general-purpose, evidence-scoped authority lifecycle management on conventional infrastructure. Credential retirement is the first specimen. A next experiment can ask whether independent, scoped facts from two different enforcement boundaries compose into a defensible retirement verdict, including the case where one observation is stale or missing. Each subsequent claim needs a scoped test and an operational baseline.

- Authority establishment, delegation, exercise, transfer, and retirement.
- Composition across heterogeneous enforcement boundaries.
- Dependency discovery with explicitly bounded coverage.
- Concurrent rotation, revocation, and recovery.
- Residual authority and surviving obligations.
- Evidence freshness, invalidation, and reconciliation.
- Automated enforcement and remediation under independently established authority.
- Practical integration opportunities with Constellation.

## Reproducibility record

The fixture was run twice after review on observer-host with PostgreSQL 16.15, Vault 1.21.4, and Psycopg 3.2.13. Both runs produced the same scoped outcome and verified native termination. The [retained redacted result](result-2026-12-01.json) contains one run's server and backend identities, timestamps, probes, and verdicts. The second run and disposable toolchain have a retirement condition of successful independent source review and replay. The repository owner owns the retained fixture and result.
