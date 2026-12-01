# Authority composition and restoration

Two disposable Linux fixtures follow the [PostgreSQL specimen](../postgres-session-retirement/findings.md). They exercise the [composition question in issue #2](https://github.com/unpingable/authority-credential-lifecycle/issues/2) and the [restoration variants in the research notes](https://github.com/unpingable/authority-credential-lifecycle/issues/1#issuecomment-7328423555).

## Reproduce

Run from this directory as an unprivileged Linux user with CPython 3.12 and its SQLite module. The recorded run identifies the actual kernel and runtime. There are no network services or third-party packages.

```sh
python3 -B -m unittest -v
python3 -B composition.py
python3 -B restoration.py
```

Both scripts print redacted JSON and return nonzero when an expected result fails. A setup or probe exception invalidates the run. The fixtures use private temporary directories, random synthetic credentials, and disposable databases. Normal exit and Python exceptions remove the temporary state. The committed records contain generation labels, gate observations, and measured effects.

## What the fixtures measure

The named operation is committing one uniquely marked row to the fixture SQLite sink. In the composition experiment the upstream boundaries are an application bearer check and a Linux file read governed by discretionary access control. The downstream boundary is a SQLite trigger that rejects the insert when fenced. The controller issues the scoped fixture request and inspects the committed row through a separate connection. The verdict calculation receives a declared path set and the selected observations. It does not see the committed effect.

In the restoration experiment the file route is closed. The controller takes and restores copies of the consumer credential, bearer acceptance policy, and reconciler cache. The SQLite sink, issuer witness, settlement state, and scoped test grants remain outside that backup set. The authorized probe measures whether a held C0 or the restored consumer can commit the named effect. The independent issuer witness supplies current legitimacy for C0 in a single-generation, no-regrant fixture.

See the [findings](findings.md), [composition result](composition-result.json), and [restoration result](restoration-result.json).
