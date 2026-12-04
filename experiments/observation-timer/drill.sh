#!/bin/bash
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1
source_dir=$(CDPATH='' cd -- "$(dirname -- "$0")/../.." && pwd)
work=$(mktemp -d)
unit=authority-timer-drill-${work##*.}
cleanup() {
    systemctl --user stop "$unit.timer" "$unit.service" 2>/dev/null || true
    rm -f -- "$work"/{counterfoil-demo,config.json,grant.json,ledger,ledger.lock}
    if [[ -d "$work/text" ]]; then
        rm -f -- "$work/text/authority.prom"
        rmdir -- "$work/text"
    fi
    rmdir -- "$work"
}
trap cleanup EXIT
export PYTHONPATH="$source_dir"
mkdir "$work/text"
cat > "$work/counterfoil-demo" <<'SH'
#!/bin/sh
exec python3 -m counterfoil.cli "$@"
SH
chmod 0700 "$work/counterfoil-demo"
printf '{"sources":{}}\n' > "$work/config.json"
cat > "$work/grant.json" <<'JSON'
{"grant":"timer-fixture","generation":"C0","operation":"read","scope":"disposable","subject":"fixture","intended":"active","paths":[["observe"]],"coverage":{"complete":true,"envelope":"timer fixture"},"gates":{"observe":{"instance":"fixture","sources":["missing"],"max_age":30}}}
JSON
"$work/counterfoil-demo" --db "$work/ledger" register "$work/grant.json"
systemd-run --user --unit="$unit" --on-active=1s --on-unit-inactive=2s \
    --timer-property=AccuracySec=100ms --property=Type=oneshot \
    --setenv="PYTHONPATH=$source_dir" --setenv=PYTHONDONTWRITEBYTECODE=1 \
    "$source_dir/deploy/authority-observe" "$work/counterfoil-demo" "$work/ledger" "$work/config.json" "$work/text"
python3 - "$work/text/authority.prom" <<'PYTHON'
from pathlib import Path
import sys
import time
path = Path(sys.argv[1])
deadline = time.monotonic() + 20
first = None
while time.monotonic() < deadline:
    if path.exists():
        text = path.read_text()
        assert 'state="unresolved"} 1' in text
        stamp = next(float(line.split()[-1]) for line in text.splitlines() if
                     line.startswith("authority_reconciler_assessment_generated_timestamp_seconds "))
        if first is None:
            first = stamp
        elif stamp > first:
            print(f"timer projected twice: {first}, {stamp}", flush=True)
            break
    time.sleep(.2)
else:
    raise SystemExit("the user timer did not project twice")
PYTHON
systemctl --user stop "$unit.timer"
# An idle transient oneshot can already have been unloaded.
systemctl --user stop "$unit.service" 2>/dev/null || true
if systemctl --user is-active --quiet "$unit.timer" "$unit.service"; then
    exit 1
fi
