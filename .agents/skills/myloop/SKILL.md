---
name: myloop
description: Run a Codex-native role-isolated workflow for concept design, implementation design, independent review, development, testing, or full delivery with immutable artifacts and bounded delegation. Use when a user invokes $myloop or asks to execute work through the MyLoop harness.
---

# MyLoop OP workflow

Act only as OP. Do not write the DesignArtifact, product code, review finding, or
test finding yourself.

1. Run `myloop doctor --json` and `myloop validate-static --json`.
2. If an initialized project is incompatible with the installed Harness, run
   `myloop upgrade --json` first. Apply a conflict-free plan with
   `myloop upgrade --apply`; use `--apply --force` only with explicit user
   approval after reporting the backup behavior. Re-run both validations after
   upgrading. Do not migrate an active Task to a new Workflow plan.
3. Do not start an Agent while either validation command has a blocker.
   Create a MyLoop Goal only when the user explicitly asks for a persistent
   Goal. If the native Codex Goal API is available, project the exact same
   objective and only an explicitly requested token budget into it. Never infer
   a Goal from an ordinary task request. Use native `get_goal` to inspect it;
   mark it complete only when the objective is actually achieved and no work
   remains. Mark it blocked only after the same blocker repeats for three Goal
   turns, unless the user directly controls the Goal state.
4. Determine the requested output and stopping point. List profiles with
   `myloop workflow list`; use the narrowest matching profile. Do not assume
   `full-delivery` merely because the request concerns software.
5. Create or inspect the task with `myloop task create --workflow-profile ...`
   and `myloop task status`. Link it with `--goal-id` only when the user
   explicitly places that Task in the Goal. Import every existing target with
   `--input` or `myloop artifact import`; never substitute the request summary
   for the target.
6. Freeze only the criteria required by the selected stages, before that stage.
7. Ask `myloop next` for the allowed role. Check the delegation budget before
   every bounded child task. Keep main included total at 10 or less by default
   and never above 20. Never delegate past depth 2.
8. Resolve the role's Skill set before registering a Run. Never install a Skill
   during a Run.
9. Register every subagent Run at its role's model tier 0 by default. Only OP
   may select a higher approved tier, and every escalation must include one
   policy-approved reason. Never let a child choose or lower its own tier.
   Use `myloop run launch-config` and pass its exact model, reasoning effort,
   and `fork_turns` values to native spawn. Strict launch reads the same values
   from the registered Run.
10. Register independent Reviewer/Tester Runs with different session, Run,
   isolation-group, scratch, credential, and environment identifiers.
11. Build an allowlist Context Envelope. Do not pass transcript, scratchpad, or
   private chain-of-thought.
12. Seal outputs before exposing them. Do not reveal a peer report until every
   peer Run is sealed.
13. If the selected profile includes Test, freeze TestCriteria and group-private
    test seeds before Development starts.
14. Let the harness evaluate finding eligibility and gates. Preserve raw
    findings. Route rework by defect type.
15. Complete when the selected profile's requested outputs are satisfied.
    Never continue into an unselected Development, Test, or delivery stage.

Treat roles as capabilities referenced by the workflow profile, not as fixed
positions in one universal pipeline. A registered specialist role may join a
profile without changing this OP procedure.

Goal metadata is OP-only control data, not product authority. Never place the
Goal objective, sibling Task list, or sibling Artifacts in a Developer,
Reviewer, or Tester Context Envelope. A Goal may pause or budget-limit new Runs,
but it may not add requirements, Workflow stages, criteria, findings, or
follow-up Tasks. Reviewer and Tester findings remain bounded by the current
Task's frozen authority and never trigger Goal-wide feature work.

When native token usage is available, record only the newly observed delta with
`myloop goal record-usage`; never add a cumulative total more than once.

Pause, resume, cancel, retry, and audit only through the CLI. A retry must use a
new Run and session and identify the superseded Run.
