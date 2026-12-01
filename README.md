# Research: Authority-Aware Credential Lifecycle Management

**Classification:** Applied research / cross-project exploration  
**Related projects:** ABSD, Constellation  
**Initial target:** Conventional Linux infrastructure

## Motivation

Contemporary secrets management systems provide mechanisms for storing, distributing, issuing, and rotating credentials. However, the lifecycle of a credential and the lifecycle of the authority it represents are not necessarily equivalent.

A credential may be deleted from its authoritative storage location while remaining usable elsewhere. Rotation may complete successfully from the perspective of a secrets manager while previously established sessions remain active. Dependencies may exist that are neither represented nor discoverable through the secrets management system.

These conditions frequently turn credential rotation and revocation into exercises in organizational coordination rather than mechanically verifiable operations.

The research question is:

**Can authority lifecycle semantics developed within ABSD be applied to conventional distributed infrastructure to make credential dependencies, revocation, and residual authority explicitly observable and actionable?**

## Architectural hypothesis

Treat credentials as representations of authority rather than as the primary objects being managed.

A separate authority-management layer could operate above existing credential storage and issuance mechanisms, recording:

- Authority provenance, issuer, subject, scope, and validity conditions.
- Credential generations and their associated authority.
- Declared and observed consumers.
- Derived grants and dependency relationships.
- Enforcement boundaries.
- Revocation requests and evidence of enforcement.
- Residual authority, including previously established sessions.
- Outstanding obligations that survive authority invalidation.
- Uncertainty arising from unavailable, stale, or incomplete observations.

Existing secrets managers would remain responsible for secret custody and, where applicable, issuance. The proposed layer would not ordinarily need access to secret material itself.

## Fundamental distinctions

The system must not conflate:

| Observed condition | Unsupported conclusion |
|---|---|
| Secret deleted | Authority extinguished |
| New credential issued | Previous credential invalidated |
| Consumer updated | Previous sessions terminated |
| Revocation requested | Revocation enforced |
| No observed consumers | No existing consumers |
| Consumer unreachable | Consumer no longer possesses authority |
| Authority revoked | Outstanding obligations discharged |
| Evidence unavailable | Relevant condition absent |

These distinctions must be represented in the system's state model, not merely documented as operational caveats.

The system must also permit revocation to be established through an authoritative enforcement boundary without requiring acknowledgments from every consumer, where the enforcement architecture genuinely permits that conclusion.

## Initial experiment

Construct a small, reproducible distributed environment consisting of:

- Two application services.
- A shared database.
- An existing secrets-management backend.
- An authority and dependency ledger.
- An independent experimental controller capable of observing ground truth.

Perform credential rotation under controlled conditions:

1. All consumers remain reachable and transition successfully.
2. One consumer becomes unreachable during rotation.
3. An existing authenticated session survives credential rotation.
4. An undeclared consumer retains the previous credential.
5. The previous credential is rejected, but residual session authority remains.
6. The relevant enforcement boundary becomes unavailable for verification.
7. Central enforcement conclusively invalidates the previous authority despite an unreachable consumer.

Evaluate both the conventional credential-management view and the proposed authority-management view.

The apparatus should include paired histories in which the management layer receives equivalent observations despite materially different underlying authority states.

The proposed system must preserve uncertainty in such cases rather than manufacture a determinate conclusion.

## Relationship to ABSD

This experiment provides an opportunity to evaluate ABSD-derived concepts outside the operating system itself:

- Non-amplification of authority.
- Explicit authority provenance.
- Assumption-indexed validity.
- Revocation and invalidation semantics.
- Residual authority.
- Obligation survival.
- Evidence-bounded recovery.

The prototype must not depend on an ABSD kernel, runtime, or completed ABSD release.

Successful results may inform ABSD's semantics, but the experiment must also remain capable of exposing limitations or incorrect assumptions in those semantics.

## Relationship to Constellation

Constellation provides a potential operational consumer and experimental environment.

Possible applications include:

- Credential dependency discovery.
- Rotation impact analysis.
- Revocation verification.
- Authority-state reconciliation following partitions and host recovery.
- Detection of stale or unresolved authority.
- Operational incident evidence.
- Auditable service retirement.

Constellation's existing operational abstractions may provide useful integration points, particularly where infrastructure health and authority validity diverge.

Integration should follow demonstrated utility rather than precede it.

## Non-goals

- Implementing another secrets vault.
- Replacing existing identity providers.
- Introducing a mandatory secrets distribution protocol.
- Building an enterprise IAM platform.
- Claiming complete dependency discovery without evidence.
- Claiming universal revocation guarantees across external systems.
- Making this work a dependency of either project's release cadence.

## Acceptance criteria

The initial research effort is successful if it produces:

- A minimal, independently runnable experimental apparatus.
- A documented authority-state model.
- Reproducible demonstrations of credential lifecycle and authority lifecycle divergence.
- Explicit representation of unresolved authority.
- At least one operationally meaningful conclusion that cannot be established from credential-management state alone.
- Negative results and documented limitations.
- A practical assessment of whether further implementation is justified.

## Deliverables

Publish the experimental apparatus, findings, and semantic model independently of ABSD and Constellation releases.

Defer productization, naming, backend proliferation, and deeper integration until the experiment demonstrates concrete value.

**The objective is not to build a better place to keep secrets. It is to determine what can actually be known about the authority those secrets represent.**

## Operational increment

See the [operator runbook](docs/operator.md) for the install, configuration and reconciliation workflow, and the [operational findings](docs/implementation-findings.md) for evidence and limitations.
