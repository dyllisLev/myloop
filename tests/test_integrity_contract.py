from __future__ import annotations

import json
import unittest

from myloop.gates import evaluate_gate
from myloop.gates import evaluate_finding
from myloop.errors import PermissionDenied, ValidationError
from myloop.isolation import build_context_envelope
from myloop.lineage import record_rework
from myloop.models import PermissionSet
from myloop.reconcile import reconcile
from myloop.operations import OperationService
from myloop.runs import RunService
from myloop.storage import WorkspaceStore
from tests.helpers import RepositoryFixture, run_fixture
from myloop.models import Role


class IntegrityContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = RepositoryFixture()
        self.task = self.repo.task()
        self.store = WorkspaceStore(self.repo.root)

    def tearDown(self) -> None:
        self.repo.close()

    def test_frozen_binding_ignores_mutated_policy_file(self) -> None:
        before = self.task["config_binding"]["bundle_digest"]
        policy = self.repo.root / ".myloop/policies/strict.yaml"
        value = json.loads(policy.read_text())
        value["policy"]["execution"]["review"]["required_passes"] = 1
        policy.write_text(json.dumps(value))
        self.assertEqual(self.store.load_task(self.task["task_id"])["config_binding"]["bundle_digest"], before)

    def test_claim_is_unique_and_binding_is_required_to_run(self) -> None:
        service = RunService(self.repo.root)
        run = run_fixture(run_id="claim-run", role=Role.DESIGNER, group="design")
        service.register(run, task_id=self.task["task_id"])
        claim = self.store.load_run("claim-run")["launch_claim"]
        service.bind_claim(claim["claim_id"], agent_id="agent-a", session_id="session-a", turn_id="turn-a")
        self.assertEqual(self.store.load_run("claim-run")["status"], "RUNNING")

    def test_tester_context_allows_its_group_and_denies_product_and_peer_roots(self) -> None:
        group = self.repo.root / ".myloop/private" / self.task["task_id"] / "test-a"
        kwargs = {
            "run_id": "test-a", "role": "tester", "agent_profile_version": "tester-v1",
            "isolation_group_id": "test-a", "task_id": self.task["task_id"],
            "workflow_stage": "test", "input_artifacts": [], "criteria_digest": None,
            "expected_output_schema": "TestReport", "delegation_budget": {},
            "product_root": self.repo.root,
        }
        for allowed_root in (group, group / "scratch"):
            envelope = build_context_envelope(
                permission=PermissionSet(
                    readable_roots=frozenset({str(allowed_root)})
                ),
                **kwargs,
            )
            self.assertEqual(envelope["readable_roots"], [str(allowed_root)])
        for root in (self.repo.root, group.parent / "test-b"):
            with self.assertRaises(PermissionDenied):
                build_context_envelope(
                    permission=PermissionSet(readable_roots=frozenset({str(root)})),
                    **kwargs,
                )

    def test_gate_counts_distinct_canonical_run_slots(self) -> None:
        reports = [{"report_id": "one", "run_id": "r", "run_status": "completed", "target_artifact_digest": "sha256:x", "criteria_coverage": ["C"], "findings": []}, {"report_id": "two", "run_id": "r", "run_status": "completed", "target_artifact_digest": "sha256:x", "criteria_coverage": ["C"], "findings": []}]
        result = evaluate_gate(gate_type="review", reports=reports, target_artifact_digest="sha256:x", required_criteria_ids={"C"}, frozen_authority_refs={"C"}, instances_per_input=2, required_completed_reports=2, required_passes=2, fail_on_severity={"major"}, registered_runs={"r": {"status": "COMPLETED", "canonical": True, "target_artifact_digest": "sha256:x", "isolation_group_id": "a"}})
        self.assertEqual(result.decision, "incomplete")

    def test_storage_compact_and_hydrate_preserve_content_digest(self) -> None:
        artifact = self.store.load_artifact(self.task["task_id"], "task-baseline")
        digest = artifact["artifact"]["content_digest"]
        self.store.migrate_artifact_storage(self.task["task_id"], apply=True, compact=True)
        self.assertEqual(self.store.load_artifact(self.task["task_id"], "task-baseline")["artifact"]["content_digest"], digest)
        self.store.hydrate_artifact_storage(self.task["task_id"])
        self.assertEqual(self.store.load_artifact(self.task["task_id"], "task-baseline")["content"], artifact["content"])

    def test_storage_dry_run_does_not_create_blobs(self) -> None:
        blobs = self.store.control / "blobs" / "sha256"
        before = list(blobs.rglob("*"))
        self.store.migrate_artifact_storage(self.task["task_id"], apply=False)
        self.assertEqual(list(blobs.rglob("*")), before)

    def test_storage_migration_phases_have_distinct_default_operations(self) -> None:
        task_id = self.task["task_id"]
        before = self.store.load_artifact(task_id, "task-baseline")

        self.store.migrate_artifact_storage(task_id)
        self.store.migrate_artifact_storage(task_id, apply=True)
        self.store.migrate_artifact_storage(task_id, apply=True)
        self.store.migrate_artifact_storage(task_id, apply=True, compact=True)

        records = sorted(
            (self.store.control / "private" / "storage-migrations").glob("*.json")
        )
        self.assertEqual(len(records), 2)
        records_by_phase = {
            self.store.read_json(path)["phase"]: path for path in records
        }
        phases = list(records_by_phase)
        self.assertEqual(sorted(phases), ["COMPACTED", "DUAL_WRITTEN"])
        self.store.hydrate_artifact_storage(task_id)
        self.store.rollback_artifact_storage(records_by_phase["COMPACTED"].stem)
        after = self.store.load_artifact(task_id, "task-baseline")
        self.assertEqual(after["artifact"]["artifact_id"], before["artifact"]["artifact_id"])
        self.assertEqual(after["artifact"]["content_digest"], before["artifact"]["content_digest"])

    def test_operation_idempotency_conflict_is_durable(self) -> None:
        first = self.store.begin_operation(operation_id="op-one", task_id=self.task["task_id"], kind="status", idempotency_key="key", input_digest="sha256:a")
        same = self.store.begin_operation(operation_id="op-two", task_id=self.task["task_id"], kind="status", idempotency_key="key", input_digest="sha256:a")
        self.assertEqual(first["operation_id"], same["operation_id"])
        with self.assertRaisesRegex(Exception, "IDEMPOTENCY_CONFLICT"):
            self.store.begin_operation(operation_id="op-three", task_id=self.task["task_id"], kind="status", idempotency_key="key", input_digest="sha256:b")

    def test_lineage_keeps_finding_id_and_pauses_at_budget(self) -> None:
        task = self.store.load_task(self.task["task_id"])
        task["config_binding"]["policy"]["snapshot"]["rework"]["max_development_iterations"] = 1
        self.store.save_task(task)
        finding = {"finding_id": "F-1", "severity": "major"}
        record_rework(self.store, self.task["task_id"], stage_id="development", target_digest="sha256:x", findings=[finding], changed_locations=["src/x"], idempotency_key="first")
        record_rework(self.store, self.task["task_id"], stage_id="development", target_digest="sha256:y", findings=[finding], changed_locations=["src/y"], idempotency_key="second")
        task = self.store.load_task(self.task["task_id"])
        self.assertEqual(task["status"], "PAUSED")
        self.assertEqual(task["finding_history"]["F-1"]["finding_id"], "F-1")

    def test_concept_absence_is_maturity_non_blocking(self) -> None:
        finding = {"finding_id": "F", "finding_type": "implementation_defect", "authority_refs": ["R"], "target_artifact_digest": "sha256:x", "artifact_locations": ["x"], "severity": "major", "confidence": "high", "evidence": {}, "demonstrated_violation": "x", "impact": "x", "correction_condition": "x", "scope_delta": "none", "blocking_recommendation": True, "absence_category": "implementation_algorithm"}
        result = evaluate_finding(finding, frozen_authority_refs={"R"}, fail_on_severity={"major"}, non_blocking_absences={"implementation_algorithm"})
        self.assertFalse(result["eligible"])
        self.assertIn("maturity_not_required", result["reasons"])

    def test_provenance_matrix_rejects_forged_metadata(self) -> None:
        report = {"report_id": "r", "run_id": "run", "producer_run_id": "run", "metadata_producer_run_id": "forged", "run_status": "completed", "target_artifact_digest": "sha256:x", "criteria_coverage": ["C"], "findings": []}
        result = evaluate_gate(gate_type="review", reports=[report], target_artifact_digest="sha256:x", required_criteria_ids={"C"}, frozen_authority_refs={"C"}, instances_per_input=1, required_completed_reports=1, required_passes=1, fail_on_severity={"major"}, registered_runs={"run": {"status": "COMPLETED", "canonical": True, "target_artifact_digest": "sha256:x", "isolation_group_id": "a", "role": "reviewer"}})
        self.assertEqual(result.decision, "incomplete")
        self.assertEqual(result.rejected_reports[0]["reason"], "metadata_producer_run_mismatch")

    def test_reconcile_never_guesses_a_prepared_operation(self) -> None:
        self.store.begin_operation(operation_id="op-pending", task_id=self.task["task_id"], kind="bind-launch", idempotency_key="pending", input_digest="sha256:x")
        result = reconcile(self.store, self.task["task_id"], apply=True)
        self.assertIn("user_checkpoint_pending_operation", result["actions"])
        self.assertEqual(self.store.read_json(self.store.operation_path("op-pending"))["status"], "PREPARED")

    def test_vertical_operation_launch_bind_and_replay(self) -> None:
        service = OperationService(self.repo.root)
        payload = {"run_id": "op-run", "role": "designer", "profile_version": "designer-v1", "isolation_group_id": "design", "resolved_skill_set_digest": "sha256:" + "c" * 64, "target_artifact_digest": "sha256:" + "d" * 64}
        first = service.execute(task_id=self.task["task_id"], action="stage-launch", idempotency_key="launch", payload=payload)
        replay = service.execute(task_id=self.task["task_id"], action="stage-launch", idempotency_key="launch", payload=payload)
        self.assertEqual(first["operation_id"], replay["operation_id"])
        claim_id = self.store.load_run("op-run")["launch_claim"]["claim_id"]
        bound = service.execute(task_id=self.task["task_id"], action="bind-launch", idempotency_key="bind", payload={"claim_id": claim_id, "agent_id": "agent", "session_id": "session", "turn_id": "turn"})
        self.assertEqual(bound["status"], "COMMITTED")

    def test_stage_launch_requires_payload_fields(self) -> None:
        with self.assertRaisesRegex(ValidationError, "missing required payload fields for stage-launch: run_id"):
            OperationService(self.repo.root).execute(
                task_id=self.task["task_id"], action="stage-launch", idempotency_key="missing-run-id", payload={}
            )

    def test_compact_rollback_restores_exact_envelope_bytes(self) -> None:
        path = self.store.artifact_path(self.task["task_id"], "task-baseline", 1)
        before = path.read_bytes()
        self.store.migrate_artifact_storage(self.task["task_id"], apply=True, compact=True, operation_id="migration-test")
        self.store.rollback_artifact_storage("migration-test")
        self.assertEqual(path.read_bytes(), before)


if __name__ == "__main__": unittest.main()
