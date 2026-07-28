from __future__ import annotations

import unittest
from pathlib import Path

from myloop.adapters import execute_codex_plan, prepare_strict_launch
from myloop.errors import PreflightError
from myloop.hooks import handle
from myloop.models import Role
from myloop.runs import RunService
from myloop.storage import WorkspaceStore
from tests.helpers import PROJECT_ROOT, RepositoryFixture, run_fixture


class HookAndAdapterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = RepositoryFixture()
        self.task = self.repo.task()
        self.store = WorkspaceStore(self.repo.root)

    def tearDown(self) -> None:
        self.repo.close()

    def _register(self, run_id: str, role: Role) -> None:
        run = run_fixture(run_id=run_id, role=role, group=f"{role.value}-a")
        RunService(self.repo.root).register(run, task_id=self.task["task_id"])
        document = self.store.load_run(run_id)
        document["turn_id"] = f"turn-{run_id}"
        document["status"] = "RUNNING"
        document["effective_permission"] = {
            "allowed_tools": ["apply_patch", "Bash"]
        }
        self.store.save_run(document)

    def test_pre_tool_hook_denies_reviewer_write(self) -> None:
        self._register("reviewer-run", Role.REVIEWER)
        result = handle(
            {
                "cwd": str(self.repo.root),
                "hook_event_name": "PreToolUse",
                "turn_id": "turn-reviewer-run",
                "tool_name": "apply_patch",
                "tool_input": {"command": "*** Begin Patch"},
            }
        )
        self.assertEqual(
            result["hookSpecificOutput"]["permissionDecision"], "deny"
        )

    def test_pre_tool_hook_allows_registered_developer_write(self) -> None:
        self._register("developer-run", Role.DEVELOPER)
        result = handle(
            {
                "cwd": str(self.repo.root),
                "hook_event_name": "PreToolUse",
                "turn_id": "turn-developer-run",
                "tool_name": "apply_patch",
                "tool_input": {"command": "*** Begin Patch"},
            }
        )
        self.assertEqual(result, {})

    def test_strict_tester_plan_stages_artifact_without_source(self) -> None:
        artifact = self.store.load_artifact(self.task["task_id"], "task-baseline")
        artifact_path = self.store.artifact_path(
            self.task["task_id"], artifact["artifact"]["artifact_id"], 1
        )
        plan = prepare_strict_launch(
            root=self.repo.root,
            task_id=self.task["task_id"],
            run_id="test-run",
            role="tester",
            isolation_group_id="test-a",
            input_files=[artifact_path],
            output_schema=PROJECT_ROOT / ".myloop/schemas/artifacts.schema.json",
            prompt="Return a TestReport.",
        )
        self.assertFalse(plan.source_mounted)
        self.assertEqual(len(plan.staged_inputs), 1)
        self.assertNotIn(str(self.repo.root / "src"), " ".join(plan.command))

    def test_actual_codex_execution_is_blocked_when_doctor_fails(self) -> None:
        plan = prepare_strict_launch(
            root=self.repo.root,
            task_id=self.task["task_id"],
            run_id="review-run",
            role="reviewer",
            isolation_group_id="review-a",
            input_files=[],
            output_schema=PROJECT_ROOT / ".myloop/schemas/artifacts.schema.json",
            prompt="Return a ReviewReport.",
        )
        with self.assertRaises(PreflightError):
            execute_codex_plan(self.repo.root, plan)


if __name__ == "__main__":
    unittest.main()
