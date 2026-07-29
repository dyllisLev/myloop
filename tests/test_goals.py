from __future__ import annotations

import json
import unittest

from myloop.criteria import CriteriaService
from myloop.errors import ConflictError, NotFoundError, ValidationError
from myloop.gates import evaluate_finding
from myloop.goals import GoalService
from myloop.isolation import build_context_envelope
from myloop.models import PermissionSet, Role
from myloop.runs import RunService
from myloop.storage import WorkspaceStore
from myloop.workflow import WorkflowService
from tests.helpers import RepositoryFixture, finding_fixture, run_fixture


class GoalTests(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = RepositoryFixture()
        self.goals = GoalService(self.repo.root)
        self.workflow = WorkflowService(self.repo.root)
        self.store = WorkspaceStore(self.repo.root)

    def tearDown(self) -> None:
        self.repo.close()

    def test_create_goal_exposes_codex_projection_and_budget(self) -> None:
        goal = self.goals.create(
            "Deliver the durable objective.",
            goal_id="goal-release",
            token_budget=100,
        )

        self.assertEqual(goal["status"], "ACTIVE")
        self.assertEqual(goal["token_usage"], 0)
        self.assertEqual(goal["remaining_token_budget"], 100)
        self.assertEqual(
            goal["native_projection"],
            {
                "provider": "codex",
                "objective": "Deliver the durable objective.",
                "token_budget": 100,
            },
        )
        self.assertIsInstance(goal["elapsed_seconds"], int)
        self.assertEqual(
            self.store.goal_path("goal-release").parent,
            (self.repo.root / ".myloop/private/goals").resolve(),
        )

    def test_only_one_unfinished_goal_can_exist(self) -> None:
        self.goals.create("First objective.", goal_id="goal-first")

        with self.assertRaisesRegex(ConflictError, "unfinished Goal"):
            self.goals.create("Second objective.", goal_id="goal-second")

    def test_tasks_join_a_goal_only_when_explicitly_linked(self) -> None:
        self.goals.create("Coordinate related work.", goal_id="goal-work")

        attached = self.workflow.create_task(
            "First task.", task_id="task-attached", goal_id="goal-work"
        )
        detached = self.workflow.create_task(
            "Independent task.", task_id="task-detached"
        )

        self.assertEqual(attached["goal_id"], "goal-work")
        self.assertIsNone(detached["goal_id"])
        self.assertEqual(
            self.goals.status("goal-work")["task_ids"], ["task-attached"]
        )

    def test_goal_objective_does_not_enter_task_authority(self) -> None:
        objective = "Add every feature that reviewers can imagine."
        self.goals.create(objective, goal_id="goal-boundary")
        task = self.workflow.create_task(
            "Review only RC-12.",
            task_id="task-boundary",
            goal_id="goal-boundary",
        )

        baseline = self.store.load_artifact(
            task["task_id"], "task-baseline"
        )["content"]

        self.assertNotIn(objective, str(baseline))
        self.assertEqual(
            baseline["requirements"],
            [{"requirement_id": "REQ-001", "statement": "Review only RC-12."}],
        )
        self.assertNotIn("goal_id", baseline)

        for role in ("developer", "reviewer", "tester"):
            envelope = build_context_envelope(
                run_id=f"run-{role}",
                role=role,
                agent_profile_version=f"{role}-v1",
                isolation_group_id=f"group-{role}",
                task_id=task["task_id"],
                workflow_stage=role,
                input_artifacts=[],
                criteria_digest=None,
                permission=PermissionSet(),
                expected_output_schema="Report",
                delegation_budget={},
                product_root=self.repo.root,
            )
            self.assertNotIn(objective, json.dumps(envelope))
            self.assertNotIn("goal_id", envelope)
            self.assertIn(
                "goal_objective", envelope["forbidden_information_classes"]
            )
            self.assertIn(
                "sibling_goal_task_data",
                envelope["forbidden_information_classes"],
            )

        helper = build_context_envelope(
            run_id="run-helper",
            role="repository_explorer",
            agent_profile_version="repository-explorer-v1",
            isolation_group_id="design",
            task_id=task["task_id"],
            workflow_stage="design",
            input_artifacts=[],
            criteria_digest=None,
            permission=PermissionSet(),
            expected_output_schema="ResearchArtifact",
            delegation_budget={},
            product_root=self.repo.root,
        )
        self.assertIn(
            "goal_objective", helper["forbidden_information_classes"]
        )

    def test_linked_tasks_do_not_share_review_or_test_authority(self) -> None:
        self.goals.create("Coordinate releases.", goal_id="goal-isolated")
        first = self.workflow.create_task(
            "First frozen requirement.",
            task_id="task-first",
            goal_id="goal-isolated",
        )
        second = self.workflow.create_task(
            "Second frozen requirement.",
            task_id="task-second",
            goal_id="goal-isolated",
        )

        CriteriaService(self.repo.root).freeze_review(first["task_id"])
        second_after = self.store.load_task(second["task_id"])

        self.assertIsNone(second_after["criteria"]["review"])
        self.assertIsNone(second_after["criteria"]["test"])
        with self.assertRaisesRegex(NotFoundError, "record not found"):
            self.store.load_artifact(second["task_id"], "review-criteria")

    def test_goal_reference_cannot_make_review_or_test_finding_blocking(self) -> None:
        self.goals.create("Add broad capabilities.", goal_id="goal-not-authority")
        finding = finding_fixture(authority_refs=["goal-not-authority"])

        evaluation = evaluate_finding(
            finding,
            frozen_authority_refs={"REQ-001", "VC-001"},
            fail_on_severity={"major", "critical", "blocker"},
        )

        self.assertFalse(evaluation["eligible"])
        self.assertEqual(evaluation["valid_authority_refs"], [])
        self.assertIn("no_valid_authority_reference", evaluation["reasons"])

    def test_goal_cannot_expand_the_selected_workflow(self) -> None:
        self.goals.create(
            "Design, implement, and test everything.",
            goal_id="goal-no-expansion",
        )

        task = self.workflow.create_task(
            "Produce the concept only.",
            task_id="task-concept-goal",
            workflow_profile="concept-design",
            goal_id="goal-no-expansion",
        )

        self.assertEqual(
            [stage["id"] for stage in task["workflow_stages"]],
            ["concept-design"],
        )
        self.assertEqual(task["requested_outputs"], ["DesignArtifact"])

    def test_paused_and_blocked_goal_stop_new_run_scheduling(self) -> None:
        self.goals.create("Control execution.", goal_id="goal-control")
        task = self.workflow.create_task(
            "Execute work.", task_id="task-goal", goal_id="goal-control"
        )
        run_service = RunService(self.repo.root)

        self.goals.pause("goal-control")
        with self.assertRaisesRegex(ValidationError, "Goal is PAUSED"):
            run_service.register(
                run_fixture(
                    run_id="run-paused",
                    role=Role.DESIGNER,
                    group="design",
                ),
                task_id=task["task_id"],
            )

        self.goals.resume("goal-control")
        self.goals.block("goal-control", reason="same blocker observed three times")
        with self.assertRaisesRegex(ValidationError, "Goal is BLOCKED"):
            run_service.register(
                run_fixture(
                    run_id="run-blocked",
                    role=Role.DESIGNER,
                    group="design",
                ),
                task_id=task["task_id"],
            )

    def test_recorded_usage_reports_remaining_budget_and_stops_at_exhaustion(self) -> None:
        self.goals.create(
            "Bounded work.", goal_id="goal-budget", token_budget=50
        )
        task = self.workflow.create_task(
            "Use budget.", task_id="task-budget", goal_id="goal-budget"
        )

        goal = self.goals.record_usage("goal-budget", tokens=50)

        self.assertEqual(goal["token_usage"], 50)
        self.assertEqual(goal["remaining_token_budget"], 0)
        self.assertTrue(goal["budget_exhausted"])
        with self.assertRaisesRegex(ValidationError, "token budget is exhausted"):
            RunService(self.repo.root).register(
                run_fixture(
                    run_id="run-over-budget",
                    role=Role.DESIGNER,
                    group="design",
                ),
                task_id=task["task_id"],
            )

    def test_complete_requires_no_nonterminal_linked_tasks(self) -> None:
        self.goals.create("Finish all work.", goal_id="goal-finish")
        self.workflow.create_task(
            "Still active.", task_id="task-active", goal_id="goal-finish"
        )

        with self.assertRaisesRegex(ConflictError, "nonterminal Tasks"):
            self.goals.complete("goal-finish")

        task = self.store.load_task("task-active")
        task["status"] = "COMPLETED"
        self.store.save_task(task)
        completed = self.goals.complete("goal-finish")
        replacement = self.goals.create(
            "Next objective.", goal_id="goal-next"
        )

        self.assertEqual(completed["status"], "COMPLETED")
        self.assertEqual(replacement["status"], "ACTIVE")


if __name__ == "__main__":
    unittest.main()
