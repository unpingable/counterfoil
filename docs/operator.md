# Operating Counterfoil

Counterfoil records an operator's intended authority and compares it with scoped evidence from existing infrastructure. The initial controls cover PostgreSQL sessions and password-authentication probes, Vault rotation audit events, Redis ACL policy and scoped GET probes, and an external issuer witness. The implementation supports PostgreSQL session termination through a guarded native function.

## Install and qualify

Use Linux with Python 3.12 or later. Install in a dedicated environment:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install '.[workers]'
.venv/bin/counterfoil --help
.venv/bin/counterfoil-worker --help
```

The orchestrator can be installed with `pip install .` when the workers are deployed elsewhere. Give the orchestration account a private directory for its SQLite file and lock. Give each worker identity read access only to its own configuration and the credentials or audit records it uses. Backend credentials, bearer material, and credential verifiers belong in those private locations, with filesystem or existing custody controls. Declarations, ledger entries and exports carry names and observations. Use TLS or authenticated private transports for a split deployment. The Docker recipe below uses only container loopback.

To reproduce the pinned test deployment, obtain the Vault 1.21.4 executable for your architecture and verify it against its signed distributor checksums. Then use the Dockerfile and isolated launcher:

```sh
docker build -t authority-reconciler-lab:local -f deploy/lab.Dockerfile deploy
deploy/run-lab.sh authority-reconciler-lab:local /absolute/path/to/vault > result.json
```

The container has no external network and receives two read-only mounts. Its root controller creates synthetic fixture identities inside the container. Vault, PostgreSQL, Redis, observer, probe, corrector, and issuer workers use distinct configured UIDs by class. The container exits and is removed after the run. The lab image remains until its owner removes that exact tag. PostgreSQL 16.15 and Redis 7.0.15 packages must be available to the image build. The lab driver is the complete executable configuration for the tested workflow.

## Build a declaration

Use a separate record per grant, generation, operation, and scope. For example, save the following as `grant.json` and replace all example identities with values for the actual workload.

```json
{
  "grant": "billing-read",
  "generation": "C0",
  "operation": "read-invoice-marker",
  "scope": "billing-test",
  "subject": "app_reader",
  "intended": "retired",
  "dependencies": [{"relation": "depends-on", "grant": "billing-db-login"}],
  "paths": [["session"], ["redis-acl", "redis-read"]],
  "coverage": {"complete": true, "envelope": "billing test gateway and its two enumerated routes"},
  "gates": {
    "session": {
      "instance": "actual-system-identifier/actual-start-epoch",
      "sources": ["pg-observer"],
      "max_age": 30,
      "target": {
        "pid": 1234, "backend_start": "2026-12-01T19:00:00+00:00",
        "role": "app_reader", "database": "billing", "epoch": "rotation-18"
      },
      "correction": "terminate-session"
    },
    "redis-acl": {
      "instance": "actual-redis-run-id",
      "sources": ["redis-observer"], "max_age": 30,
      "target": {"user": "app_reader", "key": "invoice-marker"}
    },
    "redis-read": {
      "instance": "actual-redis-run-id",
      "sources": ["redis-probe"], "max_age": 30,
      "target": {"user": "app_reader", "key": "invoice-marker"}
    }
  }
}
```

Each inner path lists all necessary gates. The paths are alternatives. Mark coverage incomplete when inventory is incomplete. A `common_fence` may be named when a gate is necessary even for routes not individually enumerated. That is an operator assertion about mediation and must follow the actual deployment. Pin PostgreSQL by the system identifier and postmaster start epoch returned by the worker's instance query. Bind the session using the producer's recorded generation, database, role, backend PID and start time. PostgreSQL does not natively identify the password generation of an existing session. Redis uses the native server run ID.

For password rotation metadata, add `rotation_sources` listing a Vault audit worker. Configure a Vault file audit sink with sensitive fields HMACed. Give that worker read-only access to the audit file, and supply the matching health URL and cluster ID. The worker selects and returns only the timestamp of a successful configured rotation audit response within its scan window. Rotation metadata gives no closure credit and its absence gives no proof that rotation did not occur.

For independent legitimacy, add an `issuer_gate` outside the operation paths. A `file-issuer` observer reads an issuer-controlled JSON file containing the four authority key fields inside `key`, an `instance`, boolean `current`, and numeric UTC `valid_until` in Unix seconds. Keep it outside any rollback set it is meant to constrain and replace it atomically. A stale or unavailable witness yields unresolved legitimacy even if the operation can be exercised. Declared intent remains a separate field.

## Configure worker commands

An orchestrator config has `sources` keyed by source name. Each source contains an `argv` array for its trusted command. Set `"probe": true` on active probe sources. The command accepts a bounded JSON request on stdin and emits one JSON reply. Configure it as `counterfoil-worker /protected/config.json` under the assigned service identity, using a local service launcher or a fixed SSH forced command. For SSH, pin the host key, use a dedicated identity with forwarding and PTY disabled, and keep corrective credentials unavailable to observers. Treat the orchestrator configuration and its command paths as trusted local code.

Each worker config has `source`, `mode`, `kind`, a `backend` object, and an `allow` list. An allowed gate binding contains the four authority key fields, `gate`, `instance`, and the exact `target` object. Copy those values from your declaration. An issuer gate without an explicit target uses `{}`. Supported combinations:

| Mode and kind | Backend settings | Minimum intended authority |
|---|---|---|
| `observe` / `pg-session` | `dsn` | Connect, `pg_read_all_stats`, and execute on `pg_control_system()`. The worker refuses absence claims without statistics visibility. |
| `probe` / `pg-login` | `dsn`, `instance_dsn` | Explicitly authorized credential generation for the test login, plus a separate instance verifier connection to the same endpoint. Scope password-rejection claims to the declared PostgreSQL password path. |
| `observe` / `redis-acl` | `url` | ACL DRYRUN for the configured user/key and INFO for instance identity. This samples policy separately from a login or GET. |
| `probe` / `redis-get` | `url`, `identity_url` | Active GET through the granted credential for the named key, plus an INFO-capable identity connection. Key values are discarded. A missing key is unresolved. |
| `rotation` / `vault-audit` | `health_url`, `audit_file` | Read the audit sink and check Vault cluster identity. Each allowed item has `key`, `instance` and an exact Vault audit `path`. |
| `observe` / `file-issuer` | `file` | Read the independently maintained issuer assertion. |
| `correct` / `pg-session` | `dsn` | Connect, read the postmaster identity, and execute the guarded termination function for a scoped target independently authorized in PostgreSQL. |

The corrector config uses an independent worker and a constrained native role. Install [the guarded PostgreSQL function](../deploy/postgresql.sql) in the target database in the intended owning role. Assign the function owner the privileges needed for complete backend statistics and signaling the permitted backend classes. Configure its schema and tables so application, observation, and probe roles cannot write the guard or execute correction. Grant the correction role schema usage, instance-read access, and execute on the exact guarded function only. Use a non-superuser application role. Populate the native intent row with the exact scope, grant, generation, operation, guard epoch, role, database, PID and backend start. Change the guard epoch or disable the row when that authority changes. Coordinate authority changes with the advisory lock `pg_advisory_xact_lock(1788905194, 1)`; a native row lock stabilizes the enabled guard during execution.

For a correction-enabled orchestrator config, add a `correction` object with its independent `source`, `argv` and an `allow` list containing `{"kind":"terminate-session","binding":{...}}`. Grant access to this configuration and transport only to the corrective orchestration identity. A declaration alone does not authorize an action. The mechanism re-observes the target with a separate authorized statistics worker and rechecks the guard and exact backend identity on the database before signaling. PostgreSQL's native termination interface signals by PID. A residual backend-exit and PID-reuse window remains between identity lookup and signal, particularly under extreme PID churn. Disable unattended termination where that platform assumption is unacceptable.

## Reconcile

Examples assume `STATE` is a private SQLite file, `OBS` is the observation configuration and `FIX` is the separately authorized correction configuration.

```sh
counterfoil --db "$STATE" register grant.json
counterfoil --db "$STATE" --config "$OBS" observe billing-read C0 read-invoice-marker billing-test
counterfoil --db "$STATE" --config "$OBS" observe billing-read C0 read-invoice-marker billing-test --probe
counterfoil --db "$STATE" show billing-read C0 read-invoice-marker billing-test
counterfoil --db "$STATE" history billing-read C0 read-invoice-marker billing-test
counterfoil --db "$STATE" plan billing-read C0 read-invoice-marker billing-test session
counterfoil --db "$STATE" --config "$FIX" apply "$ACTION"
counterfoil --db "$STATE" action "$ACTION"
counterfoil --db "$STATE" --config "$OBS" verify "$ACTION"
```

Set `ACTION` to the ID returned by `plan`. Use `--probe` only with separately delegated probe credentials. Use the native Vault control to rotate outside this loop. To register a residual obligation, use `obligation GRANT GENERATION OPERATION SCOPE NAME`. The ledger preserves its pending state across revised declarations. Settlement remains an independently authorized external workflow in this increment.

Use `run --interval 30` for periodic observation, or `run` for one pass. Add `--auto` only to the separately authorized correction service. A machine policy dispatches at most once for a revision and target. The SQLite ledger uses durable commits and a local file lock. Run it on a local filesystem and use SQLite's backup mechanism for live copies. Restoring a reconciler backup can restore historical intentions and evidence. Before enabling correction after a restore, pin the current backend instance, validate native guard epochs and external witnesses, and explicitly re-admit the corrective policy.

After an interruption, `recover` records unresolved dispatches. `run` also does this and attempts fresh observation for pending effects, including actions from older revisions. It never resends an uncertain request. An accepted corrective response means signaling was accepted by the native guard. Verified absence establishes the target postcondition. Other agents or natural exit may have caused it. If the verifier is unavailable, use `action` and `history` to inspect the unresolved record, re-establish independent visibility and call `verify`.

## Interpret composed assessments

A fresh gate sample describes a scoped read taken during one observation.
Freshness controls how long the sample stays eligible. It provides no guarantee
that the state persisted through another gate's observation. An effective verdict
of `exercisable` identifies a sampled open one-gate path. A `closed` verdict
identifies a sampled blocked common fence or one sampled blocker shared by every
path in a complete declaration. Read `witness_gate` and the matching observation
history for the scope of that determination.

When establishing the result requires combining independent samples,
`effective` is `unresolved` with basis `joint-validity-unestablished`.
A cycle records a source as unavailable when its command is absent or its probe
is disabled. This supersedes that source's earlier samples. Individual gate
results remain available. Conflicting reports from one source at its latest
sample timestamp make the gate unresolved until a newer sample supersedes them.
A path can show a sampled blocker
even when closure across all paths is unresolved. Worker-provided `valid_until` on an ordinary gate sample is a freshness cap.

### Bind a coordinated observation

A declaration may set `joint_source` to an object such as
`{"source":"coordinator","instance":"fixture-control-1","max_age":15}`.
The source is dedicated to coordinated captures. Configure an observation
command with worker `mode: joint`, `kind: file-joint`, and `backend.file`
pointing to an independently maintained file. Use an exact `allow` binding
for the capture. The binding contains the four authority key fields, the
coordinator `instance`, the declaration's `paths` and `coverage`, and
`gates` mapping each path gate to its pinned `instance` and `target`. An
unspecified target is an empty object.

The producer writes a JSON object with that `binding`, its coordinator
`instance`, a monotonically increasing integer `sequence`, a Unix-second
`captured_at` timestamp, and a `states` object giving one boolean for every
gate in the binding. Replace the file atomically. Use `states: null` at a
higher sequence to invalidate a capture before an authority transition. Keep
the producer and its sequence outside rollback sets it is intended to
constrain. The producer must establish all gate states together within the
declared envelope. Atomic file replacement only publishes that evidence.
It cannot turn sequential observations into a valid coordinated capture.

Counterfoil checks the exact binding, complete gate set, capture age,
monotonicity in the retained ledger, capture time relative to declaration,
and contrary independent evidence sampled
at or after the capture. It never combines part of a capture with unrelated
gate samples. Sequence memory survives a new declaration revision with the
same binding. After restoring the ledger, run fresh observation against the
surviving producer before relying on any retained output. Joint evidence
describes its capture instant and grants no continuing validity, present issuer
legitimacy, or corrective authority.

#### PostgreSQL enforcement-backed captures

[The PostgreSQL joint policy](../deploy/postgresql-joint.sql) is an opt-in
enforcement boundary for a named operation. Its exercise function returns the
protected value only when every gate in the selected path is open for the
authenticated application role. The policy table stays private. Grant the
application only schema usage and function execution for
`counterfoil_joint.exercise(jsonb,integer)`. Give a separate observer
schema usage and execution for `counterfoil_joint.capture(jsonb)` and
access to `pg_control_system()` for instance identification. Bind the exact
application and observer login roles in each policy row. Keep other routes
to the protected value outside the claimed envelope.

Configure the joint observer as `mode: joint`, `kind: pg-joint`, with
`backend.dsn` for the observer and the exact joint binding in `allow`.
Use the pinned PostgreSQL postmaster identity for the coordinator. A
capture reads one policy row and holds a row lock against updates and
deletion while assigning the capture timestamp and sequence. The same row
drives native exercise decisions. Evidence applies to that row and capture
instant. It gives no coverage for unrelated database privileges or
enforcement systems.

### Hold corrective dispatch during rollback recovery

Set `correction.admission_file` to an operator-maintained file outside the
orchestrator and native receipt rollback sets. With that setting, only the
exact JSON document `{"admitted": true}` permits dispatch. Missing, malformed,
or negative admission holds the action. Automated cycles report the hold
before planning another action. Counterfoil rechecks the file after preflight.
Keep this admission separate from the native guard. The file check is not
atomic with the native operation.

Withdraw admission before restarting a corrective workflow on restored
state. If an independently retained receipt exists, use it for the exact
request and keep request acceptance separate from effect verification. When
both histories are gone, record a pending obligation for the unknown prior
dispatch and reassess the current target. Fresh absence can establish a
current postcondition. It cannot establish which history occurred. Keep
dispatch held until the independent authority admits it again.

## Constellation consumption

The supported interface is the versioned `authority.assessment.v1` JSON returned by `show` and each assessment in `run`. The `metrics` command re-evaluates freshness when it produces Prometheus output for a node exporter textfile collector. An operator can schedule the projection with an atomic rename and consume it through existing node exporter and vmalert paths:

```sh
tmp=$(mktemp "$TEXTFILE_DIR/authority.XXXXXX")
if counterfoil --db "$STATE" metrics > "$tmp"; then
    chmod 0644 "$tmp"
    mv "$tmp" "$TEXTFILE_DIR/authority.prom"
else
    rm -f "$tmp"
fi
```

Expose only approved nonsecret grant labels. Include the projection timestamp in alert freshness conditions. The JSON history carries evidence details and action outcomes. A Constellation operator can request a run through an installed, fixed entry point using observation-only credentials or a separately approved correction role. Constellation does not need this repository at runtime. No live collector rules, deployment wiring, or NQ profiles changed in this increment.

The [observation alert rules](../deploy/authority-observation.rules.yml) select
node_exporter scrape targets marked `authority_projection: enabled`. Set that
target label only where a projection is expected. Keep each `job` and
`instance` pair unique within the evaluator. The rules distinguish a fresh
authority divergence, an unresolved assessment, a stale or future timestamp, a missing projection on a
reachable collector, and a failed scrape. The sample age limit is 120 seconds
with five seconds of future clock tolerance. Adjust those values if the
observation and collection intervals require it. Keep monitoring inventory in
its existing deployment system so a removed scrape target is still detectable.

### Schedule observation on a disposable Linux host

Install the orchestrator at `/opt/authority/bin/counterfoil` using a virtual environment
at `/opt/authority`. Install [the projection script](../deploy/authority-observe)
at `/opt/authority/bin/authority-observe` and [the service](../deploy/authority-observe.service)
and [timer](../deploy/authority-observe.timer) under `/etc/systemd/system`.
Keep those installed files root-owned. Create an unprivileged `authority` system
user and group. Give that account read access to `/etc/authority/observation.json`
and only the worker configuration and transport needed for observation. Leave out
correction policies and probe credentials. The unit's command runs with neither
`--probe` nor `--auto`.

Provision the private ledger directory and a separate collector directory. Run
these commands on the disposable host as an administrator after provisioning the
account and installing the files:

```sh
install -d -m 0700 -o authority -g authority /var/lib/authority
install -d -m 0755 -o authority -g authority /var/lib/authority-metrics
runuser -u authority -- /opt/authority/bin/counterfoil --db /var/lib/authority/ledger.db register grant.json
systemctl daemon-reload
systemctl start authority-observe.service
systemctl enable --now authority-observe.timer
systemctl status authority-observe.timer
journalctl -u authority-observe.service
```

Provide `grant.json` at a path the service account can read. Configure the
disposable node_exporter textfile collector to read
`/var/lib/authority-metrics`, or adapt the unit's projection destination to a
directory already read by the collector and writable by this account. A failed
cycle leaves the previous projection intact. Treat a missing projection, a stale
projection timestamp, and a freshly reported `unresolved` verdict as distinct
conditions. Set the stale threshold against the longest expected cycle plus the
timer interval and collection delay. Use `show` for gate diagnostics and
`history` for the underlying observations.

Disable observation with `systemctl disable --now authority-observe.timer`
and `systemctl stop authority-observe.service`. Withdraw that host's metrics
from collection or remove the old `authority.prom` projection. The ledger
remains in the private state directory for inspection. The
[transient timer drill](../experiments/observation-timer/README.md) exercises
repeated publication under a user systemd manager with temporary state.

## Observe PostgreSQL rotation and retirement

Set `inventory` on the grant declaration to name the exact observation:

```json
{"source":"pg-inventory","instance":"PINNED-POSTGRESQL-INSTANCE","role":"app_reader","database":"billing","max_age":90}
```

Configure that source in the orchestrator's `sources` map. Use a worker with
`mode: inventory`, `kind: pg-inventory`, and a `backend.dsn` for a dedicated
observer with `pg_read_all_stats` and execution on `pg_control_system()`.
Its `allow` entry includes the four authority key fields and the exact
`instance`, `role`, and `database` from the inventory. No probe access or
correction role is needed for inventory.

1. Before rotation, run observation and inspect impact. The inventory samples
   client sessions of that role in that database and direct member roles
   from the PostgreSQL catalog. It reports at most 100 of each. Member roles
   are cluster-scoped. The report names declaration dependents separately.
2. Rotate through your existing credential issuer. Use the existing Vault
   audit source for rotation timestamps where available. Run observation
   again. An independent, explicitly enabled old-password probe can establish
   sampled login rejection. Sessions that predate the observed rotation are
   possible residual exposures. PostgreSQL does not identify the credential
   generation used by an established session.
3. Reconcile work still using the old authority. Review unassigned sessions
   and direct memberships with their owners. Use a separately authorized
   workflow to drain sessions or change memberships. Add a pending obligation
   with `obligation` when resolution requires investigation or independent
   settlement. Re-run observation and impact after the change.

```sh
counterfoil --db "$STATE" --config "$OBS" run
counterfoil --db "$STATE" impact billing-db/C0 --format text
```

Use `run --probe` only where the config and test envelope authorize an active
credential probe. `run` records inventory and observations in the ledger.
During retirement, the report can show sampled closure within the declared
scope when root intent is retired, declared paths are sampled closed, the
configured inventory is fresh and empty, and the report has no unresolved
links or pending obligations. Closure and inventory are sampled separately.
The result establishes neither simultaneous nor continuing retirement.
Discovery coverage remains partial. A truncated
or unavailable inventory cannot support that conclusion. The scope excludes
undeclared roles, other databases, application dependency graphs and unknown
credential copies. Use `history` to inspect the retained observations and
`show` for the gate evidence behind a result.

## Inspect declared impact

Run `counterfoil --db "$STATE" impact billing-db/C0` to get the versioned
JSON report. Add `--format text` for an operator summary with sampled witness
gates, unresolved links, and pending obligations. The command traverses reverse
dependency and derivation links from all registered operation/scope records for
the grant generation. For a traversable link, specify the target's exact
`grant`, `generation`, `operation`, and `scope` alongside its `relation`
(`depends-on` or `derived-from`). The report lists reachable declarations
once, including cycles, with scoped assessments, unresolved gates, and
obligations. Older links with only a grant name appear as unresolved when
relevant. Discovery coverage is partial because this command reads the local
inventory. Its output leaves retirement unestablished. Use `show` with an individual declaration's grant,
generation, operation, and scope for the source-level evidence behind the summary.

## Follow a retirement over time

Start the watch before rotation, after collecting a baseline:

```sh
counterfoil --db "$STATE" --config "$OBS" run
counterfoil --db "$STATE" retirement billing-db/C0 --start --format text
```

The same periodic `run` command updates each watched grant generation after all
declarations have been observed. Use the existing timer or `run --interval 30`.
Enable probes only where their credential use is separately authorized. Inspect
the baseline, current result, and blockers with
`counterfoil --db "$STATE" retirement billing-db/C0 --format text`.
The default JSON includes the full before and after records. The ledger records
state changes and retains the original baseline across restart. A watch can
return to unresolved if its evidence becomes stale or a residual appears.
It issues no corrective action by itself.

### Redis connections

For Redis inventory, set `kind: redis` inside `inventory`, provide `role` as the
Redis ACL username, and omit `database`. Use the pinned Redis run ID for
`instance`. The source uses worker `mode: inventory`, `kind: redis-inventory`,
and a `backend.url` for a separately delegated observer. The allow binding
includes the four authority key fields, instance, and role. The observer
uses `INFO server` and `CLIENT LIST TYPE normal`, returning at most 100 matching
client IDs and ages. Redis returns its full client list to the worker. Output
bounds do not limit the work performed by Redis. Use a separate observer
user so its own socket does not count as a residual of the target user.

Password removal can stop a new authentication while an authenticated socket
continues operating. The existing `redis-get` probe samples the old credential's
configured GET. The inventory identifies residual authenticated clients with
unassigned credential generation. It does not inspect what those clients read
or claim to cover replication, cluster-bus, or other special connections.

### Vault lifecycle inputs

Configure `rotation_sources` with the existing `rotation` worker mode and a
separate source per observed event. A rotation rule pins the cluster, authority
key, exact rotation path, and the audit file. To observe a single lease, set
`event: lease-renew` or `event: lease-revoke`, the exact matching path
`sys/leases/renew` or `sys/leases/revoke`, and `lease_hash` to the lease ID's
HMAC for that audit device. Obtain the HMAC through the Vault operator's
existing custody procedure. Counterfoil exports only the kind and event time.
The parser expects a successful response with an exact hashed
`request.data.lease_id`. It does not infer lease identity from path prefixes
or read raw credentials. A revoke API response can acknowledge a queued
operation. Neither rotation nor lease audit metadata establishes native
enforcement or session retirement.

### PostgreSQL role and object impact

The PostgreSQL 16 inventory connects to the declared database. In addition
to direct memberships it uses native role checks for transitive membership,
immediately inherited privileges, and `SET ROLE` eligibility. It excludes
superusers from the transitive scan. It also reports sampled ownership,
ACL, and policy dependencies on the target role for objects in that database.
These records describe the role and its dependent objects, independently
of which credential generation authenticated a session. They are not a
complete privilege or cross-database dependency inventory.
