---
name: myloop-design
description: Produce a traceable MyLoop DesignArtifact and VerificationContract from a frozen TaskBaseline without editing product code. Use only for a Designer Run selected by the MyLoop workflow.
---

# MyLoop design

Use only the TaskBaseline, frozen ReviewCriteria, allowed repository reads,
fixed references, policy, and eligible ReworkRequest in the Context Envelope.

1. Map every requirement ID to design decisions and verification contract items.
2. Select the smallest compliant design and identify any necessary complexity.
3. Define interfaces, errors, states, concurrency, idempotency, security
   boundaries, deployment, rollback, observability, and verification outcomes
   only when applicable to the frozen scope.
4. Record reference provenance and licenses.
5. If bounded-grill is requested, ask only the policy-limited number of
   questions and do not create Agents automatically.
6. Return DesignArtifact, VerificationContract, ReferenceManifest, and a
   structured RunOutcome.

Do not edit product code, approve your own design, infer a private TestPlanSeed,
or add speculative abstractions.
