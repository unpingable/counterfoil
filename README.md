# Counterfoil

**After I rotate or revoke a credential, what access remains?**

A PostgreSQL password rotation can stop new logins while existing sessions
keep querying. A Redis ACL password change can leave authenticated clients
connected. Counterfoil observes those systems, records what it finds in a
local SQLite ledger, and shows what still blocks retirement.

Use it to review the impact of retiring a credential before changing it,
follow a rotation until the scoped operation is closed, or hand off unresolved
sessions and obligations with their evidence. Counterfoil runs on Linux and
works with the credential issuer and enforcement systems already in use.

## See it in five minutes

[Run the disposable Redis demonstration](experiments/redis-lifecycle/README.md)
from a checkout of `main`. It rotates a synthetic password, verifies that a
fresh login fails while a retained client still reads, and observes what
changes when the client disconnects. The container publishes no ports.

This is output from the verified Redis fixture after the retained client
disconnects:

```text
Retirement: sampled-closure-in-declared-scope (baseline: unestablished)

Before
  demo-redis/C0, read in fixture: exercisable, sessions observed: 1, inventory sampled

Now
  demo-redis/C0, read in fixture: closed, sessions observed: 0, inventory sampled
```

While the client remained connected, the report kept retirement unresolved
despite the old credential's fresh-access probe being rejected.

## Install

[0.1.0a1 is the published alpha](https://github.com/unpingable/counterfoil/releases/tag/v0.1.0a1).
Install on Linux with Python 3.12 or newer:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install 'https://github.com/unpingable/counterfoil/releases/download/v0.1.0a1/counterfoil-0.1.0a1-py3-none-any.whl'
.venv/bin/counterfoil --help
```

The published wheel supports declarations, scoped observations, history,
declared impact analysis, and metrics. **`main` is the unpublished 0.1.0a2
candidate** and includes the retirement watch and expanded discovery in the
demo. See [getting started](docs/getting-started.md) for checksum verification,
development installation, and a backend-free first command.

## Operate Counterfoil

- [Observe, inspect impact, and follow retirement](docs/operator.md)
- [Configure declarations and backend workers](docs/configuration.md)
- [Deploy observation and monitoring](docs/deployment.md)
- [Configure independently authorized correction](docs/correction.md)

Discovery is partial. An observed password refusal does not establish that
an existing session ended. Fresh observations from different sources do
not establish simultaneous validity. See the [research and replay
index](docs/research.md) for the tested scope and limitations.

## Development

[Contribute](CONTRIBUTING.md) or pick up an [open issue](https://github.com/unpingable/counterfoil/issues).
The [changelog](CHANGELOG.md) separates published and candidate functionality.
See [release preparation](docs/releases.md) for build and artifact verification.
See [naming and compatibility](docs/naming.md) for existing invocations.

Counterfoil is independently installable. ABSD and absd-utils provide native
enforcement and utility interfaces. Constellation can consume Counterfoil's
metrics and assessments. These integrations are optional.

Original source and documentation are licensed under
[Apache License 2.0](LICENSE). See [provenance](docs/provenance.md) for
separately obtained components.
