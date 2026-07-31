from __future__ import annotations

from typing import Any

from myloop.integrity import ACTIVE, inspect_task
from myloop.storage import WorkspaceStore, utc_now


def reconcile(store: WorkspaceStore, task_id: str, *, apply: bool = False) -> dict[str, Any]:
    task = store.load_task(task_id)
    runs = store.list_runs()
    findings = inspect_task(task, runs)
    pending = [record for path in (store.control / "private/operations").glob("*.json") if (record := store.read_json(path)).get("task_id") == task_id and record.get("status") == "PREPARED"]
    rebuild = any(item["code"] in {"ACTIVE_RUN_INDEX_MISMATCH", "CANCELLED_TASK_ACTIVE_INDEX"} for item in findings)
    actions = (["rebuild_active_run_index"] if rebuild else []) + (["user_checkpoint_pending_operation"] if pending else [])
    result: dict[str, Any] = {"task_id": task_id, "dry_run": not apply, "findings": findings, "pending_operations": [item["operation_id"] for item in pending], "actions": actions}
    if apply and rebuild:
        task["active_run_ids"] = [run["run_id"] for run in runs if run.get("task_id") == task_id and run.get("status") in ACTIVE]
        task["revision"] = int(task.get("revision", 0)) + 1
        task["updated_at"] = utc_now()
        store.save_task(task)
        store.append_audit({"event_type": "task.reconciled", "task_id": task_id, "actions": result["actions"]})
    return result
