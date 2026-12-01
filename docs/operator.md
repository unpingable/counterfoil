# Operating the authority reconciler

The reconciler records an operator's intended authority and compares it with scoped evidence from existing infrastructure. The initial controls cover PostgreSQL sessions and password-authentication probes, Vault rotation audit events, Redis ACL policy and scoped GET probes, and an external issuer witness. The implementation supports PostgreSQL session termination through a guarded native function.

## Install and qualify

Use Linux with Python 3.12 or later. Install in a dedicated environment:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install '.[workers]'
.venv/bin/authority --help
.venv/bin/authority-worker --help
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

An orchestrator config has `sources` keyed by source name. Each source contains an `argv` array for its trusted command. Set `"probe": true` on active probe sources. The command accepts a bounded JSON request on stdin and emits one JSON reply. Configure it as `authority-worker /protected/config.json` under the assigned service identity, using a local service launcher or a fixed SSH forced command. For SSH, pin the host key, use a dedicated identity with forwarding and PTY disabled, and keep corrective credentials unavailable to observers. Treat the orchestrator configuration and its command paths as trusted local code.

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
authority --db "$STATE" register grant.json
authority --db "$STATE" --config "$OBS" observe billing-read C0 read-invoice-marker billing-test
authority --db "$STATE" --config "$OBS" observe billing-read C0 read-invoice-marker billing-test --probe
authority --db "$STATE" show billing-read C0 read-invoice-marker billing-test
authority --db "$STATE" history billing-read C0 read-invoice-marker billing-test
authority --db "$STATE" plan billing-read C0 read-invoice-marker billing-test session
authority --db "$STATE" --config "$FIX" apply "$ACTION"
authority --db "$STATE" action "$ACTION"
authority --db "$STATE" --config "$OBS" verify "$ACTION"
```

Set `ACTION` to the ID returned by `plan`. Use `--probe` only with separately delegated probe credentials. Use the native Vault control to rotate outside this loop. To register a residual obligation, use `obligation GRANT GENERATION OPERATION SCOPE NAME`. The ledger preserves its pending state across revised declarations. Settlement remains an independently authorized external workflow in this increment.

Use `run --interval 30` for periodic observation, or `run` for one pass. Add `--auto` only to the separately authorized correction service. A machine policy dispatches at most once for a revision and target. The SQLite ledger uses durable commits and a local file lock. Run it on a local filesystem and use SQLite's backup mechanism for live copies. Restoring a reconciler backup can restore historical intentions and evidence. Before enabling correction after a restore, pin the current backend instance, validate native guard epochs and external witnesses, and explicitly re-admit the corrective policy.

After an interruption, `recover` records unresolved dispatches. `run` also does this and attempts fresh observation for pending effects, including actions from older revisions. It never resends an uncertain request. An accepted corrective response means signaling was accepted by the native guard. Verified absence establishes the target postcondition. Other agents or natural exit may have caused it. If the verifier is unavailable, use `action` and `history` to inspect the unresolved record, re-establish independent visibility and call `verify`.

## Constellation consumption

The supported interface is the versioned `authority.assessment.v1` JSON returned by `show` and each assessment in `run`. The `metrics` command re-evaluates freshness when it produces Prometheus output for a node exporter textfile collector. An operator can schedule the projection with an atomic rename and consume it through existing node exporter and vmalert paths:

```sh
tmp=$(mktemp "$TEXTFILE_DIR/authority.XXXXXX")
if authority --db "$STATE" metrics > "$tmp"; then
    chmod 0644 "$tmp"
    mv "$tmp" "$TEXTFILE_DIR/authority.prom"
else
    rm -f "$tmp"
fi
```

Expose only approved nonsecret grant labels. Include the projection timestamp in alert freshness conditions. The JSON history carries evidence details and action outcomes. A Constellation operator can request a run through an installed, fixed entry point using observation-only credentials or a separately approved correction role. Constellation does not need this repository at runtime. No live collector rules, deployment wiring, or NQ profiles changed in this increment.
