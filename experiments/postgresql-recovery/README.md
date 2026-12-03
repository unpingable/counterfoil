# Native PostgreSQL policy and recovery drill

Stage a read-only checkout in an authorized disposable Ubuntu 24.04 rootless
Podman container and run:

```sh
podman run --rm --pull never --memory 1g --pids-limit 128 \
    --security-opt no-new-privileges --volume "${STAGED_SOURCE}:/src:ro" \
    docker.io/library/ubuntu:24.04 bash /src/experiments/postgresql-recovery/run.sh
```

The script installs PostgreSQL 16 and the pinned Psycopg client inside the
container. It creates a private temporary PostgreSQL cluster with distinct
application, observer and corrective database roles. The fixture uses
local trust authentication over container loopback. Publish no ports.

The joint test exercises the actual application function and checks that
the native capture blocks until a concurrent policy change commits. The
correction tests use actual PostgreSQL backend signaling and receipts. Two
independently interrupted TCP relays separate observer and corrector
reachability. The drill also loses a reply after the native receipt and
verifies the effect when independent observation returns.

A rollback control restores the orchestrator SQLite backup and removes the
native receipt to reproduce its earlier empty state. One variant retains a
separate receipt and explicit hold. A second removes the independent record
and admission and preserves an unresolved obligation while dispatch stays
held. A naturally disconnected control produces the same normalized
orchestrator state, receipt count, and current assessment as the erased
correction history. Native target identities differ between the controls.
This equivalence covers the selected operator evidence, not all server logs.

The TCP cuts do not alter host networking. The test does not recreate
postmaster crash recovery, physical cross-host isolation, a full PostgreSQL
data-directory rollback, or the documented backend PID-reuse race.
