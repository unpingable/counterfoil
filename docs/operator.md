# Operator workflows

Start with [installation and a first observation](getting-started.md). See
[configuration](configuration.md) for backend bindings and privileges,
[deployment](deployment.md) for observation and alerts, and
[corrective operations](correction.md) for independently authorized changes.

## Observe and inspect a declaration

Examples use `STATE` for a private SQLite file and `OBS` for the observation
configuration. Start with an observation-only worker.

```sh
counterfoil --db "$STATE" register grant.json
counterfoil --db "$STATE" --config "$OBS" observe billing-read C0 read-invoice-marker billing-test
counterfoil --db "$STATE" show billing-read C0 read-invoice-marker billing-test
counterfoil --db "$STATE" history billing-read C0 read-invoice-marker billing-test
```

Add `--probe` to `observe` or `run` only where a separately delegated credential
and the configured test envelope authorize the active probe. Keep issuance
and rotation in the issuer's native workflow.

## Inspect declared impact

Run `counterfoil --db "$STATE" impact billing-db/C0` to get the versioned
JSON report. Add `--format text` for an operator summary with sampled witness
gates, unresolved links, and pending obligations. The command traverses reverse
dependency and derivation links from all registered operation/scope records for
the grant generation. For a traversable link, specify the target's exact
`grant`, `generation`, `operation`, and `scope` alongside its `relation`
(`depends-on` or `derived-from`). The report lists reachable declarations
once, including cycles, with scoped assessments, unresolved gates, and
obligations. Older links with only a grant name appear as unresolved when
relevant. Discovery coverage is partial because this command reads the local
inventory. Its output leaves retirement unestablished. Use `show` with an individual declaration's grant,
generation, operation, and scope for the source-level evidence behind the summary.

## Follow a retirement over time

Start the watch before rotation, after collecting a baseline:

```sh
counterfoil --db "$STATE" --config "$OBS" run
counterfoil --db "$STATE" retirement billing-db/C0 --start --format text
```

The same periodic `run` command updates each watched grant generation after all
declarations have been observed. Use the existing timer or `run --interval 30`.
Enable probes only where their credential use is separately authorized. Inspect
the baseline, current result, and blockers with
`counterfoil --db "$STATE" retirement billing-db/C0 --format text`.
The default JSON includes the full before and after records. The ledger records
state changes and retains the original baseline across restart. A watch can
return to unresolved if its evidence becomes stale or a residual appears.
It issues no corrective action by itself.

## Observe PostgreSQL rotation and retirement

Use the [PostgreSQL inventory configuration](configuration.md#postgresql-inventory).

1. Before rotation, run observation and inspect impact. The inventory samples
   client sessions of that role in that database and direct member roles
   from the PostgreSQL catalog. It reports at most 100 of each. Member roles
   are cluster-scoped. The report names declaration dependents separately.
2. Rotate through your existing credential issuer. Use the existing Vault
   audit source for rotation timestamps where available. Run observation
   again. An independent, explicitly enabled old-password probe can establish
   sampled login rejection. Sessions that predate the observed rotation are
   possible residual exposures. PostgreSQL does not identify the credential
   generation used by an established session.
3. Reconcile work still using the old authority. Review unassigned sessions
   and direct memberships with their owners. Use a separately authorized
   workflow to drain sessions or change memberships. Add a pending obligation
   with `obligation` when resolution requires investigation or independent
   settlement. Re-run observation and impact after the change.

```sh
counterfoil --db "$STATE" --config "$OBS" run
counterfoil --db "$STATE" impact billing-db/C0 --format text
```

Use `run --probe` only where the config and test envelope authorize an active
credential probe. `run` records inventory and observations in the ledger.
During retirement, the report can show sampled closure within the declared
scope when root intent is retired, declared paths are sampled closed, the
configured inventory is fresh and empty, and the report has no unresolved
links or pending obligations. Closure and inventory are sampled separately.
The result establishes neither simultaneous nor continuing retirement.
Discovery coverage remains partial. A truncated
or unavailable inventory cannot support that conclusion. The scope excludes
undeclared roles, other databases, application dependency graphs and unknown
credential copies. Use `history` to inspect the retained observations and
`show` for the gate evidence behind a result.

## Record a residual obligation

Use `obligation GRANT GENERATION OPERATION SCOPE NAME` to record a pending
obligation. The ledger preserves it across declaration revisions. Settlement
requires its own authorized workflow.

## Interpret composed assessments

A fresh gate sample describes a scoped read taken during one observation.
Freshness controls how long the sample stays eligible. It provides no guarantee
that the state persisted through another gate's observation. An effective verdict
of `exercisable` identifies a sampled open one-gate path. A `closed` verdict
identifies a sampled blocked common fence or one sampled blocker shared by every
path in a complete declaration. Read `witness_gate` and the matching observation
history for the scope of that determination.

When establishing the result requires combining independent samples,
`effective` is `unresolved` with basis `joint-validity-unestablished`.
A cycle records a source as unavailable when its command is absent or its probe
is disabled. This supersedes that source's earlier samples. Individual gate
results remain available. Conflicting reports from one source at its latest
sample timestamp make the gate unresolved until a newer sample supersedes them.
A path can show a sampled blocker
even when closure across all paths is unresolved. Worker-provided `valid_until` on an ordinary gate sample is a freshness cap.
