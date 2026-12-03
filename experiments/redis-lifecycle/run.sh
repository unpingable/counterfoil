#!/bin/bash
set -euo pipefail
test -f /run/.containerenv
export DEBIAN_FRONTEND=noninteractive PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/src
apt-get update -qq
apt-get install -qq -y --no-install-recommends redis-server python3-venv >/tmp/packages.log
python3 -m venv /tmp/fixture-venv
/tmp/fixture-venv/bin/pip --disable-pip-version-check install -q 'redis==5.2.1'
redis-server --bind 127.0.0.1 --port 16379 --save '' --appendonly no --daemonize yes
/tmp/fixture-venv/bin/python /src/experiments/redis-lifecycle/drill.py
