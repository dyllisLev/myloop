from __future__ import annotations

from typing import Any
from uuid import uuid4

from myloop.errors import TransitionError
from myloop.gates import evaluate_finding_churn
from myloop.storage import WorkspaceStore, utc_now


def record_rework(store: WorkspaceStore, task_id: str, *, stage_id: str, target_digest: str, findings: list[dict[str, Any]], changed_locations: list[str], idempotency_key: str) -> dict[str, Any]:
    task = store.load_task(task_id)
    counter = {"design": "design_reworks", "development": "development_reworks", "test": "test_retries"}.get(stage_id, "development_reworks")
    limit_name = {"design_reworks": "max_design_iterations", "development_reworks": "max_development_iterations", "test_retries": "max_test_retries"}[counter]
    policy = task["config_binding"]["policy"]["snapshot"]
    operation = store.begin_operation(operation_id=f"op-{uuid4().hex}", task_id=task_id, kind="rework", idempotency_key=idempotency_key, input_digest=target_digest)
    if operation["status"] == "COMMITTED": return operation
    counters = task.setdefault("iteration_counters", {"design_reworks": 0, "development_reworks": 0, "test_retries": 0})
    if counters[counter] >= policy["rework"][limit_name]:
        task.update({"status": "PAUSED", "checkpoint": {"code": "USER_CHECKPOINT_REQUIRED", "reason": "iteration_budget_exhausted"}})
        store.save_task(task); return store.commit_operation(operation["operation_id"], [])
    previous = set(task.get("finding_history", {}))
    evaluations = [evaluate_finding_churn(finding=f, previous_finding_ids=previous, target_location_changed=bool(changed_locations), previously_unavailable_evidence=bool(f.get("previously_unavailable_evidence")), critical_security_justification=bool(f.get("critical_security_justification"))) for f in findings]
    accepted = [item["finding_id"] for item in evaluations if item["accepted"]]
    revision_id = f"rev-{uuid4().hex}"
    revision = {"revision_id": revision_id, "task_id": task_id, "stage_id": stage_id, "target_artifact_digest": target_digest, "parent_revision_id": task.get("lineage_head_revision_id"), "sequence": counters[counter] + 1, "eligible_finding_ids": accepted, "changed_locations": changed_locations, "change_causality_digest": target_digest, "created_at": utc_now()}
    history = task.setdefault("finding_history", {})
    for finding in findings:
        entry = history.setdefault(finding["finding_id"], {"finding_id": finding["finding_id"], "first_seen_revision_id": revision_id, "observations": [], "resolution_revision_id": None})
        entry["observations"].append({"revision_id": revision_id, "evaluation": next(e for e in evaluations if e["finding_id"] == finding["finding_id"])})
    task.setdefault("revision_records", []).append(revision); task["lineage_head_revision_id"] = revision_id; counters[counter] += 1
    store.save_task(task)
    return store.commit_operation(operation["operation_id"], [revision_id])
