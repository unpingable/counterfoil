# Configuration reference

Use [getting started](getting-started.md) to try the CLI first. This reference
describes the declaration, worker permissions, and evidence contracts used by
the [operator workflows](operator.md).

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
| `inventory` / `pg-inventory` | `dsn` | Observe sessions, role membership, and database-local dependencies. See [PostgreSQL inventory](#postgresql-inventory). |
| `inventory` / `redis-inventory` | `url` | Read Redis INFO and the normal client list. See [Redis connections](#redis-connections). |
| `joint` / `file-joint`, `pg-joint` | `file` or `dsn` | Consume one scoped coordinated capture. See [coordinated evidence](#coordinated-evidence). |
| `correct` / `pg-session` | `dsn` | Connect, read the postmaster identity, and execute the guarded termination function for a scoped target independently authorized in PostgreSQL. |

## PostgreSQL inventory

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

## Redis connections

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

## Vault lifecycle inputs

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

## PostgreSQL role and object impact

The PostgreSQL 16 inventory connects to the declared database. In addition
to direct memberships it uses native role checks for transitive membership,
immediately inherited privileges, and `SET ROLE` eligibility. It excludes
superusers from the transitive scan. It also reports sampled ownership,
ACL, and policy dependencies on the target role for objects in that database.
These records describe the role and its dependent objects, independently
of which credential generation authenticated a session. They are not a
complete privilege or cross-database dependency inventory.

## Coordinated evidence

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
