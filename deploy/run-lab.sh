#!/bin/sh
set -eu

if [ "$#" != 2 ]; then
    echo 'usage: deploy/run-lab.sh LAB_IMAGE VAULT_EXECUTABLE' >&2
    exit 2
fi
root=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
vault=$(realpath "$2")
test -x "$vault"
docker run --rm --network none --init --cap-drop ALL \
    --cap-add CHOWN --cap-add DAC_OVERRIDE --cap-add SETUID --cap-add SETGID --cap-add KILL \
    --security-opt no-new-privileges --memory 1200m --shm-size 128m --pids-limit 180 \
    --mount "type=bind,source=$root,target=/src,readonly" \
    --mount "type=bind,source=$vault,target=/tool/vault,readonly" \
    "$1" sh -ec '
    for uid in 21001 21002 21003 21004 21005 21006 21007 21008; do
        printf "authority%s:x:%s:%s:Fixture identity:/tmp:/usr/sbin/nologin\n" "$uid" "$uid" "$uid" >> /etc/passwd
    done
    /opt/authority/bin/python /src/deploy/lab.py
    '
