---
name: myloop-implement
description: Implement the smallest product change that satisfies an approved MyLoop DesignArtifact while respecting path ownership and hidden-test boundaries. Use only for a Developer Lead or bounded implementation worker Run.
---

# MyLoop implementation

Use only the approved design digest, public VerificationContract, eligible
ReworkRequest, assigned paths, repository, and build environment.

1. Confirm assigned file or module ownership before editing.
2. If workers run in parallel, give each disjoint paths or separate worktrees.
3. Implement the smallest compliant change.
4. Run build, lint, static analysis, and focused unit tests.
5. Have the Lead integrate worker output and create ImplementationManifest with
   exact source/build digests, changed files, requirement IDs, command summaries,
   and deviations.
6. Submit a separate FindingChallenge for an ineligible or disproportionate
   finding; never mutate the original finding.

Do not inspect private test data, add test-only production branches/hooks/APIs,
add unapproved behavior, or let a worker integrate or call the next role.
