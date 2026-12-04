# Getting started

Counterfoil runs on Linux with Python 3.12 or newer. The local ledger and CLI
have no third-party runtime dependencies. PostgreSQL and Redis workers use
optional client packages.

## Install the published alpha

This guide installs [0.1.0a3](https://github.com/unpingable/counterfoil/releases/tag/v0.1.0a3).
Run this in a fresh directory:

```sh
version=0.1.0a3
base="https://github.com/unpingable/counterfoil/releases/download/v$version"
wheel="counterfoil-$version-py3-none-any.whl"
curl -fsSLO "$base/$wheel"
curl -fsSLO "$base/SHA256SUMS"
sha256sum --ignore-missing -c SHA256SUMS
python3 -m venv .venv
.venv/bin/python -m pip install "./$wheel"
.venv/bin/counterfoil --help
```

The [alpha 1](https://github.com/unpingable/counterfoil/releases/tag/v0.1.0a1)
and [alpha 2](https://github.com/unpingable/counterfoil/releases/tag/v0.1.0a2)
releases remain available. See [naming and compatibility](naming.md) if you
have scripts from either release.

## Try the development checkout

```sh
git clone https://github.com/unpingable/counterfoil.git
cd counterfoil
python3 -m venv .venv
.venv/bin/python -m pip install .
STATE=$(mktemp -d)/ledger.db
.venv/bin/counterfoil --db "$STATE" register examples/first-run-grant.json
.venv/bin/counterfoil --db "$STATE" impact demo-db/C0 --format text
.venv/bin/counterfoil --db "$STATE" retirement demo-db/C0 --start --format text
```

The example declares one database path with no configured worker. Expect
partial discovery and an unresolved gate. It writes only to the temporary
ledger. To see a real before-and-after result, run the isolated
[Redis rotation demonstration](../experiments/redis-lifecycle/README.md).

## Use your own test infrastructure

1. Pick one grant generation and one operation to follow. Write a
   [declaration](configuration.md#build-a-declaration) that identifies the
   target instance, possible paths, and known coverage.
2. Install the backend clients with
   `.venv/bin/python -m pip install '.[workers]'` from development source.
   Configure a [worker identity and command](configuration.md#configure-worker-commands)
   that can inspect the target. Give it only the observation permissions it needs.
3. [Collect and inspect evidence](operator.md#observe-and-inspect-a-declaration).
   Use [deployment and monitoring](deployment.md) once the first observation
   is producing the intended results.
