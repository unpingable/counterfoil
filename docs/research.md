# Research and replay evidence

- [Original research brief](research-brief.md)
- [Implementation findings and evidence boundaries](implementation-findings.md)
- [Scope and source provenance](provenance.md)
- [PostgreSQL session retirement after Vault rotation](../experiments/postgres-session-retirement/README.md)
- [Authority composition and restoration](../experiments/authority-composition/README.md)
- [Native PostgreSQL enforcement and recovery](../experiments/postgresql-recovery/README.md)
- [Native PostgreSQL rotation and impact discovery](../experiments/postgresql-lifecycle/README.md)
- [Redis retirement demonstration](../experiments/redis-lifecycle/README.md)
- [Cross-host observation and timeout](../experiments/cross-host-observation/README.md)
- [Cross-host correction recovery](../experiments/cross-host-recovery/README.md)
- [Metrics and alert delivery](../experiments/observation-projection/README.md)
- [systemd timer rehearsal](../experiments/observation-timer/README.md)

## Combined Vault, PostgreSQL, and Redis lab

To reproduce the pinned test deployment, obtain the Vault 1.21.4 executable for your architecture and verify it against its signed distributor checksums. Then use the Dockerfile and isolated launcher:

```sh
docker build -t authority-reconciler-lab:local -f deploy/lab.Dockerfile deploy
deploy/run-lab.sh authority-reconciler-lab:local /absolute/path/to/vault > result.json
```

The container has no external network and receives two read-only mounts. Its root controller creates synthetic fixture identities inside the container. Vault, PostgreSQL, Redis, observer, probe, corrector, and issuer workers use distinct configured UIDs by class. The container exits and is removed after the run. The lab image remains until its owner removes that exact tag. PostgreSQL 16.15 and Redis 7.0.15 packages must be available to the image build. The lab driver is the complete executable configuration for the tested workflow.
