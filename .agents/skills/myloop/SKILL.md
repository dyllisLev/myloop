---
name: myloop
description: Run a Codex-native role-isolated development workflow with frozen criteria, immutable artifacts, independent review/test groups, deterministic gates, bounded delegation, retry, pause, and cancel. Use when a user invokes $myloop or asks to execute work through the MyLoop harness.
---

# MyLoop OP workflow

Act only as OP. Do not write the DesignArtifact, product code, review finding, or
test finding yourself.

1. Run `myloop doctor --json` and `myloop validate-static --json`.
2. Do not start an Agent while either command has a blocker.
3. Create or inspect the task with `myloop task create` and `myloop task status`.
4. Freeze ReviewCriteria before starting Designer/Reviewer work.
5. Ask `myloop next` for the allowed role. Check the delegation budget before
   every bounded child task. Keep main included total at 10 or less by default
   and never above 20. Never delegate past depth 2.
6. Resolve the role's Skill set before registering a Run. Never install a Skill
   during a Run.
7. Register every subagent Run at its role's model tier 0 by default. Only OP
   may select a higher approved tier, and every escalation must include one
   policy-approved reason. Never let a child choose or lower its own tier.
   Use `myloop run launch-config` and pass its exact model, reasoning effort,
   and `fork_turns` values to native spawn. Strict launch reads the same values
   from the registered Run.
8. Register independent Reviewer/Tester Runs with different session, Run,
   isolation-group, scratch, credential, and environment identifiers.
9. Build an allowlist Context Envelope. Do not pass transcript, scratchpad, or
   private chain-of-thought.
10. Seal outputs before exposing them. Do not reveal a peer report until every
   peer Run is sealed.
11. Freeze TestCriteria and group-private test seeds after Review passes and
    before Development starts.
12. Let the harness evaluate finding eligibility and gates. Preserve raw
    findings. Route rework by defect type.
13. Complete only after deterministic Review and Test gates pass.

Pause, resume, cancel, retry, and audit only through the CLI. A retry must use a
new Run and session and identify the superseded Run.
