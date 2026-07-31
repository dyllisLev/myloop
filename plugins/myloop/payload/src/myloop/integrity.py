from __future__ import annotations

from typing import Any


ACTIVE = {"QUEUED", "RUNNING", "CANCEL_REQUESTED"}
TERMINAL_TASKS = {"COMPLETED", "CANCELLED", "FAILED"}


def inspect_task(task: dict[str, Any], runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return stable, evidence-bearing findings without changing state."""
    findings: list[dict[str, Any]] = []
    task_runs = [run for run in runs if run.get("task_id") == task["task_id"]]
    active = [run for run in task_runs if run.get("status") in ACTIVE]
    if task.get("status") in TERMINAL_TASKS and active:
        findings.append(_finding("TERMINAL_TASK_ACTIVE_RUN", task, safe_action="request_cancel"))
    if task.get("status") == "CANCELLED" and task.get("active_run_ids"):
        findings.append(_finding("CANCELLED_TASK_ACTIVE_INDEX", task, safe_action="rebuild_index"))
    for run in active:
        claim = run.get("launch_claim", {})
        if run.get("status") == "RUNNING" and (claim.get("status") != "BOUND" or not all(run.get(key) for key in ("codex_agent_id", "session_id", "turn_id"))):
            findings.append(_finding("RUNNING_RUN_IDENTIFIER_MISSING", task, run, "user_checkpoint"))
    expected = {run["run_id"] for run in active}
    if set(task.get("active_run_ids", [])) != expected:
        findings.append(_finding("ACTIVE_RUN_INDEX_MISMATCH", task, safe_action="rebuild_index"))
    return findings


def _finding(code: str, task: dict[str, Any], run: dict[str, Any] | None = None, safe_action: str = "none") -> dict[str, Any]:
    return {"code": code, "severity": "blocker", "task_id": task["task_id"], "run_id": run and run.get("run_id"), "stage_id": run and run.get("stage_id"), "safe_action": safe_action, "evidence": {"task_status": task.get("status"), "run_status": run and run.get("status")}}
