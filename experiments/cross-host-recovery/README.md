# Cross-host correction recovery fixture

Run from the repository on the orchestrator host:

```sh
PYTHONPATH=. python3 experiments/cross-host-recovery/drill.py FIXTURE_HOST
```

The fixture host needs Python 3 and a pinned SSH host key. The script owns a
private temporary directory on each host. Its remote one-shot worker represents
an effect by removing a fixture file and stores acceptance in SQLite. The
orchestrator runs the actual Counterfoil dispatch, ledger recovery and verify
paths. After the worker confirms it committed the receipt and changed the
fixture, the drill cuts that SSH channel before the worker's delayed reply.
An independent SSH command checks the request identity in the receipt store.

The relay has an actual connection interruption. The drill then starts new
remote worker processes, rolls back the remote receipt, and restores the
synthetic target independently of the orchestrator ledger. Counterfoil
refuses another dispatch and leaves the effect unresolved while the target
exists. Once the independent fixture controller removes the target,
verification records absence and leaves causal attribution unestablished.

The fixture uses one operator SSH identity, separate processes, two hosts,
and separate ledger and receipt files. It does not exercise a physical network
partition, a native PostgreSQL corrective principal, two simultaneous writers,
shared rollback of both ledgers, or a production remediation path.
