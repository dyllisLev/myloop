from __future__ import annotations

import json
import unittest

from myloop.storage import WorkspaceStore
from myloop.workflow import WorkflowService
from tests.helpers import RepositoryFixture


class WorkflowProfileTests(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = RepositoryFixture()
        self.workflow = WorkflowService(self.repo.root)
        self.store = WorkspaceStore(self.repo.root)

    def tearDown(self) -> None:
        self.repo.close()

    def _artifact(
        self, task_id: str, artifact_id: str, artifact_type: str
    ) -> dict:
        return self.store.seal_artifact(
            task_id=task_id,
            artifact_type=artifact_type,
            artifact_id=artifact_id,
            logical_artifact_id=f"{task_id}:{artifact_id}",
            version=1,
            content={"fixture": artifact_type},
            producer_kind="agent",
            producer_role="fixture",
            producer_run_id="run-fixture",
        )

    def _input(self, task_id: str) -> dict:
        artifact = self._artifact(task_id, "input-target", "ImportedArtifact")
        return self.workflow.register_input(task_id, artifact)

    def test_concept_design_completes_without_development(self) -> None:
        task = self.workflow.create_task(
            "상세 아이디어를 개념 설계로 정리한다.",
            task_id="task-concept",
            workflow_profile="concept-design",
        )
        self.assertEqual(task["status"], "STAGE_READY")
        self.workflow.start_current_stage(task["task_id"], "designer")
        artifact = self._artifact(task["task_id"], "concept", "DesignArtifact")
        completed = self.workflow.record_artifact(task["task_id"], artifact)
        self.assertEqual(completed["status"], "COMPLETED")
        self.assertEqual(completed["current_stage_index"], 1)
        self.assertIsNone(self.workflow.next_action(completed)["action"])

    def test_implementation_design_requires_both_declared_outputs(self) -> None:
        task = self.workflow.create_task(
            "구현용 설계를 만든다.",
            task_id="task-design",
            workflow_profile="implementation-design",
        )
        self.workflow.start_current_stage(task["task_id"], "designer")
        design = self._artifact(task["task_id"], "design", "DesignArtifact")
        running = self.workflow.record_artifact(task["task_id"], design)
        self.assertEqual(running["status"], "DESIGN_RUNNING")
        contract = self._artifact(
            task["task_id"], "contract", "VerificationContract"
        )
        completed = self.workflow.record_artifact(task["task_id"], contract)
        self.assertEqual(completed["status"], "COMPLETED")

    def test_review_existing_waits_for_exact_input_and_ends_at_review(self) -> None:
        task = self.workflow.create_task(
            "이 문서를 검토한다.",
            task_id="task-review",
            workflow_profile="review-existing",
        )
        action = self.workflow.next_action(task)
        self.assertEqual(action["action"], "import_input")
        task = self._input(task["task_id"])
        task["criteria"]["review"] = {"content_digest": "sha256:" + "a" * 64}
        self.store.save_task(task)
        self.workflow.start_current_stage(task["task_id"], "reviewer")
        gate = self._artifact(task["task_id"], "review-gate", "GateEvaluation")
        completed = self.workflow.record_gate(
            task["task_id"], gate="review", decision="pass", artifact=gate
        )
        self.assertEqual(completed["status"], "COMPLETED")
        self.assertEqual(completed["stage_states"][0]["stage_id"], "review")

    def test_development_only_does_not_schedule_test(self) -> None:
        task = self.workflow.create_task(
            "승인 설계를 구현한다.",
            task_id="task-development",
            workflow_profile="development-only",
        )
        self._input(task["task_id"])
        self.workflow.start_current_stage(task["task_id"], "developer")
        manifest = self._artifact(
            task["task_id"], "implementation", "ImplementationManifest"
        )
        completed = self.workflow.record_artifact(task["task_id"], manifest)
        self.assertEqual(completed["status"], "COMPLETED")
        self.assertNotIn(
            "tester", [stage["role"] for stage in completed["workflow_stages"]]
        )

    def test_test_only_does_not_require_a_development_stage(self) -> None:
        task = self.workflow.create_task(
            "기존 구현을 테스트한다.",
            task_id="task-test-only",
            workflow_profile="test-only",
        )
        task = self._input(task["task_id"])
        task["criteria"]["test"] = {"content_digest": "sha256:" + "b" * 64}
        self.store.save_task(task)
        self.workflow.start_current_stage(task["task_id"], "tester")
        gate = self._artifact(task["task_id"], "test-gate", "GateEvaluation")
        completed = self.workflow.record_gate(
            task["task_id"], gate="test", decision="pass", artifact=gate
        )
        self.assertEqual(completed["status"], "COMPLETED")
        self.assertNotIn(
            "developer", [stage["role"] for stage in completed["workflow_stages"]]
        )

    def test_test_environment_failure_can_retry_the_same_test_stage(self) -> None:
        task = self.workflow.create_task(
            "기존 구현을 테스트한다.",
            task_id="task-test-environment-retry",
            workflow_profile="test-only",
        )
        task = self._input(task["task_id"])
        task["criteria"]["test"] = {"content_digest": "sha256:" + "b" * 64}
        self.store.save_task(task)
        self.workflow.start_current_stage(task["task_id"], "tester")
        failed_gate = self._artifact(
            task["task_id"], "failed-test-gate", "GateEvaluation"
        )
        failed = self.workflow.record_gate(
            task["task_id"], gate="test", decision="fail", artifact=failed_gate
        )
        self.assertEqual(failed["status"], "TEST_FAILED")

        retriable = self.workflow.retry_test_environment(task["task_id"])

        self.assertEqual(retriable["status"], "TEST_RUNNING")
        self.assertEqual(retriable["stage_states"][0]["status"], "RUNNING")
        self.assertIsNone(retriable["stage_states"][0]["gate_evaluation"])
        self.assertEqual(retriable["iteration_counters"]["test_retries"], 1)
        self.assertEqual(
            retriable["gate_history"][0]["artifact_id"], "failed-test-gate"
        )

        passed_gate = self._artifact(
            task["task_id"], "passed-test-gate", "GateEvaluation"
        )
        completed = self.workflow.record_gate(
            task["task_id"], gate="test", decision="pass", artifact=passed_gate
        )
        self.assertEqual(completed["status"], "COMPLETED")

    def test_full_delivery_remains_the_default_profile(self) -> None:
        task = self.workflow.create_task(
            "전체 전달을 수행한다.", task_id="task-full"
        )
        self.assertEqual(task["workflow_profile_id"], "full-delivery")
        self.assertEqual(
            [stage["role"] for stage in task["workflow_stages"]],
            ["designer", "reviewer", "developer", "tester"],
        )

    def test_new_specialist_stage_is_loaded_from_configuration(self) -> None:
        path = self.repo.root / ".myloop/workflows/default.yaml"
        document = json.loads(path.read_text(encoding="utf-8"))
        document["workflows"]["profiles"]["architecture-assessment"] = {
            "description": "구조 분석만 수행한다.",
            "required_inputs": 0,
            "requested_outputs": ["DesignArtifact"],
            "stages": [
                {
                    "id": "architecture-assessment",
                    "role": "architecture_analyst",
                    "completion": {
                        "kind": "artifact_set",
                        "artifact_types": ["DesignArtifact"],
                    },
                }
            ],
        }
        path.write_text(json.dumps(document), encoding="utf-8")
        task = self.workflow.create_task(
            "구조만 분석한다.",
            task_id="task-specialist",
            workflow_profile="architecture-assessment",
        )
        action = self.workflow.next_action(task)
        self.assertEqual(action["role"], "architecture_analyst")
        self.assertEqual(action["action"], "start_architecture-assessment")


if __name__ == "__main__":
    unittest.main()
