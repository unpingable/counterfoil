# Deployment and monitoring

Use [getting started](getting-started.md) to select and install the package.
Give the orchestration account a private directory for the SQLite ledger and
lock. Keep the ledger on a local filesystem. Use SQLite's backup interface
for live copies. Keep backend credentials and audit access in each worker's
private configuration. Configure TLS or authenticated private transports for
workers deployed separately.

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

Expose only approved nonsecret grant labels. Include the projection timestamp in alert freshness conditions. The JSON history carries evidence details and action outcomes. A Constellation operator can request a run through an installed, fixed entry point using observation-only credentials or a separately approved correction role. Constellation does not need this repository at runtime.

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
