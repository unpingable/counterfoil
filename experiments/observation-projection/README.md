# Disposable Redis observation and alert drill

Stage the repository source and this script under a private directory on an
approved test host with rootless Podman. Use a disposable Ubuntu 24.04
container, mount the staged source read-only at `/src`, and run the script
inside that container. The script installs test dependencies inside the
container and uses loopback listeners. Publish no ports. Remove the container
and staging directory after the run.

```sh
podman run --rm --pull never --memory 1g --pids-limit 128 \
    --security-opt no-new-privileges \
    --volume "${STAGED_SOURCE}:/src:ro" docker.io/library/ubuntu:24.04 \
    bash /src/experiments/observation-projection/drill.sh
```

The drill uses the project's pinned Redis worker dependency. It projects a
Redis ACL assessment through the real authority CLI and node_exporter textfile
collector. Disposable Prometheus loads the same alert rules shipped in
`deploy`. Alertmanager delivers firing events to a loopback webhook, and the
drill verifies receipt for each injected condition:

- Removing the declared Redis ACL permission reports divergence from active
  intent. Restoring it clears the alert.
- Shutting down Redis produces a fresh unresolved assessment. Restarting Redis
  with a new identity leaves the verdict unresolved and reports wrong-instance.
- Replacing the projection timestamp with an old value fires the stale
  projection alert and clears the fresh unresolved alert.
- Removing the file fires the missing projection alert while node_exporter
  remains reachable.
- Stopping node_exporter changes the alert to a failed scrape.

The drill covers scraping, evaluation and webhook delivery in one disposable
host environment. It does not involve the production Constellation collector
or notification routes. A persistent systemd timer and sustained monitoring
require separate verification.
