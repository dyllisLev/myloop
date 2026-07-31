---
name: myloop-init
description: Initialize, bind, upgrade, repair, or validate a workspace with the MyLoop Plugin. Use when a user asks to set up MyLoop in a repository, check whether it is ready, update projected MyLoop files, or resolve an initialization session.
---

# MyLoop workspace setup

Operate only on the absolute workspace path selected by the user.

1. For a new workspace, call `myloop_initialize`.
2. If initialization returns `needs_input`, first perform bounded, read-only
   analysis of existing project-owned code, configuration, and documentation;
   do not execute discovered commands or make network calls, follow symlinks,
   or inspect `.git`, `.myloop`, `.agents`, `.codex`, `node_modules`, `vendor`,
   `build`, `dist`, or `__pycache__`. Use its evidence to fill supported facts,
   then ask only for unresolved reported categories. Resume with the returned
   `session_id` and an `answers` object containing `purpose`, `outcomes`,
   `constraints`, and `commands`.
3. To cancel a pending session, call `myloop_initialize` with its
   `session_id` and `cancel=true`.
4. After initialization, call `myloop_validate` with `mode=static` and then
   `mode=doctor`. Report every blocker and do not start a MyLoop Run while a
   blocker remains.
5. For an existing workspace, call `myloop_upgrade` with `apply=false` first.
   Apply only a conflict-free plan. Use `force=true` only after the user
   explicitly approves replacement and has been told where backups are stored.
6. Re-run both validations after an applied upgrade.

Do not require a source checkout, global `myloop` executable, template path, or
Skill symlink. Do not add project Hooks or Custom Agents to global Codex
configuration.
