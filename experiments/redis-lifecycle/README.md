# Five-minute Redis retirement demonstration

From a read-only source checkout, run the disposable fixture in rootless
Podman. The container downloads Redis and the pinned Python client.

```sh
podman run --rm --memory 1g --pids-limit 128 --volume "$PWD:/src:ro" \
    docker.io/library/ubuntu:24.04 bash /src/experiments/redis-lifecycle/run.sh
```

1. The watcher records an old credential that can still read a marker.
2. The fixture rotates the ACL password. A new connection with the old
   password fails, while the existing client still reads the marker. The
   impact report shows the connected client and keeps retirement unresolved.
3. The existing connection exits. A new observation records sampled closure,
   and the watch shows the before-and-after assessments and connection counts.

The fixture uses synthetic credentials, a loopback Redis server, and no
published container ports. The watch describes the configured operation's
sampled closure. Discovery coverage remains partial, and later cycles can
reopen the watch if evidence expires or a residual connection appears.
