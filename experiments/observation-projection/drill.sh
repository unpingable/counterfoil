#!/bin/bash
set -euo pipefail

if [[ ! -f /run/.containerenv ]]; then
    echo 'Run this drill inside its disposable Podman container.' >&2
    exit 2
fi

export DEBIAN_FRONTEND=noninteractive PYTHONDONTWRITEBYTECODE=1
apt-get update -qq
apt-get install -qq -y --no-install-recommends python3 python3-venv prometheus-node-exporter prometheus redis-server > /tmp/packages.log
python3 -m venv /tmp/authority-venv
export PATH=/tmp/authority-venv/bin:"$PATH"
python3 -m pip install --quiet --disable-pip-version-check 'redis==5.2.1'
cd /src
export PYTHONPATH=/src
mkdir -p /tmp/authority/{text,tsdb}
cd /tmp/authority
trap 'code=$?; if (( code )); then for log in exporter.log prometheus.log text/authority.prom; do if [[ -f "$log" ]]; then tail -20 "$log"; fi; done; if [[ -x ./authority ]]; then ./authority --db state history dogfood-redis C0 read disposable; fi; fi' EXIT

redis-server --bind 127.0.0.1 --port 16379 --save "" --appendonly no --daemonize yes
redis-cli -p 16379 ACL SETUSER reader on +get '~marker' >/dev/null
instance=$(redis-cli -p 16379 --raw INFO server | sed -n 's/^run_id:\([a-z0-9]*\).*/\1/p')
test -n "$instance"
python3 - "$instance" <<'PY'
import json
from pathlib import Path
import sys
key = dict(grant="dogfood-redis", generation="C0", operation="read", scope="disposable")
binding = dict(key, gate="policy", instance=sys.argv[1], target=dict(user="reader", key="marker"))
grant = dict(key, intended="active", subject="reader", paths=[["policy"]],
             coverage=dict(complete=True, envelope="one disposable Redis ACL"),
             gates=dict(policy=dict(instance=binding["instance"], sources=["redis"], max_age=30,
                                    target=binding["target"])))
worker = dict(source="redis", mode="observe", kind="redis-acl",
              backend=dict(url="redis://127.0.0.1:16379"), allow=[binding])
config = dict(sources=dict(redis=dict(argv=["python3", "-m", "reconciler.worker",
                                            "/tmp/authority/worker.json"])))
for name, data in (("grant", grant), ("worker", worker), ("config", config)):
    Path(name + ".json").write_text(json.dumps(data))
PY
cat > authority <<'SH'
#!/bin/sh
exec python3 -m reconciler.cli "$@"
SH
chmod +x authority
./authority --db state register grant.json
cat > prometheus.yml <<'YAML'
global:
  scrape_interval: 1s
  evaluation_interval: 1s
rule_files: [rules.yml]
scrape_configs:
  - job_name: authority-dogfood
    static_configs:
      - targets: ['127.0.0.1:19100']
YAML
cat > rules.yml <<'YAML'
groups:
  - name: authority-dogfood
    rules:
      - alert: AuthorityObservationUnresolved
        expr: |
          authority_reconciler_effective_state{state="unresolved",job="authority-dogfood"} == 1
          and on(job,instance)
          (time() - authority_reconciler_assessment_generated_timestamp_seconds{job="authority-dogfood"} < 10)
YAML
promtool check config prometheus.yml
prometheus-node-exporter --web.listen-address=127.0.0.1:19100 --collector.disable-defaults --collector.textfile --collector.textfile.directory="$PWD/text" > exporter.log 2>&1 &
prometheus --config.file="$PWD/prometheus.yml" --storage.tsdb.path="$PWD/tsdb" --web.listen-address=127.0.0.1:19090 > prometheus.log 2>&1 &
observe() { /src/deploy/authority-observe "$PWD/authority" "$PWD/state" "$PWD/config.json" "$PWD/text"; }
verify() {
    python3 - "$@" <<'PY'
import json
import sys
import time
from urllib.request import urlopen
from urllib.parse import urlencode
state, expected_alert = sys.argv[1], sys.argv[2] == "firing"
base = "http://127.0.0.1:19090/api/v1/"
query = urlencode({"query": 'authority_reconciler_effective_state{state="' + state + '"} == 1'})
deadline = time.monotonic() + 20
while time.monotonic() < deadline:
    try:
        with urlopen(base + "query?" + query, timeout=2) as reply:
            series = json.load(reply)["data"]["result"]
        with urlopen(base + "alerts", timeout=2) as reply:
            alerts = json.load(reply)["data"]["alerts"]
        firing = any(a["labels"]["alertname"] == "AuthorityObservationUnresolved" and a["state"] == "firing"
                     for a in alerts)
        if series and firing == expected_alert:
            print(json.dumps({"scraped_state": state, "unresolved_alert_firing": firing}))
            break
    except OSError:
        pass
    time.sleep(.25)
else:
    raise SystemExit("expected scrape and alert state did not arrive")
PY
}
observe
verify exercisable clear
redis-cli -p 16379 shutdown nosave
observe
verify unresolved firing
redis-server --bind 127.0.0.1 --port 16379 --save "" --appendonly no --daemonize yes
redis-cli -p 16379 ACL SETUSER reader on +get '~marker' >/dev/null
observe
./authority --db state show dogfood-redis C0 read disposable
./authority --db state show dogfood-redis C0 read disposable | python3 -c '
import json,sys
result=json.load(sys.stdin)
assert result["gates"]["policy"]["sources"]["redis"] == "wrong-instance", result
'
verify unresolved firing
