from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Any
from uuid import uuid4

from myloop.errors import TransitionError, ValidationError
from myloop.storage import WorkspaceStore, utc_now


class TaskStatus(StrEnum):
    CREATED = "CREATED"
    BASELINE_READY = "BASELINE_READY"
    DESIGN_RUNNING = "DESIGN_RUNNING"
    DESIGN_READY = "DESIGN_READY"
    REVIEW_RUNNING = "REVIEW_RUNNING"
    REVIEW_PASSED = "REVIEW_PASSED"
    REVIEW_FAILED = "REVIEW_FAILED"
    REVIEW_BLOCKED = "REVIEW_BLOCKED"
    DEVELOPMENT_RUNNING = "DEVELOPMENT_RUNNING"
    DEVELOPMENT_BLOCKED = "DEVELOPMENT_BLOCKED"
    IMPLEMENTATION_READY = "IMPLEMENTATION_READY"
    TEST_RUNNING = "TEST_RUNNING"
    TEST_PASSED = "TEST_PASSED"
    TEST_FAILED = "TEST_FAILED"
    TEST_BLOCKED = "TEST_BLOCKED"
    REWORK_REQUIRED = "REWORK_REQUIRED"
    PAUSING = "PAUSING"
    PAUSED = "PAUSED"
    CANCELLING = "CANCELLING"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"
    FAILED = "FAILED"


TERMINAL_TASK_STATUSES = {
    TaskStatus.COMPLETED,
    TaskStatus.CANCELLED,
    TaskStatus.FAILED,
}


ALLOWED_TRANSITIONS: dict[TaskStatus, set[TaskStatus]] = {
    TaskStatus.CREATED: {
        TaskStatus.BASELINE_READY,
        TaskStatus.PAUSING,
        TaskStatus.CANCELLING,
    },
    TaskStatus.BASELINE_READY: {
        TaskStatus.DESIGN_RUNNING,
        TaskStatus.PAUSING,
        TaskStatus.CANCELLING,
    },
    TaskStatus.DESIGN_RUNNING: {
        TaskStatus.DESIGN_READY,
        TaskStatus.FAILED,
        TaskStatus.PAUSING,
        TaskStatus.CANCELLING,
    },
    TaskStatus.DESIGN_READY: {
        TaskStatus.REVIEW_RUNNING,
        TaskStatus.PAUSING,
        TaskStatus.CANCELLING,
    },
    TaskStatus.REVIEW_RUNNING: {
        TaskStatus.REVIEW_PASSED,
        TaskStatus.REVIEW_FAILED,
        TaskStatus.REVIEW_BLOCKED,
        TaskStatus.PAUSING,
        TaskStatus.CANCELLING,
    },
    TaskStatus.REVIEW_PASSED: {
        TaskStatus.DEVELOPMENT_RUNNING,
        TaskStatus.PAUSING,
        TaskStatus.CANCELLING,
    },
    TaskStatus.REVIEW_FAILED: {
        TaskStatus.REWORK_REQUIRED,
        TaskStatus.PAUSING,
        TaskStatus.CANCELLING,
    },
    TaskStatus.REVIEW_BLOCKED: {
        TaskStatus.REVIEW_RUNNING,
        TaskStatus.PAUSING,
        TaskStatus.CANCELLING,
    },
    TaskStatus.DEVELOPMENT_RUNNING: {
        TaskStatus.IMPLEMENTATION_READY,
        TaskStatus.DEVELOPMENT_BLOCKED,
        TaskStatus.FAILED,
        TaskStatus.PAUSING,
        TaskStatus.CANCELLING,
    },
    TaskStatus.DEVELOPMENT_BLOCKED: {
        TaskStatus.DEVELOPMENT_RUNNING,
        TaskStatus.PAUSING,
        TaskStatus.CANCELLING,
    },
    TaskStatus.IMPLEMENTATION_READY: {
        TaskStatus.TEST_RUNNING,
        TaskStatus.PAUSING,
        TaskStatus.CANCELLING,
    },
    TaskStatus.TEST_RUNNING: {
        TaskStatus.TEST_PASSED,
        TaskStatus.TEST_FAILED,
        TaskStatus.TEST_BLOCKED,
        TaskStatus.PAUSING,
        TaskStatus.CANCELLING,
    },
    TaskStatus.TEST_PASSED: {TaskStatus.COMPLETED},
    TaskStatus.TEST_FAILED: {
        TaskStatus.REWORK_REQUIRED,
        TaskStatus.PAUSING,
        TaskStatus.CANCELLING,
    },
    TaskStatus.TEST_BLOCKED: {
        TaskStatus.TEST_RUNNING,
        TaskStatus.PAUSING,
        TaskStatus.CANCELLING,
    },
    TaskStatus.REWORK_REQUIRED: {
        TaskStatus.DESIGN_RUNNING,
        TaskStatus.DEVELOPMENT_RUNNING,
        TaskStatus.PAUSING,
        TaskStatus.CANCELLING,
    },
    TaskStatus.PAUSING: {TaskStatus.PAUSED, TaskStatus.CANCELLING},
    TaskStatus.PAUSED: {
        TaskStatus.BASELINE_READY,
        TaskStatus.DESIGN_RUNNING,
        TaskStatus.DESIGN_READY,
        TaskStatus.REVIEW_RUNNING,
        TaskStatus.REVIEW_BLOCKED,
        TaskStatus.REVIEW_PASSED,
        TaskStatus.DEVELOPMENT_RUNNING,
        TaskStatus.DEVELOPMENT_BLOCKED,
        TaskStatus.IMPLEMENTATION_READY,
        TaskStatus.TEST_RUNNING,
        TaskStatus.TEST_BLOCKED,
        TaskStatus.REWORK_REQUIRED,
        TaskStatus.CANCELLING,
    },
    TaskStatus.CANCELLING: {TaskStatus.CANCELLED},
}


def transition(task: dict[str, Any], target: TaskStatus) -> dict[str, Any]:
    current = TaskStatus(task["status"])
    if target not in ALLOWED_TRANSITIONS.get(current, set()):
        raise TransitionError(f"cannot transition {current.value} to {target.value}")
    updated = dict(task)
    updated["status"] = target.value
    updated["updated_at"] = utc_now()
    history = list(updated.get("history", []))
    history.append(
        {"from": current.value, "to": target.value, "at": updated["updated_at"]}
    )
    updated["history"] = history
    return updated


class WorkflowService:
    def __init__(self, root: Path) -> None:
        self.store = WorkspaceStore(root)

    def create_task(
        self,
        request_text: str,
        *,
        task_id: str | None = None,
        requirements: list[dict[str, str]] | None = None,
        workflow_version: int = 1,
        policy_version: int = 1,
    ) -> dict[str, Any]:
        if not request_text.strip():
            raise ValidationError("task request must not be empty")
        self.store.initialize()
        task_id = task_id or f"task-{uuid4().hex[:12]}"
        now = utc_now()
        task = {
            "task_id": task_id,
            "status": TaskStatus.CREATED.value,
            "workflow_version": workflow_version,
            "policy_version": policy_version,
            "created_at": now,
            "updated_at": now,
            "paused_from": None,
            "active_run_ids": [],
            "criteria": {"review": None, "test": None},
            "history": [],
        }
        self.store.save_task(task)
        baseline_content = {
            "task_id": task_id,
            "request_text": request_text,
            "requirements": requirements
            or [{"requirement_id": "REQ-001", "statement": request_text.strip()}],
            "non_goals": [],
            "assumptions": [],
            "scope_version": 1,
        }
        artifact = self.store.seal_artifact(
            task_id=task_id,
            artifact_type="TaskBaseline",
            artifact_id="task-baseline",
            logical_artifact_id=f"{task_id}:baseline",
            version=1,
            content=baseline_content,
            producer_kind="system",
            producer_role="harness",
            producer_run_id=None,
        )
        task = transition(task, TaskStatus.BASELINE_READY)
        task["task_baseline_artifact_id"] = artifact["artifact"]["artifact_id"]
        task["task_baseline_digest"] = artifact["artifact"]["content_digest"]
        self.store.save_task(task)
        self.store.append_audit(
            {"event_type": "task.created", "task_id": task_id, "status": task["status"]}
        )
        return task

    def pause(self, task_id: str) -> dict[str, Any]:
        task = self.store.load_task(task_id)
        status = TaskStatus(task["status"])
        if status in TERMINAL_TASK_STATUSES:
            raise TransitionError("terminal task cannot be paused")
        task["paused_from"] = status.value
        task = transition(task, TaskStatus.PAUSING)
        task = transition(task, TaskStatus.PAUSED)
        self.store.save_task(task)
        self.store.append_audit(
            {"event_type": "task.paused", "task_id": task_id}
        )
        return task

    def resume(self, task_id: str) -> dict[str, Any]:
        task = self.store.load_task(task_id)
        if TaskStatus(task["status"]) != TaskStatus.PAUSED:
            raise TransitionError("only a paused task can resume")
        paused_from = task.get("paused_from")
        if not paused_from:
            raise ValidationError("paused task is missing paused_from")
        task = transition(task, TaskStatus(paused_from))
        task["paused_from"] = None
        self.store.save_task(task)
        self.store.append_audit(
            {"event_type": "task.resumed", "task_id": task_id}
        )
        return task

    def cancel(self, task_id: str) -> dict[str, Any]:
        task = self.store.load_task(task_id)
        if TaskStatus(task["status"]) in TERMINAL_TASK_STATUSES:
            raise TransitionError("terminal task cannot be cancelled")
        task = transition(task, TaskStatus.CANCELLING)
        active_ids = set(task.get("active_run_ids", []))
        for run in self.store.list_runs():
            if run.get("run_id") not in active_ids:
                continue
            if run.get("status") in {"QUEUED", "RUNNING"}:
                run["status"] = "CANCEL_REQUESTED"
                self.store.save_run(run)
        task = transition(task, TaskStatus.CANCELLED)
        task["active_run_ids"] = []
        self.store.save_task(task)
        self.store.append_audit(
            {"event_type": "task.cancelled", "task_id": task_id}
        )
        return task

    @staticmethod
    def next_action(task: dict[str, Any]) -> dict[str, Any]:
        status = TaskStatus(task["status"])
        actions = {
            TaskStatus.BASELINE_READY: ("start_design", "designer"),
            TaskStatus.DESIGN_READY: ("start_review", "reviewer"),
            TaskStatus.REVIEW_PASSED: ("start_development", "developer"),
            TaskStatus.IMPLEMENTATION_READY: ("start_test", "tester"),
            TaskStatus.TEST_PASSED: ("complete", "harness"),
            TaskStatus.REVIEW_FAILED: ("create_rework_request", "harness"),
            TaskStatus.TEST_FAILED: ("classify_rework", "harness"),
            TaskStatus.REVIEW_BLOCKED: ("retry_or_pause", "harness"),
            TaskStatus.TEST_BLOCKED: ("repair_environment_or_pause", "harness"),
            TaskStatus.PAUSED: ("resume", "harness"),
        }
        action = actions.get(status)
        if action is None:
            return {"task_id": task["task_id"], "status": status.value, "action": None}
        return {
            "task_id": task["task_id"],
            "status": status.value,
            "action": action[0],
            "role": action[1],
        }
