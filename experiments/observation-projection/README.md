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

The drill uses the project's pinned Redis worker dependency. It projects one
observed Redis ACL through the actual authority CLI and node_exporter textfile
collector. A disposable Prometheus evaluates the freshness-filtered alert.
Expect an exercisable sample with the alert clear, unresolved with the alert
firing after Redis shutdown, and unresolved with a wrong-instance diagnostic
after Redis restarts.

The drill covers textfile scraping and alert evaluation in a single disposable
host environment. It does not involve the production Constellation collector or
notification routes. A systemd timer, sustained monitoring, and notification
delivery require separate verification.
