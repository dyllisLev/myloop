from __future__ import annotations

import secrets
from pathlib import Path
from typing import Any

from myloop.canonical import content_digest
from myloop.errors import ConflictError, ValidationError
from myloop.storage import WorkspaceStore, utc_now


REVIEW_CATEGORIES = (
    "requirement-completeness",
    "traceability",
    "feasibility",
    "interface-error-contract",
    "state-transition",
    "concurrency-idempotency",
    "security-boundary",
    "deployment-rollback",
    "observability",
    "verification-completeness",
    "reference-license",
    "minimality",
)

MANDATORY_POLICY_REVIEW_REFS = tuple(
    f"POL-REVIEW-{index:02d}" for index in range(1, len(REVIEW_CATEGORIES) + 1)
)


class CriteriaService:
    def __init__(self, root: Path) -> None:
        self.store = WorkspaceStore(root)

    def freeze_review(self, task_id: str) -> dict[str, Any]:
        task = self.store.load_task(task_id)
        if task["criteria"]["review"] is not None:
            raise ConflictError("ReviewCriteria is already frozen")
        if task["status"] != "BASELINE_READY":
            raise ValidationError(
                "ReviewCriteria must be frozen after baseline and before design"
            )
        baseline = self.store.load_artifact(task_id, "task-baseline")["content"]
        requirement_ids = [
            item["requirement_id"] for item in baseline["requirements"]
        ]
        criteria = [
            {
                "criteria_id": reference,
                "category": category,
                "mandatory": True,
                "authority_refs": [reference, *requirement_ids],
            }
            for reference, category in zip(
                MANDATORY_POLICY_REVIEW_REFS, REVIEW_CATEGORIES, strict=True
            )
        ]
        content = {
            "task_baseline_digest": task["task_baseline_digest"],
            "criteria": criteria,
            "frozen_at": utc_now(),
            "policy_version": task["policy_version"],
        }
        artifact = self.store.seal_artifact(
            task_id=task_id,
            artifact_type="ReviewCriteria",
            artifact_id="review-criteria",
            logical_artifact_id=f"{task_id}:review-criteria",
            version=1,
            content=content,
            producer_kind="system",
            producer_role="harness",
            producer_run_id=None,
        )
        task["criteria"]["review"] = artifact["artifact"]["content_digest"]
        self.store.save_task(task)
        return artifact

    def freeze_test(
        self,
        task_id: str,
        *,
        verification_contract: dict[str, Any],
        groups: list[str],
    ) -> dict[str, Any]:
        task = self.store.load_task(task_id)
        if task["criteria"]["test"] is not None:
            raise ConflictError("TestCriteria is already frozen")
        if task["status"] != "REVIEW_PASSED":
            raise ValidationError(
                "TestCriteria must be frozen after review and before development"
            )
        contract_items = verification_contract.get("contract_items")
        if not isinstance(contract_items, list) or not contract_items:
            raise ValidationError("VerificationContract has no contract items")
        baseline = self.store.load_artifact(task_id, "task-baseline")["content"]
        requirement_ids = [
            item["requirement_id"] for item in baseline["requirements"]
        ]
        criteria = []
        for item in contract_items:
            contract_id = item.get("contract_id")
            if not contract_id:
                raise ValidationError("contract item is missing contract_id")
            criteria.append(
                {
                    "criteria_id": f"TEST-{contract_id}",
                    "mandatory": True,
                    "authority_refs": [
                        contract_id,
                        *requirement_ids,
                        "POL-TEST-BASELINE",
                    ],
                    "expected_outcome": item.get("expected_outcome"),
                }
            )
        public_contract = [
            {
                "criteria_id": item["criteria_id"],
                "expected_outcome": item["expected_outcome"],
            }
            for item in criteria
        ]
        content = {
            "task_baseline_digest": task["task_baseline_digest"],
            "verification_contract_digest": content_digest(verification_contract),
            "criteria": criteria,
            "public_acceptance_contract": public_contract,
            "frozen_at": utc_now(),
            "policy_version": task["policy_version"],
        }
        artifact = self.store.seal_artifact(
            task_id=task_id,
            artifact_type="TestCriteria",
            artifact_id="test-criteria",
            logical_artifact_id=f"{task_id}:test-criteria",
            version=1,
            content=content,
            producer_kind="system",
            producer_role="harness",
            producer_run_id=None,
        )
        for group in groups:
            seed = {
                "task_id": task_id,
                "isolation_group_id": group,
                "test_criteria_digest": artifact["artifact"]["content_digest"],
                "private_test_plan_seed": secrets.token_hex(32),
            }
            path = (
                self.store.control
                / "private"
                / task_id
                / group
                / "test-plan-seed.json"
            )
            self.store.atomic_write_json(path, seed, mode=0o600)
        task["criteria"]["test"] = artifact["artifact"]["content_digest"]
        self.store.save_task(task)
        return artifact
