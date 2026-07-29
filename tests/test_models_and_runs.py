from __future__ import annotations

import unittest

from myloop.errors import PermissionDenied, TransitionError, ValidationError
from myloop.models import (
    AgentProfileVersion,
    PermissionSet,
    Role,
    RoleDefinitionVersion,
    RunStatus,
    SkillVersion,
)
from myloop.runs import RunService
from myloop.storage import WorkspaceStore
from myloop.workflow import WorkflowService
from tests.helpers import RepositoryFixture, run_fixture


class ModelAndRunTests(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = RepositoryFixture()
        self.task = self.repo.task()
        self.store = WorkspaceStore(self.repo.root)

    def tearDown(self) -> None:
        self.repo.close()

    def test_role_profile_run_and_skill_are_distinct_objects(self) -> None:
        ceiling = PermissionSet(allowed_tools=frozenset({"Read"}))
        role = RoleDefinitionVersion(Role.REVIEWER, 1, ceiling)
        profile = AgentProfileVersion(
            "reviewer",
            1,
            role,
            "sha256:instructions",
            "sha256:prompt",
            "sha256:bindings",
            ceiling,
            1,
        )
        skill = SkillVersion("myloop-review", "1", "SKILL.md", "sha256:skill")
        run = run_fixture(run_id="run-review-a", role=Role.REVIEWER, group="review-a")
        self.assertNotEqual(type(role), type(profile))
        self.assertNotEqual(type(profile), type(run))
        self.assertNotEqual(type(run), type(skill))
        self.assertTrue(profile.identity_digest.startswith("sha256:"))

    def test_same_reviewer_profile_creates_two_independent_runs(self) -> None:
        service = RunService(self.repo.root)
        first = run_fixture(run_id="run-review-a", role=Role.REVIEWER, group="review-a")
        second = run_fixture(run_id="run-review-b", role=Role.REVIEWER, group="review-b")
        service.register(first, task_id=self.task["task_id"])
        service.register(second, task_id=self.task["task_id"])
        self.assertEqual(first.agent_profile_version, second.agent_profile_version)
        self.assertNotEqual(first.run_id, second.run_id)
        self.assertNotEqual(first.isolation_group_id, second.isolation_group_id)

    def test_run_pins_skill_digest_and_policy_version(self) -> None:
        run = run_fixture(run_id="run-pin", role=Role.DESIGNER, group="design")
        self.assertEqual(run.policy_version, 2)
        self.assertEqual(run.resolved_skill_set_digest, "sha256:" + "c" * 64)

    def test_active_agent_limit_includes_primary(self) -> None:
        for index in range(19):
            self.store.save_run(
                {"run_id": f"run-active-{index}", "status": "RUNNING"}, create=True
            )
        with self.assertRaises(ValidationError):
            RunService(self.repo.root).register(
                run_fixture(
                    run_id="run-over-limit", role=Role.DESIGNER, group="design"
                ),
                task_id=self.task["task_id"],
            )

    def test_delegation_depth_three_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            RunService(self.repo.root).register(
                run_fixture(
                    run_id="run-depth-3",
                    role=Role.REPOSITORY_EXPLORER,
                    group="design",
                    depth=3,
                ),
                task_id=self.task["task_id"],
            )

    def test_child_permission_cannot_expand_parent(self) -> None:
        parent = PermissionSet(
            allowed_tools=frozenset({"Read"}),
            readable_roots=frozenset({"/staged"}),
        )
        child = PermissionSet(
            allowed_tools=frozenset({"Read", "Write"}),
            readable_roots=frozenset({"/staged"}),
        )
        with self.assertRaises(PermissionDenied):
            child.assert_subset_of(parent)

    def test_completed_agents_are_closed_before_next_stage(self) -> None:
        self.store.save_run(
            {"run_id": "run-done", "status": "COMPLETED", "task_id": self.task["task_id"]},
            create=True,
        )
        task = self.store.load_task(self.task["task_id"])
        task["active_run_ids"] = ["run-done"]
        self.store.save_task(task)
        closed = RunService(self.repo.root).close_completed_before_stage(
            self.task["task_id"]
        )
        self.assertEqual(closed, ["run-done"])
        self.assertEqual(
            self.store.load_task(self.task["task_id"])["active_run_ids"], []
        )

    def test_retry_creates_new_run_and_supersedes_old(self) -> None:
        service = RunService(self.repo.root)
        original = run_fixture(
            run_id="run-old", role=Role.DESIGNER, group="design"
        )
        service.register(original, task_id=self.task["task_id"])
        service.update_status("run-old", RunStatus.BLOCKED)
        retried = service.retry("run-old", new_run_id="run-new")
        self.assertEqual(retried.supersedes_run_id, "run-old")
        self.assertEqual(retried.attempt, 2)
        self.assertEqual(self.store.load_run("run-old")["status"], "SUPERSEDED")

    def test_pause_stops_new_run_scheduling(self) -> None:
        WorkflowService(self.repo.root).pause(self.task["task_id"])
        with self.assertRaises(TransitionError):
            RunService(self.repo.root).register(
                run_fixture(run_id="run-paused", role=Role.DESIGNER, group="design"),
                task_id=self.task["task_id"],
            )

    def test_terminal_task_stops_new_run_scheduling(self) -> None:
        task = self.store.load_task(self.task["task_id"])
        task["status"] = "COMPLETED"
        self.store.save_task(task)

        with self.assertRaisesRegex(
            TransitionError, "not scheduling new Runs"
        ):
            RunService(self.repo.root).register(
                run_fixture(
                    run_id="run-after-complete",
                    role=Role.DESIGNER,
                    group="design",
                ),
                task_id=self.task["task_id"],
            )

    def test_cancel_propagates_to_active_child(self) -> None:
        service = RunService(self.repo.root)
        parent = run_fixture(
            run_id="run-parent", role=Role.DESIGNER, group="design"
        )
        service.register(parent, task_id=self.task["task_id"])
        child = run_fixture(
            run_id="run-child",
            role=Role.REPOSITORY_EXPLORER,
            group="design",
            parent="run-parent",
            depth=2,
        )
        service.register(child, task_id=self.task["task_id"])
        WorkflowService(self.repo.root).cancel(self.task["task_id"])
        self.assertEqual(self.store.load_run("run-child")["status"], "CANCEL_REQUESTED")


if __name__ == "__main__":
    unittest.main()
