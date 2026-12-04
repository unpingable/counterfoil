# Changelog

## 0.1.0a3 — naming cleanup

- Move the internal Python package to `counterfoil`.
- Install only the `counterfoil` and `counterfoil-worker` commands.
- Keep deployed service names and metrics stable. See
  [the migration notes](docs/naming.md).

## 0.1.0a2 — published prerelease

- Follow a retirement from a recorded baseline through periodic observation.
  Reports distinguish remaining exposure, unavailable evidence, and sampled
  closure within the declared scope.
- Discover Redis connections and PostgreSQL direct and indirect memberships,
  inherited access, and database-local role dependencies.
- Record scoped Vault lease renew and revoke audit responses as historical
  metadata. A live lease replay remains outstanding for these additions.
- Consume coordinated captures, including the native PostgreSQL policy-row
  producer. Hold correction when independent recovery admission is missing.
- Add human-readable impact, a disposable Redis walkthrough, and a short
  first-run guide.

[Release artifacts and checksums](https://github.com/unpingable/counterfoil/releases/tag/v0.1.0a2).
Redis and PostgreSQL replays and the qualified limits are recorded in the
[implementation findings](docs/implementation-findings.md).

## 0.1.0a1 — published prerelease

- Installable CLI and worker, SQLite authority ledger, scoped assessment and
  history, and declared dependency traversal.
- PostgreSQL and Redis observations, Vault rotation audit samples, and
  independent issuer witnesses.
- Guarded PostgreSQL corrective action, uncertainty-preserving recovery, and
  an observation timer and metrics projection.

[Release artifacts and checksums](https://github.com/unpingable/counterfoil/releases/tag/v0.1.0a1)
