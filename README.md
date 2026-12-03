# Counterfoil

Evidence-scoped authority reconciliation across heterogeneous infrastructure.

Counterfoil records intended authority and compares it with observations from
the systems that enforce it. It runs on conventional Linux and keeps a local
SQLite ledger of declarations, observations, action attempts, and residual
obligations. It can show which declared consumers depend on a grant generation
and where the evidence leaves retirement unresolved.

## Install

Install from a checkout using Python 3.12 or later.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install .
.venv/bin/counterfoil --help
.venv/bin/counterfoil-worker --help
```

Install `.[workers]` where PostgreSQL and Redis worker dependencies are needed.
The `authority` and `authority-worker` commands remain available as aliases.
See the [operator runbook](docs/operator.md) for declarations, worker transports,
systemd scheduling, metrics, alert rules, and corrective permissions.

## Current scope

- PostgreSQL session and login observations, Redis ACL and GET observations,
  Vault rotation audit observations, and independently maintained issuer assertions.
- Scoped assessments, history, declared dependency traversal, pending obligations,
  and observation-only Prometheus exports.
- An independently authorized PostgreSQL session-termination adapter. Accepted
  requests and independently observed effects have separate ledger entries.
  Recovery preserves uncertain dispatches without replaying them.

Individual observations can remain fresh across a transition. A single gate
can establish a scoped result. Joint conclusions require a coordinated capture,
and independent samples alone leave joint validity unresolved. Discovery is
partial, and the PostgreSQL native termination interface retains a PID reuse
window. See the [implementation findings](docs/implementation-findings.md)
and [original research brief](docs/research-brief.md) for demonstrated behavior,
negative controls, and experimental scope.

## Watch a rotation through retirement

Start a watch with `counterfoil --db "$STATE" retirement GRANT/GENERATION --start`
after an initial observation. Periodic observation tracks the current blockers
and retains the before-and-after evidence. [Run the five-minute Redis
demonstration](experiments/redis-lifecycle/README.md) to see a password rotation
reject new logins while an existing authenticated client still reads.

## Ecosystem

ABSD supplies native enforcement, authority provenance, effect accounting, and
obligation semantics. absd-utils supplies operator and developer interfaces to
those mechanisms. Counterfoil reconciles evidence across enforcement boundaries.
Constellation can collect and alert on Counterfoil assessments. Both ecosystems
are optional for operating Counterfoil on Linux.

Original Counterfoil source and documentation are licensed under
[Apache License 2.0](LICENSE). [Dependency and experiment provenance](docs/provenance.md)
records the terms that apply to separately obtained components.

## Development roadmap

Development happens in this repository. The open work covers
[operator diagnostics](https://github.com/unpingable/counterfoil/issues/1),
[sustained observation and Constellation integration](https://github.com/unpingable/counterfoil/issues/2),
[temporal evidence](https://github.com/unpingable/counterfoil/issues/3),
[distributed failure and recovery](https://github.com/unpingable/counterfoil/issues/4),
and [lifecycle expansion](https://github.com/unpingable/counterfoil/issues/5).
