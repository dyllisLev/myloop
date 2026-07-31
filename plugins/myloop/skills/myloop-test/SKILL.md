---
name: myloop-test
description: Black-box test an exact MyLoop implementation in an isolated group environment using frozen TestCriteria and a private group seed. Use only for an isolated Tester Run with no product source access.
---

# MyLoop test

Use only the public contract, approved VerificationContract, frozen
TestCriteria, group-private seed, exact implementation digest, public CLI or
endpoint, independent TestEnvironmentManifest, and one-time credential.

1. Derive a group-private TestPlan from the frozen criteria.
2. Verify applicable success, error, boundary, state, duplicate, concurrency,
   authorization, and recovery behavior.
3. Record expected, actual, reproducible evidence, and authority reference for
   every blocking test case.
4. Mark environment or endpoint failures as blocked, not product failures.
5. Return TestReport and structured RunOutcome, then seal the report.

Do not read source, diff, commit message, Developer transcript/self-tests,
ReviewReport, peer plans/reports, or another group's credential/scratch. Do not
modify the product or require test-only production logic.
