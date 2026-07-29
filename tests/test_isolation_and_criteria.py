from __future__ import annotations

import json
import unittest
from pathlib import Path

from myloop.criteria import CriteriaService
from myloop.errors import ConflictError, PermissionDenied, ValidationError
from myloop.isolation import (
    SealedReportVault,
    assert_group_access,
    build_context_envelope,
    build_test_environment_manifest,
    prepare_private_group,
)
from myloop.models import PermissionSet, Role
from myloop.storage import WorkspaceStore
from myloop.workflow import TaskStatus, WorkflowService
from tests.helpers import RepositoryFixture, run_fixture


class IsolationAndCriteriaTests(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = RepositoryFixture()
        self.task = self.repo.task()
        self.store = WorkspaceStore(self.repo.root)

    def tearDown(self) -> None:
        self.repo.close()

    def test_reviewer_runs_have_separate_session_run_and_group(self) -> None:
        first = run_fixture(run_id="review-a", role=Role.REVIEWER, group="group-a")
        second = run_fixture(run_id="review-b", role=Role.REVIEWER, group="group-b")
        first.session_id = "session-a"
        second.session_id = "session-b"
        self.assertEqual(len({first.run_id, second.run_id}), 2)
        self.assertEqual(len({first.session_id, second.session_id}), 2)
        self.assertEqual(len({first.isolation_group_id, second.isolation_group_id}), 2)

    def test_testers_have_separate_environment_account_and_scratch(self) -> None:
        first_paths = prepare_private_group(
            self.repo.root, self.task["task_id"], "test-a"
        )
        second_paths = prepare_private_group(
            self.repo.root, self.task["task_id"], "test-b"
        )
        first = build_test_environment_manifest(
            environment_id="env-a",
            isolation_group_id="test-a",
            target_implementation_digest="sha256:" + "1" * 64,
            endpoint_or_cli_contract={"command": "app"},
            initial_state_digest="sha256:" + "2" * 64,
            credential_ref="cred-a",
            reset_strategy="snapshot-a",
            allowed_network_targets=[],
        )
        second = build_test_environment_manifest(
            environment_id="env-b",
            isolation_group_id="test-b",
            target_implementation_digest="sha256:" + "1" * 64,
            endpoint_or_cli_contract={"command": "app"},
            initial_state_digest="sha256:" + "2" * 64,
            credential_ref="cred-b",
            reset_strategy="snapshot-b",
            allowed_network_targets=[],
        )
        self.assertNotEqual(first["environment_id"], second["environment_id"])
        self.assertNotEqual(first["credential_ref"], second["credential_ref"])
        self.assertNotEqual(first_paths["scratch_root"], second_paths["scratch_root"])

    def test_peer_report_is_hidden_until_all_peers_seal(self) -> None:
        vault = SealedReportVault(self.repo.root, self.task["task_id"], "review")
        vault.seal("review-a", {"report_id": "a"})
        with self.assertRaises(PermissionDenied):
            vault.read_own("review-b", "review-a")
        with self.assertRaises(PermissionDenied):
            vault.release({"review-a", "review-b"})
        vault.seal("review-b", {"report_id": "b"})
        self.assertEqual(len(vault.release({"review-a", "review-b"})), 2)

    def test_tester_cannot_read_product_source(self) -> None:
        permission = PermissionSet(
            readable_roots=frozenset({str(self.repo.root / "src")})
        )
        with self.assertRaises(PermissionDenied):
            build_context_envelope(
                run_id="test-a",
                role="tester",
                agent_profile_version="tester-v1",
                isolation_group_id="test-a",
                task_id=self.task["task_id"],
                workflow_stage="test",
                input_artifacts=[],
                criteria_digest=None,
                permission=permission,
                expected_output_schema="TestReport",
                delegation_budget={"remaining_children": 0},
                product_root=self.repo.root,
            )

    def test_child_cannot_access_outside_parent_group(self) -> None:
        with self.assertRaises(PermissionDenied):
            assert_group_access(
                requester_group_id="review-a",
                artifact_group_id="review-b",
                parent_group_id="review-a",
            )

    def test_review_criteria_freezes_before_review(self) -> None:
        artifact = CriteriaService(self.repo.root).freeze_review(self.task["task_id"])
        self.assertEqual(artifact["artifact"]["artifact_type"], "ReviewCriteria")
        with self.assertRaises(ConflictError):
            CriteriaService(self.repo.root).freeze_review(self.task["task_id"])

    def test_review_criteria_cannot_freeze_after_design_starts(self) -> None:
        WorkflowService(self.repo.root).start_current_stage(
            self.task["task_id"], "designer"
        )

        with self.assertRaisesRegex(
            ValidationError, "before workflow execution starts"
        ):
            CriteriaService(self.repo.root).freeze_review(self.task["task_id"])

    def test_review_existing_can_freeze_review_criteria_at_ready_stage(self) -> None:
        workflow = WorkflowService(self.repo.root)
        task = workflow.create_task(
            "Review the imported design.",
            task_id="task-review-existing",
            workflow_profile="review-existing",
        )
        self._register_input(workflow, task["task_id"])

        artifact = CriteriaService(self.repo.root).freeze_review(task["task_id"])

        self.assertEqual(task["status"], "DESIGN_READY")
        self.assertEqual(artifact["artifact"]["artifact_type"], "ReviewCriteria")

    def test_review_existing_requires_its_imported_input_before_freeze(self) -> None:
        task = WorkflowService(self.repo.root).create_task(
            "Review the imported design.",
            task_id="task-review-missing-input",
            workflow_profile="review-existing",
        )

        with self.assertRaisesRegex(
            ValidationError, "inputs must be imported"
        ):
            CriteriaService(self.repo.root).freeze_review(task["task_id"])

    def test_profile_without_review_stage_cannot_freeze_review_criteria(self) -> None:
        task = WorkflowService(self.repo.root).create_task(
            "Produce a concept only.",
            task_id="task-concept-only",
            workflow_profile="concept-design",
        )

        with self.assertRaisesRegex(ValidationError, "selected workflow"):
            CriteriaService(self.repo.root).freeze_review(task["task_id"])

    def test_test_only_can_freeze_test_criteria_at_ready_stage(self) -> None:
        workflow = WorkflowService(self.repo.root)
        task = workflow.create_task(
            "Test the imported implementation.",
            task_id="task-test-existing",
            workflow_profile="test-only",
        )
        self._register_input(workflow, task["task_id"])

        artifact = CriteriaService(self.repo.root).freeze_test(
            task["task_id"],
            verification_contract={
                "contract_items": [
                    {"contract_id": "VC-1", "expected_outcome": "passes"}
                ]
            },
            groups=["test-a", "test-b"],
        )

        self.assertEqual(task["status"], "IMPLEMENTATION_READY")
        self.assertEqual(artifact["artifact"]["artifact_type"], "TestCriteria")

    def test_test_criteria_freezes_before_development_with_private_seeds(self) -> None:
        task = self.store.load_task(self.task["task_id"])
        task["status"] = TaskStatus.REVIEW_PASSED.value
        task["current_stage_index"] = 2
        task["stage_states"][0]["status"] = "COMPLETED"
        task["stage_states"][1]["status"] = "COMPLETED"
        task["stage_states"][2]["status"] = "READY"
        self.store.save_task(task)
        contract = {
            "design_artifact_digest": "sha256:" + "3" * 64,
            "contract_items": [
                {"contract_id": "VC-1", "expected_outcome": "returns success"}
            ],
        }
        artifact = CriteriaService(self.repo.root).freeze_test(
            self.task["task_id"],
            verification_contract=contract,
            groups=["test-a", "test-b"],
        )
        seed_a = self.store.read_json(
            self.store.control
            / "private"
            / self.task["task_id"]
            / "test-a/test-plan-seed.json"
        )
        seed_b = self.store.read_json(
            self.store.control
            / "private"
            / self.task["task_id"]
            / "test-b/test-plan-seed.json"
        )
        self.assertNotEqual(
            seed_a["private_test_plan_seed"], seed_b["private_test_plan_seed"]
        )
        self.assertNotIn("private_test_plan_seed", json.dumps(artifact))

    def test_test_criteria_after_development_start_is_rejected(self) -> None:
        task = self.store.load_task(self.task["task_id"])
        task["status"] = "DEVELOPMENT_RUNNING"
        self.store.save_task(task)
        with self.assertRaises(ValidationError):
            CriteriaService(self.repo.root).freeze_test(
                self.task["task_id"],
                verification_contract={
                    "contract_items": [
                        {"contract_id": "VC-1", "expected_outcome": "ok"}
                    ]
                },
                groups=["test-a", "test-b"],
            )

    def test_developer_and_tester_forbidden_information_is_explicit(self) -> None:
        developer = build_context_envelope(
            run_id="dev",
            role="developer",
            agent_profile_version="dev-v1",
            isolation_group_id="dev",
            task_id=self.task["task_id"],
            workflow_stage="development",
            input_artifacts=[],
            criteria_digest=None,
            permission=PermissionSet(),
            expected_output_schema="ImplementationManifest",
            delegation_budget={},
            product_root=self.repo.root,
        )
        tester = build_context_envelope(
            run_id="tester",
            role="tester",
            agent_profile_version="tester-v1",
            isolation_group_id="test-a",
            task_id=self.task["task_id"],
            workflow_stage="test",
            input_artifacts=[],
            criteria_digest=None,
            permission=PermissionSet(),
            expected_output_schema="TestReport",
            delegation_budget={},
            product_root=self.repo.root,
        )
        self.assertIn(
            "private_test_plan_seed", developer["forbidden_information_classes"]
        )
        self.assertIn("review_report", developer["forbidden_information_classes"])
        self.assertIn("developer_transcript", tester["forbidden_information_classes"])
        self.assertIn("developer_self_test", tester["forbidden_information_classes"])

    def test_developer_cannot_receive_raw_review_report(self) -> None:
        with self.assertRaisesRegex(
            PermissionDenied, "may not receive raw ReviewReport"
        ):
            build_context_envelope(
                run_id="dev",
                role="developer",
                agent_profile_version="dev-v1",
                isolation_group_id="dev",
                task_id=self.task["task_id"],
                workflow_stage="development",
                input_artifacts=[
                    {
                        "artifact_id": "review-report",
                        "artifact_type": "ReviewReport",
                        "content_digest": "sha256:" + "4" * 64,
                        "content": {},
                    }
                ],
                criteria_digest=None,
                permission=PermissionSet(),
                expected_output_schema="ImplementationManifest",
                delegation_budget={},
                product_root=self.repo.root,
            )

    def test_developer_rejects_design_targeted_rework(self) -> None:
        with self.assertRaisesRegex(
            PermissionDenied, "only development-targeted ReworkRequest"
        ):
            build_context_envelope(
                run_id="dev",
                role="developer",
                agent_profile_version="dev-v1",
                isolation_group_id="dev",
                task_id=self.task["task_id"],
                workflow_stage="development",
                input_artifacts=[
                    {
                        "artifact_id": "design-rework",
                        "artifact_type": "ReworkRequest",
                        "content_digest": "sha256:" + "5" * 64,
                        "content": {"target_stage": "design"},
                    }
                ],
                criteria_digest=None,
                permission=PermissionSet(),
                expected_output_schema="ImplementationManifest",
                delegation_budget={},
                product_root=self.repo.root,
            )

    def test_developer_accepts_development_targeted_rework(self) -> None:
        envelope = build_context_envelope(
            run_id="dev",
            role="developer",
            agent_profile_version="dev-v1",
            isolation_group_id="dev",
            task_id=self.task["task_id"],
            workflow_stage="development",
            input_artifacts=[
                {
                    "artifact_id": "implementation-rework",
                    "artifact_type": "ReworkRequest",
                    "content_digest": "sha256:" + "6" * 64,
                    "content": {"target_stage": "development"},
                }
            ],
            criteria_digest=None,
            permission=PermissionSet(),
            expected_output_schema="ImplementationManifest",
            delegation_budget={},
            product_root=self.repo.root,
        )
        self.assertEqual(
            envelope["input_artifact_ids"], ["implementation-rework"]
        )
        self.assertNotIn("target_stage", json.dumps(envelope))

    def _register_input(
        self, workflow: WorkflowService, task_id: str
    ) -> None:
        artifact = self.store.seal_artifact(
            task_id=task_id,
            artifact_type="ImportedArtifact",
            artifact_id="input-target",
            logical_artifact_id=f"{task_id}:input-target",
            version=1,
            content={"fixture": "input"},
            producer_kind="system",
            producer_role="op",
            producer_run_id=None,
        )
        workflow.register_input(task_id, artifact)


if __name__ == "__main__":
    unittest.main()
