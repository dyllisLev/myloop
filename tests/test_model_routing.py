from __future__ import annotations

import unittest

from myloop.errors import ValidationError
from myloop.model_routing import select_model
from myloop.models import Role, RunStatus
from myloop.runs import RunService
from tests.helpers import RepositoryFixture, run_fixture


class ModelRoutingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = RepositoryFixture()
        self.task = self.repo.task()
        self.service = RunService(self.repo.root)

    def tearDown(self) -> None:
        self.repo.close()

    def test_op_uses_sol_project_default(self) -> None:
        from myloop.config import load_policy

        selection = select_model(load_policy(self.repo.root), role=Role.OP)

        self.assertEqual(selection.model, "gpt-5.6-sol")
        self.assertEqual(selection.reasoning_effort, "high")
        self.assertEqual(selection.source, "project_default")

    def test_configured_specialist_role_does_not_require_enum_change(self) -> None:
        from myloop.config import load_policy

        policy = load_policy(self.repo.root)
        policy["model_routing"]["roles"]["architecture_analyst"] = {
            "tiers": [
                {
                    "model": "gpt-5.6-terra",
                    "reasoning_effort": "high",
                }
            ]
        }
        selection = select_model(policy, role="architecture_analyst")
        self.assertEqual(selection.model, "gpt-5.6-terra")

    def test_subagent_role_defaults_are_not_all_sol(self) -> None:
        developer = run_fixture(
            run_id="run-developer", role=Role.DEVELOPER, group="development"
        )
        reviewer = run_fixture(
            run_id="run-reviewer", role=Role.REVIEWER, group="review-a"
        )

        self.service.register(developer, task_id=self.task["task_id"])
        self.service.register(reviewer, task_id=self.task["task_id"])

        self.assertEqual(developer.model, "gpt-5.6-terra")
        self.assertEqual(developer.model_reasoning_effort, "medium")
        self.assertEqual(reviewer.model, "codex-auto-review")
        self.assertEqual(reviewer.model_reasoning_effort, "high")

    def test_op_can_escalate_a_subagent_run(self) -> None:
        run = run_fixture(
            run_id="run-escalated", role=Role.DEVELOPER, group="development"
        )
        run.model_tier = 2
        run.model_escalation_reason = "critical_path"

        registered = self.service.register(run, task_id=self.task["task_id"])

        self.assertEqual(registered.model, "gpt-5.6-sol")
        self.assertEqual(registered.model_reasoning_effort, "xhigh")
        self.assertEqual(registered.model_selection_source, "op_escalation")

    def test_subagent_escalation_requires_an_op_reason(self) -> None:
        run = run_fixture(
            run_id="run-no-reason", role=Role.TESTER, group="test-a"
        )
        run.model_tier = 1

        with self.assertRaises(ValidationError):
            self.service.register(run, task_id=self.task["task_id"])

    def test_unapproved_model_tier_is_rejected(self) -> None:
        run = run_fixture(
            run_id="run-tier-too-high",
            role=Role.REPOSITORY_EXPLORER,
            group="design",
        )
        run.model_tier = 2
        run.model_escalation_reason = "complexity"

        with self.assertRaises(ValidationError):
            self.service.register(run, task_id=self.task["task_id"])

    def test_retry_can_escalate_but_cannot_downgrade(self) -> None:
        run = run_fixture(
            run_id="run-original", role=Role.DEVELOPER, group="development"
        )
        self.service.register(run, task_id=self.task["task_id"])
        self.service.update_status(run.run_id, RunStatus.BLOCKED)

        escalated = self.service.retry(
            run.run_id,
            new_run_id="run-escalated-retry",
            model_tier=1,
            escalation_reason="prior_run_blocked",
        )

        self.assertEqual(escalated.model, "gpt-5.6-sol")
        self.assertEqual(escalated.model_tier, 1)

        self.service.update_status(escalated.run_id, RunStatus.FAILED)
        with self.assertRaises(ValidationError):
            self.service.retry(
                escalated.run_id,
                new_run_id="run-downgraded",
                model_tier=0,
            )
        self.assertEqual(
            self.service.store.load_run(escalated.run_id)["status"],
            RunStatus.FAILED.value,
        )

    def test_run_audit_records_selected_model(self) -> None:
        run = run_fixture(
            run_id="run-audited", role=Role.TESTER, group="test-a"
        )

        self.service.register(run, task_id=self.task["task_id"])

        event = self.service.store.audit_events(self.task["task_id"])[-1]
        self.assertEqual(event["event_type"], "run.registered")
        self.assertEqual(event["model"], "gpt-5.6-terra")
        self.assertEqual(event["model_reasoning_effort"], "medium")


if __name__ == "__main__":
    unittest.main()
