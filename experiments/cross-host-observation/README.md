# Cross-host observation drill

From the repository root on the orchestrator host, run
`PYTHONPATH=. python3 experiments/cross-host-observation/drill.py WORKER_HOST`.
Use a disposable fixture location on an approved worker host with Python 3.12,
SSH access and a pinned host key. The script stages the worker and synthetic
witness under a temporary directory owned by the SSH login and retires it
afterward. It creates a temporary ledger on the orchestrator host.

The worker reports a valid witness. The next remote command takes longer than
the orchestrator's transport timeout. The worker then reports a witness for a
different instance, followed by the expected instance again. The orchestrator
reopens its ledger for each cycle. The expected source traces are `open`,
`unavailable`, `wrong-instance`, and `open`.

The timeout is induced in the remote command. The drill uses the invoking SSH
principal for orchestration and worker startup. Its scope is cross-host
observation recovery. A network partition and independently authorized
corrective worker or receipt-store rollback require separate fixtures.
