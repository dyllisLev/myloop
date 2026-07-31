from __future__ import annotations

import json
import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from myloop.canonical import content_digest
from myloop.criteria import CriteriaService
from myloop.errors import PermissionDenied, PreflightError
from myloop.gates import evaluate_gate
from myloop.models import PermissionSet
from myloop.skills import SkillResolver
from myloop.storage import WorkspaceStore
from myloop.workflow import TaskStatus, WorkflowService, transition
from tests.helpers import PROJECT_ROOT, RepositoryFixture


class SkillAndVerticalSliceTests(unittest.TestCase):
    def test_project_skills_are_reused_from_one_location(self) -> None:
        for name in (
            "myloop",
            "myloop-design",
            "myloop-review",
            "myloop-implement",
            "myloop-test",
            "myloop-artifacts",
            "myloop-scope-control",
            "ponytail",
        ):
            self.assertTrue((PROJECT_ROOT / ".agents/skills" / name / "SKILL.md").is_file())
            self.assertFalse((PROJECT_ROOT / ".codex/agents" / name).exists())

    def test_designer_visualization_permission_cannot_write_product(self) -> None:
        designer = PermissionSet(
            allowed_tools=frozenset({"Read"}),
            readable_roots=frozenset({str(PROJECT_ROOT)}),
            writable_roots=frozenset(),
        )
        self.assertFalse(designer.writable_roots)

    def test_frontend_developer_resolves_ponytail_and_one_primary_ui_skill(self) -> None:
        resolved = SkillResolver(PROJECT_ROOT).resolve(
            run_id="run-frontend", role="developer", task_domains=["frontend"]
        )
        names = {item["exact_name"] for item in resolved["selected_skills"]}
        self.assertIn("ponytail", names)
        ponytail = next(
            item for item in resolved["selected_skills"]
            if item["exact_name"] == "ponytail"
        )
        self.assertEqual("project", ponytail["source_scope"])
        self.assertEqual(
            PROJECT_ROOT / ".agents/skills/ponytail",
            Path(ponytail["source_path"]),
        )
        primary = names & {"astryx", "design-taste-frontend", "gpt-taste", "image-to-code"}
        self.assertEqual(len(primary), 1)

    def test_missing_task_capability_fails_without_install(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            shutil.copytree(PROJECT_ROOT / ".myloop/skills", root / ".myloop/skills")
            shutil.copytree(
                PROJECT_ROOT / ".agents/skills/myloop-test",
                root / ".agents/skills/myloop-test",
            )
            shutil.copytree(
                PROJECT_ROOT / ".agents/skills/myloop-artifacts",
                root / ".agents/skills/myloop-artifacts",
            )
            shutil.copytree(
                PROJECT_ROOT / ".agents/skills/myloop-scope-control",
                root / ".agents/skills/myloop-scope-control",
            )
            catalog_path = root / ".myloop/skills/catalog.yaml"
            catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
            catalog["skills"] = [
                item for item in catalog["skills"] if item["exact_name"] != "pytest-skill"
            ]
            catalog_path.write_text(json.dumps(catalog), encoding="utf-8")
            with self.assertRaises(PreflightError):
                SkillResolver(root).resolve(
                    run_id="run-python", role="tester", task_domains=["python-testing"]
                )

    def test_tester_cannot_enable_developer_skill(self) -> None:
        resolver = SkillResolver(PROJECT_ROOT)
        catalog = resolver._catalog_by_name()
        self.assertNotIn("tester", catalog["myloop-implement"]["allowed_roles"])

    def test_resolved_skill_digest_is_deterministic_across_run_ids(self) -> None:
        resolver = SkillResolver(PROJECT_ROOT)
        first = resolver.resolve(
            run_id="run-a", role="reviewer", task_domains=["code-quality"]
        )
        second = resolver.resolve(
            run_id="run-b", role="reviewer", task_domains=["code-quality"]
        )
        self.assertEqual(
            first["resolved_skill_set_digest"], second["resolved_skill_set_digest"]
        )

    def test_two_primary_ui_groups_are_rejected(self) -> None:
        with self.assertRaises(PreflightError):
            SkillResolver(PROJECT_ROOT).resolve(
                run_id="run-conflict",
                role="developer",
                task_domains=["astryx-xds", "frontend"],
            )

    def test_worker_skills_cannot_exceed_lead(self) -> None:
        resolver = SkillResolver(PROJECT_ROOT)
        with self.assertRaises(PermissionDenied):
            resolver.resolve(
                run_id="worker",
                role="implementation_worker",
                task_domains=[],
                child_allowed_skills={"myloop-implement"},
            )

    def test_fixture_vertical_slice_reaches_complete(self) -> None:
        repo = RepositoryFixture()
        try:
            workflow = WorkflowService(repo.root)
            task = workflow.create_task("Build one deterministic command.", task_id="task-e2e")
            store = WorkspaceStore(repo.root)
            review_criteria = CriteriaService(repo.root).freeze_review("task-e2e")
            task = store.load_task("task-e2e")
            task = transition(task, TaskStatus.DESIGN_RUNNING)
            task = transition(task, TaskStatus.DESIGN_READY)
            task = transition(task, TaskStatus.REVIEW_RUNNING)
            store.save_task(task)
            design_digest = "sha256:" + "7" * 64
            review_ids = {
                item["criteria_id"] for item in review_criteria["content"]["criteria"]
            }
            review_reports = [
                {
                    "report_id": f"review-{group}",
                    "run_id": f"review-{group}",
                    "run_status": "completed",
                    "target_artifact_digest": design_digest,
                    "criteria_coverage": sorted(review_ids),
                    "findings": [],
                    "recommendation": "pass",
                }
                for group in ("a", "b")
            ]
            review_gate = evaluate_gate(
                gate_type="review",
                reports=review_reports,
                target_artifact_digest=design_digest,
                required_criteria_ids=review_ids,
                frozen_authority_refs=review_ids,
                instances_per_input=2,
                required_completed_reports=2,
                required_passes=2,
                fail_on_severity={"major", "critical", "blocker"},
            )
            self.assertEqual(review_gate.decision, "pass")
            task = transition(store.load_task("task-e2e"), TaskStatus.REVIEW_PASSED)
            task["current_stage_index"] = 2
            task["stage_states"][0]["status"] = "COMPLETED"
            task["stage_states"][1]["status"] = "COMPLETED"
            task["stage_states"][2]["status"] = "READY"
            store.save_task(task)
            test_criteria = CriteriaService(repo.root).freeze_test(
                "task-e2e",
                verification_contract={
                    "design_artifact_digest": design_digest,
                    "contract_items": [
                        {"contract_id": "VC-1", "expected_outcome": "command succeeds"}
                    ],
                },
                groups=["test-a", "test-b"],
            )
            task = transition(store.load_task("task-e2e"), TaskStatus.DEVELOPMENT_RUNNING)
            task = transition(task, TaskStatus.IMPLEMENTATION_READY)
            task = transition(task, TaskStatus.TEST_RUNNING)
            store.save_task(task)
            test_ids = {
                item["criteria_id"] for item in test_criteria["content"]["criteria"]
            }
            implementation_digest = "sha256:" + "8" * 64
            test_reports = [
                {
                    "report_id": f"test-{group}",
                    "run_id": f"test-{group}",
                    "run_status": "completed",
                    "target_artifact_digest": implementation_digest,
                    "criteria_coverage": sorted(test_ids),
                    "test_cases": [
                        {"criteria_id": item, "status": "pass"} for item in test_ids
                    ],
                    "findings": [],
                    "recommendation": "pass",
                }
                for group in ("a", "b")
            ]
            test_gate = evaluate_gate(
                gate_type="test",
                reports=test_reports,
                target_artifact_digest=implementation_digest,
                required_criteria_ids=test_ids,
                frozen_authority_refs=test_ids,
                instances_per_input=2,
                required_completed_reports=2,
                required_passes=2,
                fail_on_severity={"major", "critical", "blocker"},
            )
            self.assertEqual(test_gate.decision, "pass")
            task = transition(store.load_task("task-e2e"), TaskStatus.TEST_PASSED)
            task = transition(task, TaskStatus.COMPLETED)
            store.save_task(task)
            self.assertEqual(store.load_task("task-e2e")["status"], "COMPLETED")
        finally:
            repo.close()


if __name__ == "__main__":
    unittest.main()
