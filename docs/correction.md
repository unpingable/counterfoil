# Separately authorized correction

A declaration and its observations provide inputs to an operator's decision.
Use correction only where an independent policy and native guard authorize
the exact request.

## Configure guarded PostgreSQL session termination

The corrector config uses an independent worker and a constrained native role. Install [the guarded PostgreSQL function](../deploy/postgresql.sql) in the target database in the intended owning role. Assign the function owner the privileges needed for complete backend statistics and signaling the permitted backend classes. Configure its schema and tables so application, observation, and probe roles cannot write the guard or execute correction. Grant the correction role schema usage, instance-read access, and execute on the exact guarded function only. Use a non-superuser application role. Populate the native intent row with the exact scope, grant, generation, operation, guard epoch, role, database, PID and backend start. Change the guard epoch or disable the row when that authority changes. Coordinate authority changes with the advisory lock `pg_advisory_xact_lock(1788905194, 1)`; a native row lock stabilizes the enabled guard during execution.

For a correction-enabled orchestrator config, add a `correction` object with its independent `source`, `argv` and an `allow` list containing `{"kind":"terminate-session","binding":{...}}`. Grant access to this configuration and transport only to the corrective orchestration identity. A declaration alone does not authorize an action. The mechanism re-observes the target with a separate authorized statistics worker and rechecks the guard and exact backend identity on the database before signaling. PostgreSQL's native termination interface signals by PID. A residual backend-exit and PID-reuse window remains between identity lookup and signal, particularly under extreme PID churn. Disable unattended termination where that platform assumption is unacceptable.

## Plan, apply, and verify

```sh
counterfoil --db "$STATE" plan billing-read C0 read-invoice-marker billing-test session
counterfoil --db "$STATE" --config "$FIX" apply "$ACTION"
counterfoil --db "$STATE" action "$ACTION"
counterfoil --db "$STATE" --config "$OBS" verify "$ACTION"
```

Set `ACTION` to the ID returned by `plan`. The observation worker verifies
effects under its separate observation identity.

Use `run --interval 30` for periodic observation, or `run` for one pass. Add `--auto` only to the separately authorized correction service. A machine policy dispatches at most once for a revision and target. The SQLite ledger uses durable commits and a local file lock. Run it on a local filesystem and use SQLite's backup mechanism for live copies. Restoring a reconciler backup can restore historical intentions and evidence. Before enabling correction after a restore, pin the current backend instance, validate native guard epochs and external witnesses, and explicitly re-admit the corrective policy.

After an interruption, `recover` records unresolved dispatches. `run` also does this and attempts fresh observation for pending effects, including actions from older revisions. It never resends an uncertain request. An accepted corrective response means signaling was accepted by the native guard. Verified absence establishes the target postcondition. Other agents or natural exit may have caused it. If the verifier is unavailable, use `action` and `history` to inspect the unresolved record, re-establish independent visibility and call `verify`.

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
