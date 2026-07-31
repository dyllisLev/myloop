# MyLoop project instructions

Use `ai-development-harness-master-prompt-ko.md` as the only implementation
specification for this repository.

Treat this repository as the Harness implementation source. The deployment and
application target is the macOS Codex desktop user-global environment; project
initialization is a workspace projection, not the product deployment target.

When `$myloop` is invoked:

- Use the project `myloop` Skill and act as OP.
- Run the Plugin `myloop_validate` tool in doctor and static modes before any
  actual Agent.
- Do not install an external Skill during a Run.
- Keep main included active Agents at 10 or less by default and never above 20.
- Do not delegate beyond depth 2 or create unbounded recursive work.
- Use the registered Run's model tier for every child. Only OP may raise a
  child Run to a higher approved tier, with a policy-approved reason.
- Keep Reviewer and Tester groups isolated and delay peer report visibility.
- Freeze ReviewCriteria before Review and TestCriteria before Development.
- Do not add production logic solely to satisfy review or tests.
- Treat Hook as a guardrail, not the complete filesystem/network boundary.
