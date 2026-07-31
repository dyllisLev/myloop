from __future__ import annotations

import io
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from myloop.cli import main
from myloop.storage import WorkspaceStore
from tests.helpers import RepositoryFixture
from tests.helpers import PROJECT_ROOT


class CliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = RepositoryFixture()

    def tearDown(self) -> None:
        self.repo.close()

    def invoke(self, *arguments: str) -> tuple[int, dict]:
        output = io.StringIO()
        with redirect_stdout(output):
            code = main(["--root", str(self.repo.root), *arguments, "--json"])
        return code, json.loads(output.getvalue())

    def test_task_create_status_pause_resume_and_cancel_commands(self) -> None:
        request = self.repo.root / "request.md"
        request.write_text("Create one deterministic behavior.", encoding="utf-8")
        code, created = self.invoke(
            "task",
            "create",
            "--request",
            str(request),
            "--task-id",
            "task-cli",
        )
        self.assertEqual(code, 0)
        self.assertEqual(created["status"], "BASELINE_READY")
        _, status = self.invoke("task", "status", "--task-id", "task-cli")
        self.assertEqual(status["task_baseline_digest"], created["task_baseline_digest"])
        _, paused = self.invoke("task", "pause", "--task-id", "task-cli")
        self.assertEqual(paused["status"], "PAUSED")
        _, resumed = self.invoke("task", "resume", "--task-id", "task-cli")
        self.assertEqual(resumed["status"], "BASELINE_READY")
        _, cancelled = self.invoke("task", "cancel", "--task-id", "task-cli")
        self.assertEqual(cancelled["status"], "CANCELLED")

    def test_goal_cli_tracks_current_goal_and_allows_detached_task(self) -> None:
        code, goal = self.invoke(
            "goal",
            "create",
            "--goal-id",
            "goal-cli",
            "--objective",
            "Coordinate several tasks.",
            "--token-budget",
            "200",
        )
        self.assertEqual(code, 0)
        self.assertEqual(goal["remaining_token_budget"], 200)

        request = self.repo.root / "request.md"
        request.write_text("Create one output.", encoding="utf-8")
        _, attached = self.invoke(
            "task",
            "create",
            "--request",
            str(request),
            "--task-id",
            "task-goal-cli",
            "--goal-id",
            "goal-cli",
        )
        _, detached = self.invoke(
            "task",
            "create",
            "--request",
            str(request),
            "--task-id",
            "task-no-goal-cli",
        )
        _, status = self.invoke("goal", "status")
        _, listed = self.invoke("goal", "list")

        self.assertEqual(attached["goal_id"], "goal-cli")
        self.assertIsNone(detached["goal_id"])
        self.assertEqual(status["task_ids"], ["task-goal-cli"])
        self.assertEqual(listed["current_goal_id"], "goal-cli")
        self.assertEqual(len(listed["goals"]), 1)

    def test_init_preserves_existing_agents_without_initializing_state(self) -> None:
        existing = self.repo.root / "AGENTS.md"
        existing.write_text("existing instructions\n", encoding="utf-8")
        code, initialized = self.invoke(
            "init", "--template", str(PROJECT_ROOT)
        )
        self.assertEqual(code, 0)
        self.assertEqual(initialized["status"], "preserved_existing")
        self.assertEqual(existing.read_text(encoding="utf-8"), "existing instructions\n")
        self.assertEqual(initialized["copied"], [])
        self.assertFalse(
            (self.repo.root / ".myloop/private/install-manifest.json").exists()
        )
        self.assertFalse(
            (self.repo.root / ".myloop/private/init-sessions").exists()
        )
        self.assertFalse((self.repo.root / "src").exists())

    def test_init_accepts_markdown_readme_section_evidence(self) -> None:
        (self.repo.root / "README.md").write_text(
            """# Example

## Purpose

Exercise a deterministic project initializer.

## Intended outcomes

- Create one evidence-linked AGENTS.md.

## Constraints

- Never execute discovered commands.

## Commands

- `python3 -m unittest`
""",
            encoding="utf-8",
        )

        code, initialized = self.invoke(
            "init", "--template", str(PROJECT_ROOT)
        )

        self.assertEqual(code, 0)
        self.assertEqual(initialized["status"], "initialized")
        self.assertEqual(
            {
                key: [(item["source"], item["line"]) for item in items]
                for key, items in initialized["evidence"].items()
            },
            {
                "purpose": [("README.md", 5)],
                "outcomes": [("README.md", 9)],
                "constraints": [("README.md", 13)],
                "commands": [("README.md", 17)],
            },
        )

    def test_init_json_resumes_only_after_answers(self) -> None:
        code, pending = self.invoke("init", "--template", str(PROJECT_ROOT))
        self.assertEqual(code, 2)
        self.assertEqual(pending["status"], "needs_input")
        self.assertFalse((self.repo.root / "AGENTS.md").exists())
        answers = self.repo.root / "answers.json"
        answers.write_text(
            json.dumps({
                "purpose": "exercise the harness",
                "outcomes": "one reliable command",
                "constraints": "no network",
                "commands": "python -m unittest",
            }),
            encoding="utf-8",
        )
        code, completed = self.invoke(
            "init", "--template", str(PROJECT_ROOT), "--resume",
            pending["session_id"], "--answers", str(answers),
        )
        self.assertEqual(code, 0)
        self.assertEqual(completed["status"], "initialized")
        self.assertIn("exercise the harness", (self.repo.root / "AGENTS.md").read_text(encoding="utf-8"))

    def test_init_cancel_keeps_project_state_without_agents(self) -> None:
        code, pending = self.invoke("init", "--template", str(PROJECT_ROOT))
        self.assertEqual(code, 2)
        code, cancelled = self.invoke("init", "--resume", pending["session_id"], "--cancel")
        self.assertEqual(code, 130)
        self.assertEqual(cancelled["status"], "cancelled")
        self.assertTrue((self.repo.root / ".myloop").is_dir())
        self.assertFalse((self.repo.root / "AGENTS.md").exists())

    def test_init_interactive_cancel_token_is_terminal(self) -> None:
        code, pending = self.invoke("init", "--template", str(PROJECT_ROOT))
        self.assertEqual(code, 2)

        output = io.StringIO()
        with (
            patch("myloop.cli.sys.stdin.isatty", return_value=True),
            patch("builtins.input", return_value=":cancel"),
            redirect_stdout(output),
        ):
            code = main([
                "--root", str(self.repo.root),
                "init", "--template", str(PROJECT_ROOT),
                "--resume", pending["session_id"],
            ])

        self.assertEqual(code, 130)
        session = WorkspaceStore.read_json(
            self.repo.root
            / ".myloop/private/init-sessions"
            / f"{pending['session_id']}.json"
        )
        self.assertEqual(session["status"], "cancelled")
        self.assertFalse((self.repo.root / "AGENTS.md").exists())
        code, rejected = self.invoke(
            "init", "--resume", pending["session_id"]
        )
        self.assertEqual(code, 1)
        self.assertEqual(rejected["error"], "validation_error")

    def test_upgrade_cli_plans_before_forced_legacy_replacement(self) -> None:
        workflow = self.repo.root / ".myloop/workflows/default.yaml"
        workflow.write_text('{"legacy": true}\n', encoding="utf-8")
        agents = self.repo.root / "AGENTS.md"
        agents.write_text("project-owned\n", encoding="utf-8")

        code, planned = self.invoke(
            "upgrade", "--template", str(PROJECT_ROOT)
        )

        self.assertEqual(code, 0)
        self.assertEqual(planned["status"], "planned")
        self.assertTrue(planned["requires_force"])
        self.assertEqual(workflow.read_text(encoding="utf-8"), '{"legacy": true}\n')

        code, blocked = self.invoke(
            "upgrade", "--template", str(PROJECT_ROOT), "--apply"
        )
        self.assertEqual(code, 2)
        self.assertEqual(blocked["status"], "conflicts")

        code, upgraded = self.invoke(
            "upgrade",
            "--template",
            str(PROJECT_ROOT),
            "--apply",
            "--force",
        )
        self.assertEqual(code, 0)
        self.assertEqual(upgraded["status"], "upgraded")
        self.assertEqual(agents.read_text(encoding="utf-8"), "project-owned\n")

    def test_audit_command_returns_task_events(self) -> None:
        request = self.repo.root / "request.md"
        request.write_text("Audit this task.", encoding="utf-8")
        self.invoke(
            "task",
            "create",
            "--request",
            str(request),
            "--task-id",
            "task-audit",
        )
        code, audit = self.invoke("audit", "--task-id", "task-audit")
        self.assertEqual(code, 0)
        self.assertGreaterEqual(audit["count"], 2)

    def test_workflow_profiles_are_listed_and_input_bytes_are_pinned(self) -> None:
        code, profiles = self.invoke("workflow", "list")
        self.assertEqual(code, 0)
        self.assertEqual(profiles["default_profile"], "full-delivery")
        self.assertIn("concept-design", profiles["profiles"])
        request = self.repo.root / "review-request.md"
        request.write_text("Review the attached target.", encoding="utf-8")
        target = self.repo.root / "target.md"
        target.write_bytes(b"exact review target\n")
        code, created = self.invoke(
            "task",
            "create",
            "--request",
            str(request),
            "--task-id",
            "task-import",
            "--workflow-profile",
            "review-existing",
            "--input",
            str(target),
        )
        self.assertEqual(code, 0)
        self.assertEqual(created["workflow_profile_id"], "review-existing")
        self.assertEqual(len(created["input_artifacts"]), 1)
        imported = WorkspaceStore(self.repo.root).load_artifact(
            "task-import", "input-1"
        )
        self.assertEqual(imported["content"]["source_name"], "target.md")
        self.assertTrue(imported["content"]["source_digest"].startswith("sha256:"))

    def test_paused_review_existing_resumes_and_freezes_review_criteria(self) -> None:
        request = self.repo.root / "review-request.md"
        request.write_text("Review the imported design.", encoding="utf-8")
        target = self.repo.root / "target.md"
        target.write_text("frozen design", encoding="utf-8")
        code, created = self.invoke(
            "task",
            "create",
            "--request",
            str(request),
            "--task-id",
            "task-review-resume",
            "--workflow-profile",
            "review-existing",
            "--input",
            str(target),
        )
        self.assertEqual(code, 0)
        self.assertEqual(created["status"], "DESIGN_READY")
        _, planned = self.invoke("next", "--task-id", "task-review-resume")
        self.assertEqual(planned["action"], "freeze_review_criteria")

        _, paused = self.invoke(
            "task", "pause", "--task-id", "task-review-resume"
        )
        self.assertEqual(paused["status"], "PAUSED")
        code, rejected = self.invoke(
            "criteria", "freeze-review", "--task-id", "task-review-resume"
        )
        self.assertEqual(code, 1)
        self.assertEqual(rejected["error"], "validation_error")
        self.assertIn(
            "cannot be frozen while the task is PAUSED", rejected["message"]
        )

        _, resumed = self.invoke(
            "task", "resume", "--task-id", "task-review-resume"
        )
        self.assertEqual(resumed["status"], "DESIGN_READY")
        code, criteria = self.invoke(
            "criteria", "freeze-review", "--task-id", "task-review-resume"
        )
        self.assertEqual(code, 0)
        self.assertEqual(
            criteria["artifact"]["artifact_type"], "ReviewCriteria"
        )
        _, planned = self.invoke("next", "--task-id", "task-review-resume")
        self.assertEqual(planned["action"], "start_review")

    def test_op_selects_subagent_tier_and_gets_native_launch_config(self) -> None:
        request = self.repo.root / "request.md"
        request.write_text("Implement one critical behavior.", encoding="utf-8")
        self.invoke(
            "task",
            "create",
            "--request",
            str(request),
            "--task-id",
            "task-model",
        )
        code, run = self.invoke(
            "run",
            "register",
            "--task-id",
            "task-model",
            "--run-id",
            "run-designer",
            "--role",
            "designer",
            "--profile-version",
            "designer-v1",
            "--isolation-group-id",
            "design",
            "--resolved-skill-set-digest",
            "sha256:" + "c" * 64,
            "--target-artifact-digest",
            "sha256:" + "d" * 64,
            "--model-tier",
            "1",
            "--escalation-reason",
            "complexity",
        )
        self.assertEqual(code, 0)
        self.assertEqual(run["model"], "gpt-5.6-sol")
        self.assertEqual(run["model_reasoning_effort"], "xhigh")
        _, launch = self.invoke(
            "run", "launch-config", "--run-id", "run-designer"
        )
        self.assertEqual(launch["model"], "gpt-5.6-sol")
        self.assertEqual(launch["reasoning_effort"], "xhigh")
        self.assertEqual(launch["fork_turns"], "none")

    def test_report_seal_delays_publication_until_both_groups_finish(self) -> None:
        request = self.repo.root / "request.md"
        request.write_text("Review one design.", encoding="utf-8")
        self.invoke(
            "task",
            "create",
            "--request",
            str(request),
            "--task-id",
            "task-seal",
        )
        target = "sha256:" + "d" * 64
        common = {
            "run_status": "completed",
            "target_artifact_digest": target,
            "criteria_coverage": ["C-1"],
            "findings": [],
            "recommendation": "pass",
        }
        reports = []
        for group in ("review-a", "review-b"):
            path = self.repo.root / f"{group}.json"
            path.write_text(
                json.dumps({"run_id": group, **common}), encoding="utf-8"
            )
            reports.append(path)
        base_args = (
            "artifact",
            "seal",
            "--task-id",
            "task-seal",
            "--artifact-type",
            "ReviewReport",
            "--version",
            "1",
            "--producer-kind",
            "agent",
            "--producer-role",
            "reviewer",
            "--target-artifact-digest",
            target,
            "--expected-group",
            "review-a",
            "--expected-group",
            "review-b",
        )
        _, first = self.invoke(
            *base_args,
            "--file",
            str(reports[0]),
            "--artifact-id",
            "review-report-a",
            "--producer-run-id",
            "review-a",
            "--isolation-group-id",
            "review-a",
        )
        self.assertEqual(first["visibility"], "private")
        store = WorkspaceStore(self.repo.root)
        self.assertFalse(
            store.artifact_path("task-seal", "review-report-a", 1).exists()
        )
        _, second = self.invoke(
            *base_args,
            "--file",
            str(reports[1]),
            "--artifact-id",
            "review-report-b",
            "--producer-run-id",
            "review-b",
            "--isolation-group-id",
            "review-b",
        )
        self.assertEqual(second["status"], "released")
        self.assertTrue(
            store.artifact_path("task-seal", "review-report-a", 1).exists()
        )
        self.assertTrue(
            store.artifact_path("task-seal", "review-report-b", 1).exists()
        )


if __name__ == "__main__":
    unittest.main()
