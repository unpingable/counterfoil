# Contributing to Counterfoil

Discuss work in the [issue tracker](https://github.com/unpingable/counterfoil/issues).
Describe the operator workflow, the authority boundary, and what the evidence
can establish. Share synthetic fixtures and bounded observations. Keep
credentials, live host details, private ledger contents, and audit material
out of public reports.

Use Python 3.12 or later. From the repository root:

```sh
python3 -m unittest discover -s tests
python3 -m unittest discover -s experiments/authority-composition
python3 -m unittest discover -s experiments/postgres-session-retirement
```

Select native replays from the [research index](docs/research.md) as relevant.
Use disposable infrastructure and record which scope ran. For changes to the
CLI or packaging, install the wheel in a fresh environment and exercise the
documented command from outside the source tree. See the
[release procedure](docs/releases.md) for the build and artifact checks.

CI validates the core tests and a clean package installation. It runs with
read-only repository permissions and performs no deployment or publication.
