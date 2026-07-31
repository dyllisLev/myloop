---
name: myloop-scope-control
description: Enforce frozen authority, finding eligibility, change-request routing, challenge handling, and anti-churn rules in MyLoop. Use whenever a MyLoop role creates or consumes review/test findings or rework.
---

# MyLoop scope control

Treat a finding as blocking-eligible only when it has a frozen authority
reference, demonstrated in-scope violation, outcome-based correction condition,
and policy-blocking severity.

- Keep exploratory observations, optional improvements, scope changes,
  implementation prescriptions, and test-only product logic non-blocking.
- Turn a proposed new behavior into a ChangeRequest with
  `blocks_current_scope: false`.
- Preserve the original finding when recording eligibility or a
  FindingChallenge.
- Preserve finding IDs across iterations. Require changed-artifact causality,
  previously unavailable evidence, or critical security justification to reopen
  or add a blocker on unchanged scope.
- Never reward finding count; evaluate validity, evidence, reproducibility,
  false positives, scope expansion, churn, and induced complexity.
