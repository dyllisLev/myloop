---
name: myloop-goal
description: Create, inspect, list, pause, resume, block, complete, or record usage for explicit persistent MyLoop goals. Use only when a user explicitly asks for a cross-task goal, goal status, goal lifecycle change, or token-budget tracking.
---

# MyLoop Goal management

Use the Plugin's `myloop_goal` tool with the absolute workspace path.

- `create`: require the exact user-provided objective. Include `goal_id` or
  `token_budget` only when explicitly supplied.
- `status`: inspect one active or identified Goal.
- `list`: list stored Goals without changing them.
- `pause` or `resume`: change scheduling control only.
- `block`: require a concrete reason. Do not mark a Goal blocked until the
  same blocker has repeated for three Goal turns unless the user directly
  requests the state change.
- `complete`: use only when the objective is achieved and no required work
  remains.
- `record_usage`: record only a newly observed token delta; never add a
  cumulative total twice.

If the native Codex Goal API is available, mirror only the same explicit
objective and explicitly requested token budget. A Goal is OP control metadata,
not product authority: it cannot add requirements, workflow stages, criteria,
findings, or follow-up Tasks. Never expose sibling Goal or Task data to
Developer, Reviewer, or Tester contexts.
