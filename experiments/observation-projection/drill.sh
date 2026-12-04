#!/bin/bash
set -euo pipefail

if [[ ! -f /run/.containerenv ]]; then
    echo 'Run this drill inside its disposable Podman container.' >&2
    exit 2
fi

export DEBIAN_FRONTEND=noninteractive PYTHONDONTWRITEBYTECODE=1
apt-get update -qq
apt-get install -qq -y --no-install-recommends python3 python3-venv prometheus-node-exporter prometheus prometheus-alertmanager redis-server > /tmp/packages.log
python3 -m venv /tmp/authority-venv
export PATH=/tmp/authority-venv/bin:"$PATH"
python3 -m pip install --quiet --disable-pip-version-check 'redis==5.2.1'
cd /src
export PYTHONPATH=/src
mkdir -p /tmp/authority/{text,tsdb}
cd /tmp/authority
trap 'code=$?; if (( code )); then for log in exporter.log prometheus.log alertmanager.log receiver.log text/authority.prom; do if [[ -f "$log" ]]; then tail -20 "$log"; fi; done; if [[ -x ./counterfoil-demo ]]; then ./counterfoil-demo --db state history dogfood-redis C0 read disposable; fi; fi' EXIT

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
config = dict(sources=dict(redis=dict(argv=["python3", "-m", "counterfoil.worker",
                                            "/tmp/authority/worker.json"])))
for name, data in (("grant", grant), ("worker", worker), ("config", config)):
    Path(name + ".json").write_text(json.dumps(data))
PY
cat > counterfoil-demo <<'SH'
#!/bin/sh
exec python3 -m counterfoil.cli "$@"
SH
chmod +x counterfoil-demo
./counterfoil-demo --db state register grant.json
cat > prometheus.yml <<'YAML'
global:
  scrape_interval: 1s
  evaluation_interval: 1s
rule_files: [/src/deploy/authority-observation.rules.yml]
alerting:
  alertmanagers:
    - static_configs:
        - targets: ['127.0.0.1:19093']
scrape_configs:
  - job_name: authority-dogfood
    static_configs:
      - targets: ['127.0.0.1:19100']
        labels:
          authority_projection: enabled
YAML
cat > alertmanager.yml <<'YAML'
route:
  receiver: fixture-webhook
  group_by: [alertname]
  group_wait: 0s
  group_interval: 1s
  repeat_interval: 1m
receivers:
  - name: fixture-webhook
    webhook_configs:
      - url: http://127.0.0.1:19094/
YAML
python3 - <<'PYTHON' > receiver.log 2>&1 &
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path

class Receiver(BaseHTTPRequestHandler):
    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        with Path("received.jsonl").open("a") as log:
            log.write(json.dumps(payload) + "\n")
        self.send_response(204)
        self.end_headers()

HTTPServer(("127.0.0.1", 19094), Receiver).serve_forever()
PYTHON
prometheus-alertmanager --config.file="$PWD/alertmanager.yml" --storage.path="$PWD/alert-data" \
    --web.listen-address=127.0.0.1:19093 --cluster.listen-address= > alertmanager.log 2>&1 &
promtool check config prometheus.yml
prometheus-node-exporter --web.listen-address=127.0.0.1:19100 --collector.disable-defaults --collector.textfile --collector.textfile.directory="$PWD/text" > exporter.log 2>&1 &
exporter_pid=$!
prometheus --config.file="$PWD/prometheus.yml" --storage.tsdb.path="$PWD/tsdb" --web.listen-address=127.0.0.1:19090 > prometheus.log 2>&1 &
observe() { /src/deploy/authority-observe "$PWD/authority" "$PWD/state" "$PWD/config.json" "$PWD/text"; }
verify() {
    python3 - "$@" <<'PY'
import json
import sys
import time
from urllib.request import urlopen
from urllib.parse import urlencode
from pathlib import Path

state, expected_alert = sys.argv[1:3]
received_log = Path("received.jsonl")
base = "http://127.0.0.1:19090/api/v1/"
query = urlencode({"query": 'authority_reconciler_effective_state{state="' + state + '"} == 1'})
deadline = time.monotonic() + 20
while time.monotonic() < deadline:
    try:
        with urlopen(base + "query?" + query, timeout=2) as reply:
            series = json.load(reply)["data"]["result"]
        with urlopen(base + "alerts", timeout=2) as reply:
            alerts = json.load(reply)["data"]["alerts"]
        firing = sorted(a["labels"]["alertname"] for a in alerts if a["state"] == "firing")
        received = set()
        if received_log.exists():
            for line in received_log.read_text().splitlines():
                for alert in json.loads(line)["alerts"]:
                    if alert["status"] == "firing":
                        received.add(alert["labels"]["alertname"])
        expected = [] if expected_alert == "clear" else [expected_alert]
        if bool(series) == (state != "absent") and firing == expected and set(expected) <= received:
            print(json.dumps({"scraped_state": state, "firing": firing,
                              "delivered": sorted(set(expected) & received)}))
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
redis-cli -p 16379 ACL SETUSER reader -get >/dev/null
observe
verify closed AuthorityObservationDivergence
redis-cli -p 16379 ACL SETUSER reader +get >/dev/null
observe
verify exercisable clear
redis-cli -p 16379 shutdown nosave
observe
verify unresolved AuthorityObservationUnresolved
redis-server --bind 127.0.0.1 --port 16379 --save "" --appendonly no --daemonize yes
redis-cli -p 16379 ACL SETUSER reader on +get '~marker' >/dev/null
observe
./counterfoil-demo --db state show dogfood-redis C0 read disposable
./counterfoil-demo --db state show dogfood-redis C0 read disposable | python3 -c '
import json,sys
result=json.load(sys.stdin)
assert result["gates"]["policy"]["sources"]["redis"] == "wrong-instance", result
'
verify unresolved AuthorityObservationUnresolved

# Keep the last sample and simulate a stopped writer without waiting two minutes.
sed -E 's/^(authority_reconciler_assessment_generated_timestamp_seconds) .*/\1 1/' \
    text/authority.prom > text/stale
mv text/stale text/authority.prom
verify unresolved AuthorityProjectionStale
rm text/authority.prom
verify absent AuthorityProjectionMissing
kill "$exporter_pid"
verify absent AuthorityProjectionTargetDown
