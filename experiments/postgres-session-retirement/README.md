# PostgreSQL session retirement after password rotation

This [first specimen](https://github.com/unpingable/authority-credential-lifecycle/issues/1) tests what can be concluded about one tracked PostgreSQL session after Vault changes the password used to establish it. The [research charter](../../README.md) covers the broader authority lifecycle.

## Run

Use an unprivileged Linux account with CPython 3.12, PostgreSQL **16.15** server binaries and their matching support files, and Vault **1.21.4**. Use a disposable host or trusted local development environment. The driver launches PostgreSQL and a Vault development server on ephemeral IPv4 loopback ports with random fixture credentials. It uses fresh temporary data directories and never needs credentials for an existing service.

From this directory, create a virtual environment and install the pinned client dependency:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install 'psycopg[binary]==3.2.13'
```

With `PG_BIN` set to the directory containing the PostgreSQL binaries and `VAULT_BIN` set to the Vault executable, run:

```sh
.venv/bin/python -B experiment.py --pg-bin "$PG_BIN" --vault "$VAULT_BIN" > result.json
```

For an extracted PostgreSQL distribution, pass `--pg-share-dir` with the directory containing `postgres.bki` if `initdb` cannot discover its support files. The matching shared libraries must be on the loader path. Reported versions identify the actual run.

The command exits zero if the scoped predictions hold. Nonzero results emitted as JSON distinguish failed predictions and inconclusive apparatus or control failures. The driver closes clients, stops the child services and removes its temporary state on normal exit, handled errors, and ordinary user interruption. An uncatchable kill or host failure can leave residue. Identify the exact child processes and their `authority-session-*` temporary directory before retiring those objects.

Run the inference and classification tests with `python3 -B -m unittest -v`. See [findings](findings.md) and the [retained result](result-2026-12-01.json).

## Observation model

| Observation | What it establishes at the sampled checkpoint |
|---|---|
| Vault completed rotation | Vault completed the configured password change workflow. |
| Old password explicitly rejected and new password accepted | The sampled password-authentication path at that server rejected a new connection with the old credential. |
| Tracked backend present and the same connection reads the fixture row | The tracked pre-rotation session exercised the measured authority. |
| Fresh, identity-matched backend check finds the tracked backend absent | That backend has closed within the fixture. |
| Session observation unavailable, incomplete, or contradictory | The session verdict is unresolved. |

The identity joins the fixture-assigned credential generation to the server instance, database, role, backend PID and backend start time. The retained-connection query observes exercise. A separate PostgreSQL admin connection observes backend presence. A presence row by itself does not establish exercise. The harness supplies controlled provenance, since PostgreSQL does not report the password generation on a session. The restricted view receives only rotation and new-login observations. The controlled omission models missing evidence without turning it into a backend absence observation.
