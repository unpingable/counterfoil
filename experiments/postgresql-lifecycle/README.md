# Native PostgreSQL rotation and retirement drill

Stage a read-only checkout in an authorized disposable Ubuntu 24.04 rootless
Podman container:

```sh
podman run --rm --pull never --memory 1g --pids-limit 128 \
    --security-opt no-new-privileges --volume "${STAGED_SOURCE}:/src:ro" \
    docker.io/library/ubuntu:24.04 bash /src/experiments/postgresql-recovery/run.sh \
    /src/experiments/postgresql-lifecycle/drill.py
```

The fixture enables SCRAM for one synthetic role and changes its password
through PostgreSQL. A fixture administrator records the time of the committed
rotation. It exercises the existing old-password probe, the actual PostgreSQL
inventory worker, and the impact report. After rotation, the old login fails
while the original session can still execute a query. The inventory identifies
a session that predates the rotation and a direct member role. After the session
exits and the fixture membership is revoked, the report yields sampled closure
within the declared envelope. The base unit tests separately exercise pending
obligations and unavailable inventory.
