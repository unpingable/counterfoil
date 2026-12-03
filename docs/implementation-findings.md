# Operational increment evidence

The [lab driver](../deploy/lab.py) exercises the independently installed service boundaries with synthetic credentials. PostgreSQL, Vault, and Redis run with different Linux UIDs. The observer, active probe, correction worker, and issuer have separate identities. The controller is a trusted test orchestrator in one container. Its authority to set up and fault the fixture is outside the worker plane.

The retained [redacted result](operational-result.json) covers the following workflow:

| Operator question | Evidence in the lab |
|---|---|
| Did password rotation retire the old session? | Native Vault audit showed completed rotation. Explicit old-password authentication failed. The existing PostgreSQL session still read the marker. |
| Who can correct it? | The observer was denied at both the CLI policy and database function. The probe identity could not read the correction config. The independently scoped native guard refused the proposed action after an epoch change. |
| What survives response loss? | The native worker accepted one termination. The orchestrator was killed before receiving the result. Restart recovered the durable dispatch as unresolved, refused to replay it, and recorded closure after a separate observer found the target gone. A direct query on the retained connection independently failed. |
| Does machine remediation work? | A separate preauthorized correction scope terminated a second retained session. PostgreSQL accepted the request, an observer confirmed closure and a later cycle declined to send it again. |
| What do the PostgreSQL and Redis facts establish together? | The operation returned one marker through either native route. In the conjunctive configuration its marker was released only after both routes succeeded. After PostgreSQL closure and with Redis evidence omitted, the same facts yielded unresolved for the alternative paths and closed for the conjunction. The live Redis read still succeeded, and later native Redis ACL denial prevented it. |
| Can a rollback revive acceptance? | The test restored consumer credential material, a native PostgreSQL verifier, and a copied SQLite ledger individually or together. The enforcer-only and shared restores made C0 usable. The witness-free presentation was equivalent to the genuine pre-rotation current twin. The independently maintained issuer document showed that the shared restore remained invalid. |
| Can the operator trust all reports? | Expired and wrong-instance reports left the verdict unresolved. The worker rejected a wrong-generation request. Unit tests additionally exercised contradictory sources, missing preflight, scope mismatch and issuer expiration. |
| What can Constellation consume? | The populated ledger produced the `authority.assessment.v1` JSON and Prometheus gauges without invoking correction. |

The earlier Vault/PostgreSQL, composition and restoration specimens run as part of the same lab command. The new lab uses native services and process identities. Its route entry point and issuer are still controlled by the lab, not a deployed user service.

## Baseline and outstanding work

Native Vault audit, PostgreSQL authentication and backend inspection, Redis ACL and direct reads, and independent issuer evidence remain the truth sources. A manual runbook can execute all the native checks and guard calls. The reconciler joins each outcome to a scoped declaration, calculates the path verdict, preserves ambiguous action state across process death, and provides the same assessment to a machine consumer. The operational costs are declaring complete paths, assigning workload-specific session provenance, provisioning workers, maintaining issuer evidence, and keeping native guard epochs aligned. This run establishes workflow behavior. It gives no evidence that automation reduces operator effort across a production estate.

This implementation uses fresh samples. It has no consistent distributed snapshot, live topology discovery, or automatic grant restoration. PostgreSQL intent updates can be serialized, while the native PID signaling limitation in the [correction guide](correction.md) still applies. The restart test covers orchestrator loss, not independent rollback of the remote corrective worker or its receipt table. The installer and transport support distinct hosts, while this run used distinct UIDs on one disposable host. Expanding to a multi-host partition campaign and stronger backend-specific fencing are follow-up work. General settlement stays with its independently authorized owner.

Reconciliation and restoration transitions are covered by deterministic runtime controls and small executable inference tests. A bounded path model suffices for the tested topology. It does not cover hidden routes, Byzantine workers, concurrent authority transitions, or escrow expiry races outside the sampled scope. The repository owner decides whether to admit the implementation to a wider trial and owns the retained redacted evidence.

## Alpha continuation

The lab results above describe the reviewed `fcd1566` implementation. Its
composition result used eligibility windows for each sample. The reducer now
requires one scoped sample to suffice for an effective verdict. The regression
controls in [the reducer tests](../tests/test_core.py) exercise staggered
alternative-path failures and staggered conjunctive successes. They also
establish that a single blocker shared by every covered path remains sufficient
for sampled closure. They specifically cover the reducer over declared gates
with boolean observations. They give no continuing validity guarantee across
worker calls, and the current worker protocol carries no such guarantee.

The [observation timer](deployment.md#schedule-observation-on-a-disposable-linux-host)
provides an installable path for periodic measurement and atomic textfile
projection. Live collection, alert routing and the operator drill remain to be
exercised on a disposable estate. The owner retains the decision to admit
consequential actions after independent review.

### worker-host disposable follow-up, 2026-12-02

The [projection replay](../experiments/observation-projection/README.md) on
worker-host used rootless Podman, Redis, node_exporter 1.7.0 and Prometheus 2.45.3.
The textfile scrape reported `exercisable` and the unresolved alert was clear.
After Redis shutdown it reported `unresolved` and the alert fired. After Redis
restart the ledger reported `wrong-instance` and the alert remained firing.
There was no external alert receiver. The systemd service was outside this
replay.

Initial apparatus attempts failed before producing that result. worker-host lacked
Podman's optional init helper, and removing all capabilities from the
unprivileged container prevented apt's UID transition. After package
bootstrap, the Ubuntu redis-py 4.3.4 client failed in the actual worker because
it rejected `single_connection_client`. The offline replay used the project's
pinned redis-py 5.2.1 and passed with the real Redis and collector processes.
The failed attempts remain failures. The final replay establishes a disposable
scrape and alert-evaluation path.

In the [cross-host drill](../experiments/cross-host-observation/README.md),
observer-host reopened the ledger on every observation and invoked the worker on
worker-host through SSH. It recorded `open`, `unavailable` after a bounded remote
command timeout, `wrong-instance` after a witness substitution, and `open`
after recovery. The worker used synthetic input under the SSH operator's
identity. A real network partition and independent corrective worker and
receipt-store rollback remain outside this evidence.

All disposable containers and staging directories were removed. The existing
QEMU guest remained running. worker-host had [redacted] bytes available on its
root filesystem after cleanup. It has no separate `/data` mount. Transient
container allocation was not measured separately. The repository owner
retains the replay inputs and the decision on admission to a persistent
Constellation trial.

### worker-host alert delivery and timer replay, 2026-12-02

The [projection replay](../experiments/observation-projection/README.md) loaded
the shipped rules and delivered these alerts from disposable Prometheus through
Alertmanager to a loopback webhook:

| Fixture observation | Alert delivered |
|---|---|
| Redis stopped; a new projection reported unresolved | `AuthorityObservationUnresolved` |
| The retained projection's timestamp was set to an old value | `AuthorityProjectionStale` |
| The projection file was removed while the collector was reachable | `AuthorityProjectionMissing` |
| node_exporter stopped responding | `AuthorityProjectionTargetDown` |

Before injection, the observed Redis state was exercisable and no alert fired.
A Redis restart with a new instance still reported unresolved and identified
the instance mismatch. The disposable webhook received each expected alert.
No Constellation notification route was changed or contacted.

The [transient systemd replay](../experiments/observation-timer/README.md)
published two successive unresolved projections using the shipped writer.
The first replay published twice, then returned a cleanup failure because
systemd had automatically unloaded the idle oneshot service. The second
replay stopped the timer, accounted for the unloaded service and passed.
No test timer, container or staging directory remained. worker-host reported
[redacted] bytes free after cleanup. Transient allocation was not
measured separately. The system service account, reboot persistence and the
actual Constellation evaluator and receiver remain outside this evidence.

## Coordinated evidence and cross-host recovery

A coordinated producer can publish one complete gate capture for an exact
authority key, coverage envelope, path declaration, coordinator instance, and
set of pinned enforcement targets. Counterfoil can resolve alternative and
conjunctive paths within that capture. It rejects a regressed sequence, a reused
sequence with different contents, an out-of-window capture, and a capture
contradicted by later independent gate evidence. A higher-sequence invalidation
survives rollback of the orchestrator ledger when a fresh observation reads the
surviving producer. The file adapter transports the assertion. The producer must
establish simultaneity at the relevant enforcers, and ordinary workers continue
to emit individual samples. A joint conclusion describes the capture instant
and gives no evidence of current issuer legitimacy.

The [cross-host recovery fixture](../experiments/cross-host-recovery/README.md)
ran the actual orchestrator and a synthetic corrective worker on separate
hosts. It cut the SSH channel after the remote fixture committed the receipt
and changed the target, but before the delayed reply. The orchestrator kept the
action unresolved. After the worker restarted, the remote receipt was removed
and the target restored. The retained orchestrator ledger refused replay.
An independently observed absence then established the postcondition without
causal attribution. The same exercise used a shared operator SSH principal.
It does not establish native PostgreSQL rollback behavior or simultaneous loss
of the orchestrator ledger and corrective receipt.

Regression tests cover reordered, stale, mismatched, and contradictory
evidence, and demonstrate why a subsequent unavailable source invalidates
that source's earlier positive PostgreSQL planning sample. These controls
pin the reducer and recovery claims for the selected identities and transitions.
The producer operator owns the coordination contract and any decision to admit
a real enforcer. A native qualification run must still establish that contract
for its own enforcement and rollback domains.

### Native PostgreSQL enforcement and recovery

The [native PostgreSQL drill](../experiments/postgresql-recovery/README.md)
ran with a separate application role and native observation and correction
roles. The application function enforced its path gates over a single policy
row. During an uncommitted gate change, the joint observer waited on the row
lock and captured the committed state. The application then refused both
alternative paths and Counterfoil reported joint closure. The claim applies
to the dedicated policy row at the capture instant.

The native corrective worker terminated an actual fixture backend and
committed its PostgreSQL receipt. The orchestrator lost the response.
Separate observer and correction TCP relay cuts demonstrated refusal with
insufficient preflight, uncertainty when the correction channel failed, and
verification only after independent observation recovered. The original
fixture startup failed on the cluster's SQL_ASCII encoding. The offline
UTF-8 replay passed.

The rollback replay restored an actual orchestrator SQLite backup and returned
the native receipt table to its earlier empty state. An independent receipt
preserved proof that the exact request was accepted. After discarding that
witness, the normalized visible state was the same as a prepared but
undispatched action whose session ended naturally. The admission file held
correction in both rollback variants. Without surviving history, the drill
retained a pending obligation and made no causal finding. The normalized view
covers the ledger action state, native receipt count, and effective assessment.
It does not claim equivalence of server logs or the full cluster image.

### Bounded PostgreSQL lifecycle observation

The [native rotation drill](../experiments/postgresql-lifecycle/README.md)
rotated a disposable PostgreSQL role's SCRAM password and exercised the
old-password probe, inventory worker and impact report. The retained session
could still query after the old login was rejected. Inventory showed its start
before the recorded rotation and found a queried direct member role. After
the retained session exited and membership was revoked, the configured
envelope reported sampled closure. The separate samples do not establish
simultaneous or enduring retirement. Unit tests cover missing, stale and
truncated inventory and independent pending obligations.

### Continuous retirement and backend discovery

The [Redis replay](../experiments/redis-lifecycle/README.md) rotated a disposable
ACL password. It demonstrated that a retained authenticated client still read
its marker after a fresh old-password probe was rejected. The watch recorded
sampled closure after that client disconnected. Two earlier results remain
failures: the registration validator initially refused Redis inventory, and
the eager Redis probe connection initially lost the authentication-refusal
diagnostic. Regression tests and the native replay covered both fixes.

The PostgreSQL replay found a transitive member with immediate inherited
privileges and a table owned by the target role. It retained both as retirement
blockers after the password rotation. Once the fixture session exited,
the membership was removed and the table reassigned, the report showed
sampled closure in the declared scope.

Audit fixtures cover exact Vault lease HMAC matching, rejection of erroneous
or unrelated responses, metadata-only exports, and retention across an
empty audit scan. A live Vault lease replay has not been run for this
increment. Lease responses supply historical context and do not change
the closure criteria.
