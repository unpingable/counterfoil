#!/bin/bash
set -euo pipefail
test -f /run/.containerenv
export DEBIAN_FRONTEND=noninteractive PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/src
apt-get update -qq
apt-get install -qq -y --no-install-recommends postgresql-16 python3-venv >/tmp/packages.log
python3 -m venv /tmp/fixture-venv
/tmp/fixture-venv/bin/pip --disable-pip-version-check install -q 'psycopg[binary]==3.2.13'
pg=/usr/lib/postgresql/16/bin
cluster=$(mktemp -d /tmp/counterfoil-pg.XXXXXX)
chown postgres:postgres "$cluster"
runuser -u postgres -- "$pg/initdb" -D "$cluster" --auth=trust --no-locale --encoding=UTF8 > /tmp/initdb.log
runuser -u postgres -- "$pg/pg_ctl" -D "$cluster" -l "$cluster/server.log" \
    -o '-h 127.0.0.1 -p 15439 -k /tmp' -w start
trap 'runuser -u postgres -- "$pg/pg_ctl" -D "$cluster" -m fast -w stop' EXIT
/tmp/fixture-venv/bin/python "${1:-/src/experiments/postgresql-recovery/drill.py}"
