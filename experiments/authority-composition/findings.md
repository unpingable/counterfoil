# Findings

## Composition

One evidence rule evaluated all three closure conditions. An operation is exercisable when every gate on at least one complete path is known open. It is closed when every declared path has at least one known closed gate. Otherwise it is unresolved. The rule assumes the path inventory is complete for the named operation and the observations apply to the same checkpoint.

| Operation topology | Closure condition | Observed result |
|---|---|---|
| Either upstream route reaches the sink | Both upstream routes are blocked, or the shared sink is fenced. | Blocking the bearer route and hiding file evidence gave the same unresolved verdict in two histories. The row committed only when the hidden file gate was open. |
| Both upstream checks are required before the sink | Either upstream gate blocks the chain, or the sink is fenced. | With the same bearer denial and hidden file evidence, neither history committed a row. The verdict was closed. A separate control showed a file denial could also block execution. |
| Every route passes through the shared sink | A confirmed downstream fence blocks every route. | Both upstream gates were open in the controller's view but withheld from the evaluator. The SQLite trigger denied the insert in both topologies and no row appeared. |

The live-path controls committed a row for each topology. A direct check of the bearer decision, file read, and SQLite fence gives sufficient facts in this fixture when the operator also knows the route topology. The composed result depends on how those facts constrain a single effect. The same partial observations gave different answers across topologies, and one downstream observation sufficed only because every declared path crossed that boundary.

## Restoration and resurrection

After retiring C0 at the issuer and replacing it with C1 locally, the controller verified that C0 could no longer commit. It then restored real fixture files.

| Restored state | Restored consumer commits | Separately held C0 commits | C0 verdict with current issuer witness |
|---|---|---|---|
| Consumer only | No | No | Invalid and contained |
| Enforcer only | No, it still presents C1 | Yes | Resurrected |
| Consumer, enforcer, and reconciler cache from one backup | Yes | Yes | Resurrected |
| Identical shared backup in a history where C0 stayed current | Yes | Yes | Legitimate and exercisable |

The two shared-restore histories had byte-identical restored files and equal canonical observations, including successful commits. The compared view excludes the issuer record, the controller's pre-restore trace, and the sink's historical journal of test markers. With those histories withheld, legitimacy remained unresolved in both. The surviving issuer record resolved them in opposite directions. A coherent policy, credential, and cache can therefore describe either current authority or authority that was retired outside their rollback domain.

The fixture also checked independent authority to observe, probe, contain, and settle. An observation grant could not invoke the active probe, and the probe grant could not fence the sink. After the authorized fence, the database rejected a new C0 effect and the pending obligation survived. Neither C0 nor the containment grant could settle it. A separate settlement grant reached the obligation without reopening the sink. This control demonstrates corrective reachability within the declared fixture. The grants are checked at fixture operation entry points inside one process. The witness is outside the selected file-copy rollback set and shares the same host. Host isolation, independently deployed issuers, and tamper-resistant storage remain untested.

## What carried over

The first specimen separated a login decision from a tracked session effect. Composition adds an explicit path inventory and a rule for deriving an operation-level verdict under partial evidence. That rule also established containment after restoration. Restoration required a separate current-legitimacy proposition scoped by the issuer and rollback set. A gate verdict alone cannot establish that proposition. Adapter implementations are local to these specimens, so the results say little about adapter cost or operational value at scale.

All cases run under serial phase barriers. Readings are withheld at the evaluator interface, and the fixture does not implement stale-report detection, a trust protocol, or concurrent recovery. The same unprivileged test process owns the files and database. The mediation claim covers the fixture operation entry point and excludes arbitrary filesystem or SQL access. A direct writer outside that entry point, an undiscovered route, or a fence report from the wrong instance would invalidate a closure inference. The fence governs future fixture inserts. Committed effects and settlement obligations have separate lifetimes. The issue owner decides whether these findings warrant a stronger runtime experiment.
