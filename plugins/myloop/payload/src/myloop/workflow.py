from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Any
from uuid import uuid4

from myloop.canonical import content_digest
from myloop.config import load_workflows, resolve_task_config_binding
from myloop.errors import TransitionError, ValidationError
from myloop.goals import GoalService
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
    STAGE_READY = "STAGE_READY"
    STAGE_RUNNING = "STAGE_RUNNING"
    STAGE_BLOCKED = "STAGE_BLOCKED"
    STAGE_FAILED = "STAGE_FAILED"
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
        TaskStatus.TEST_RUNNING,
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
        TaskStatus.STAGE_READY,
        TaskStatus.STAGE_RUNNING,
        TaskStatus.STAGE_BLOCKED,
        TaskStatus.STAGE_FAILED,
        TaskStatus.CANCELLING,
    },
    TaskStatus.STAGE_READY: {
        TaskStatus.STAGE_RUNNING,
        TaskStatus.PAUSING,
        TaskStatus.CANCELLING,
    },
    TaskStatus.STAGE_RUNNING: {
        TaskStatus.STAGE_READY,
        TaskStatus.STAGE_BLOCKED,
        TaskStatus.STAGE_FAILED,
        TaskStatus.COMPLETED,
        TaskStatus.PAUSING,
        TaskStatus.CANCELLING,
    },
    TaskStatus.STAGE_BLOCKED: {
        TaskStatus.STAGE_RUNNING,
        TaskStatus.PAUSING,
        TaskStatus.CANCELLING,
    },
    TaskStatus.STAGE_FAILED: {
        TaskStatus.STAGE_READY,
        TaskStatus.PAUSING,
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
        self.root = root.resolve()

    def profiles(self) -> dict[str, Any]:
        workflows = load_workflows(self.root)
        return {
            "version": workflows.get("version", 1),
            "default_profile": workflows["default_profile"],
            "profiles": {
                profile_id: {
                    "description": profile.get("description", ""),
                    "required_inputs": profile.get("required_inputs", 0),
                    "requested_outputs": profile["requested_outputs"],
                    "stages": [
                        {"id": stage["id"], "role": stage["role"]}
                        for stage in profile["stages"]
                    ],
                }
                for profile_id, profile in workflows["profiles"].items()
            },
        }

    def create_task(
        self,
        request_text: str,
        *,
        task_id: str | None = None,
        requirements: list[dict[str, str]] | None = None,
        workflow_version: int | None = None,
        policy_version: int | None = None,
        workflow_profile: str | None = None,
        goal_id: str | None = None,
    ) -> dict[str, Any]:
        if not request_text.strip():
            raise ValidationError("task request must not be empty")
        self.store.initialize()
        binding = resolve_task_config_binding(self.root, workflow_profile)
        profile_id = binding["workflow"]["profile_id"]
        profile = binding["workflow"]["snapshot"]
        version = binding["workflow"]["version"]
        if workflow_version is not None and workflow_version != version:
            raise ValidationError("CONFIG_BINDING_MISMATCH")
        if policy_version is not None and policy_version != binding["policy"]["version"]:
            raise ValidationError("CONFIG_BINDING_MISMATCH")
        stages = [dict(stage) for stage in profile["stages"]]
        task_id = task_id or f"task-{uuid4().hex[:12]}"
        now = utc_now()
        task = {
            "task_id": task_id,
            "goal_id": goal_id,
            "status": TaskStatus.CREATED.value,
            "workflow_version": version,
            "workflow_profile_id": profile_id,
            "workflow_plan_digest": content_digest(
                {
                    "profile_id": profile_id,
                    "version": version,
                    "required_inputs": profile.get("required_inputs", 0),
                    "requested_outputs": profile["requested_outputs"],
                    "stages": stages,
                }
            ),
            "config_binding": binding,
            "integrity_state": "VALID",
            "state_schema_version": 2,
            "revision": 1,
            "workflow_stages": stages,
            "current_stage_index": 0,
            "stage_states": [
                {
                    "stage_id": stage["id"],
                    "role": stage["role"],
                    "status": "READY" if index == 0 else "PENDING",
                    "output_artifacts": [],
                    "gate_evaluation": None,
                }
                for index, stage in enumerate(stages)
            ],
            "required_inputs": profile.get("required_inputs", 0),
            "input_artifacts": [],
            "requested_outputs": list(profile["requested_outputs"]),
            "policy_version": binding["policy"]["version"],
            "iteration_counters": {"design_reworks": 0, "development_reworks": 0, "test_retries": 0},
            "lineage_head_revision_id": None,
            "checkpoint": None,
            "created_at": now,
            "updated_at": now,
            "paused_from": None,
            "active_run_ids": [],
            "criteria": {"review": None, "test": None},
            "history": [],
        }
        if goal_id is None:
            self.store.save_task(task)
        else:
            with self.store.lock("goal-registry"):
                GoalService(self.root).assert_can_attach(goal_id)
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
        task = _set_status(task, _ready_status(stages[0]["id"]))
        task["task_baseline_artifact_id"] = artifact["artifact"]["artifact_id"]
        task["task_baseline_digest"] = artifact["artifact"]["content_digest"]
        self.store.save_task(task)
        self.store.append_audit(
            {
                "event_type": "task.created",
                "task_id": task_id,
                "goal_id": goal_id,
                "status": task["status"],
                "workflow_profile_id": profile_id,
                "workflow_plan_digest": task["workflow_plan_digest"],
            }
        )
        return task

    def register_input(
        self, task_id: str, artifact: dict[str, Any]
    ) -> dict[str, Any]:
        task = self.store.load_task(task_id)
        self._assert_task_artifact(task_id, artifact)
        metadata = artifact["artifact"]
        reference = {
            "artifact_id": metadata["artifact_id"],
            "artifact_type": metadata["artifact_type"],
            "version": metadata["version"],
            "content_digest": metadata["content_digest"],
        }
        inputs = list(task.get("input_artifacts", []))
        if not any(
            item["artifact_id"] == reference["artifact_id"]
            and item["version"] == reference["version"]
            for item in inputs
        ):
            inputs.append(reference)
        task["input_artifacts"] = inputs
        task["updated_at"] = utc_now()
        self.store.save_task(task)
        self.store.append_audit(
            {
                "event_type": "task.input_registered",
                "task_id": task_id,
                **reference,
            }
        )
        return task

    def start_current_stage(self, task_id: str, role: str) -> dict[str, Any]:
        task = self.store.load_task(task_id)
        stage, state = _current_stage(task)
        if stage is None or state is None:
            raise TransitionError("workflow has no stage left to start")
        if state["status"] not in {"READY", "BLOCKED"}:
            raise TransitionError("current workflow stage is not ready")
        if stage["role"] != role:
            raise TransitionError(
                f"current workflow stage requires role {stage['role']}, not {role}"
            )
        missing_inputs = max(
            0, int(task.get("required_inputs", 0)) - len(task.get("input_artifacts", []))
        )
        if missing_inputs:
            raise TransitionError(
                "workflow inputs must be imported before the first stage",
                details={"missing_inputs": missing_inputs},
            )
        missing_criteria = _missing_criteria(task, stage)
        if missing_criteria:
            raise TransitionError(
                "required criteria must be frozen before this stage",
                details={"missing_criteria": missing_criteria},
            )
        state["status"] = "RUNNING"
        state["started_at"] = utc_now()
        task = _set_status(task, _running_status(stage["id"]))
        self.store.save_task(task)
        return task

    def record_artifact(
        self, task_id: str, artifact: dict[str, Any]
    ) -> dict[str, Any]:
        task = self.store.load_task(task_id)
        self._assert_task_artifact(task_id, artifact)
        stage, state = _current_stage(task)
        if stage is None or state is None or state["status"] != "RUNNING":
            return task
        completion = stage["completion"]
        if completion["kind"] != "artifact_set":
            return task
        metadata = artifact["artifact"]
        if metadata["artifact_type"] not in completion["artifact_types"]:
            return task
        outputs = list(state.get("output_artifacts", []))
        outputs.append(
            {
                "artifact_id": metadata["artifact_id"],
                "artifact_type": metadata["artifact_type"],
                "version": metadata["version"],
                "content_digest": metadata["content_digest"],
            }
        )
        state["output_artifacts"] = outputs
        observed = {item["artifact_type"] for item in outputs}
        if set(completion["artifact_types"]).issubset(observed):
            task = _advance(task)
        else:
            task["updated_at"] = utc_now()
        self.store.save_task(task)
        return task

    def record_gate(
        self,
        task_id: str,
        *,
        gate: str,
        decision: str,
        artifact: dict[str, Any],
    ) -> dict[str, Any]:
        if decision not in {"pass", "fail", "blocked"}:
            raise ValidationError(f"invalid gate decision: {decision}")
        task = self.store.load_task(task_id)
        self._assert_task_artifact(task_id, artifact)
        stage, state = _current_stage(task)
        if (
            stage is None
            or state is None
            or state["status"] != "RUNNING"
            or stage["completion"].get("kind") != "gate"
            or stage["completion"].get("gate") != gate
        ):
            return task
        state["gate_evaluation"] = {
            "artifact_id": artifact["artifact"]["artifact_id"],
            "artifact_type": "GateEvaluation",
            "content_digest": artifact["artifact"]["content_digest"],
            "gate": gate,
            "decision": decision,
        }
        if decision == "pass":
            task = _advance(task)
        elif decision == "blocked":
            state["status"] = "BLOCKED"
            task = _set_status(task, _blocked_status(stage["id"]))
        else:
            state["status"] = "FAILED"
            task = _set_status(task, _failed_status(stage["id"]))
        self.store.save_task(task)
        return task

    def retry_test_environment(self, task_id: str) -> dict[str, Any]:
        task = self.store.load_task(task_id)
        stage, state = _current_stage(task)
        if (
            TaskStatus(task["status"]) != TaskStatus.TEST_FAILED
            or stage is None
            or state is None
            or stage["id"] != "test"
            or state["status"] != "FAILED"
        ):
            raise TransitionError(
                "only a failed test stage can retry its environment"
            )

        counters = task.setdefault(
            "iteration_counters",
            {
                "design_reworks": 0,
                "development_reworks": 0,
                "test_retries": 0,
            },
        )
        retry_limit = int(
            task["config_binding"]["policy"]["snapshot"]["rework"][
                "max_test_retries"
            ]
        )
        if int(counters.get("test_retries", 0)) >= retry_limit:
            task["checkpoint"] = {
                "code": "USER_CHECKPOINT_REQUIRED",
                "reason": "test_retry_budget_exhausted",
            }
            self.store.save_task(task)
            return self.pause(task_id)

        previous_gate = state.get("gate_evaluation")
        if previous_gate is not None:
            task.setdefault("gate_history", []).append(
                {**previous_gate, "superseded_at": utc_now()}
            )
        counters["test_retries"] = int(counters.get("test_retries", 0)) + 1
        state["status"] = "RUNNING"
        state["gate_evaluation"] = None
        state.pop("completed_at", None)
        task = _set_status(task, TaskStatus.REWORK_REQUIRED)
        task = _set_status(task, TaskStatus.TEST_RUNNING)
        self.store.save_task(task)
        self.store.append_audit(
            {
                "event_type": "task.test_environment_retry_ready",
                "task_id": task_id,
                "test_retry": counters["test_retries"],
            }
        )
        return task

    def _assert_task_artifact(
        self, task_id: str, artifact: dict[str, Any]
    ) -> None:
        metadata = artifact.get("artifact")
        if not isinstance(metadata, dict):
            raise ValidationError("workflow artifact envelope is missing metadata")
        stored = self.store.load_artifact(
            task_id,
            str(metadata.get("artifact_id")),
            int(metadata.get("version", 1)),
        )
        if (
            stored["artifact"]["content_digest"] != metadata.get("content_digest")
            or stored["artifact"]["artifact_type"] != metadata.get("artifact_type")
        ):
            raise ValidationError("workflow artifact does not match the task record")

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
            if run.get("status") == "QUEUED":
                run["status"] = "CANCELLED"
                self.store.save_run(run)
            elif run.get("status") == "RUNNING":
                run["status"] = "CANCEL_REQUESTED"
                self.store.save_run(run)
        remaining = [run["run_id"] for run in self.store.list_runs() if run.get("task_id") == task_id and run.get("status") in {"QUEUED", "RUNNING", "CANCEL_REQUESTED"}]
        task["active_run_ids"] = remaining
        if not remaining:
            task = transition(task, TaskStatus.CANCELLED)
        self.store.save_task(task)
        self.store.append_audit(
            {"event_type": "task.cancelled", "task_id": task_id}
        )
        return task

    @staticmethod
    def next_action(task: dict[str, Any]) -> dict[str, Any]:
        if "workflow_stages" in task:
            return _planned_next_action(task)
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


def _set_status(task: dict[str, Any], target: TaskStatus) -> dict[str, Any]:
    current = TaskStatus(task["status"])
    if current == target:
        return task
    updated = dict(task)
    updated["status"] = target.value
    updated["updated_at"] = utc_now()
    history = list(updated.get("history", []))
    history.append(
        {"from": current.value, "to": target.value, "at": updated["updated_at"]}
    )
    updated["history"] = history
    return updated


def _ready_status(stage_id: str) -> TaskStatus:
    return {
        "design": TaskStatus.BASELINE_READY,
        "review": TaskStatus.DESIGN_READY,
        "development": TaskStatus.REVIEW_PASSED,
        "test": TaskStatus.IMPLEMENTATION_READY,
    }.get(stage_id, TaskStatus.STAGE_READY)


def _running_status(stage_id: str) -> TaskStatus:
    return {
        "design": TaskStatus.DESIGN_RUNNING,
        "review": TaskStatus.REVIEW_RUNNING,
        "development": TaskStatus.DEVELOPMENT_RUNNING,
        "test": TaskStatus.TEST_RUNNING,
    }.get(stage_id, TaskStatus.STAGE_RUNNING)


def _blocked_status(stage_id: str) -> TaskStatus:
    return {
        "review": TaskStatus.REVIEW_BLOCKED,
        "development": TaskStatus.DEVELOPMENT_BLOCKED,
        "test": TaskStatus.TEST_BLOCKED,
    }.get(stage_id, TaskStatus.STAGE_BLOCKED)


def _failed_status(stage_id: str) -> TaskStatus:
    return {
        "review": TaskStatus.REVIEW_FAILED,
        "test": TaskStatus.TEST_FAILED,
    }.get(stage_id, TaskStatus.STAGE_FAILED)


def _current_stage(
    task: dict[str, Any],
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    index = int(task.get("current_stage_index", 0))
    stages = task.get("workflow_stages", [])
    states = task.get("stage_states", [])
    if index >= len(stages):
        return None, None
    return stages[index], states[index]


def _advance(task: dict[str, Any]) -> dict[str, Any]:
    stage, state = _current_stage(task)
    if stage is None or state is None:
        raise TransitionError("workflow has no current stage")
    state["status"] = "COMPLETED"
    state["completed_at"] = utc_now()
    task["current_stage_index"] = int(task["current_stage_index"]) + 1
    next_stage, next_state = _current_stage(task)
    if next_stage is None or next_state is None:
        task["completed_outputs"] = [
            output
            for item in task["stage_states"]
            for output in item.get("output_artifacts", [])
        ] + [
            item["gate_evaluation"]
            for item in task["stage_states"]
            if item.get("gate_evaluation")
        ]
        return _set_status(task, TaskStatus.COMPLETED)
    next_state["status"] = "READY"
    return _set_status(task, _ready_status(next_stage["id"]))


def _planned_next_action(task: dict[str, Any]) -> dict[str, Any]:
    status = TaskStatus(task["status"])
    base = {
        "task_id": task["task_id"],
        "status": status.value,
        "workflow_profile_id": task["workflow_profile_id"],
    }
    if status == TaskStatus.PAUSED:
        return {**base, "action": "resume", "role": "harness"}
    if status in TERMINAL_TASK_STATUSES:
        return {**base, "action": None}
    stage, state = _current_stage(task)
    if stage is None or state is None:
        return {**base, "action": "complete", "role": "harness"}
    base.update({"stage": stage["id"], "stage_status": state["status"]})
    missing_inputs = max(
        0, int(task.get("required_inputs", 0)) - len(task.get("input_artifacts", []))
    )
    if missing_inputs:
        return {
            **base,
            "action": "import_input",
            "role": "op",
            "missing_inputs": missing_inputs,
        }
    missing_criteria = _missing_criteria(task, stage)
    if missing_criteria:
        return {
            **base,
            "action": f"freeze_{missing_criteria[0]}_criteria",
            "role": "op",
            "missing_criteria": missing_criteria,
        }
    if state["status"] == "READY":
        return {**base, "action": f"start_{stage['id']}", "role": stage["role"]}
    if state["status"] == "RUNNING":
        return {**base, "action": "await_stage_completion", "role": "harness"}
    if state["status"] == "BLOCKED":
        return {**base, "action": "retry_or_pause", "role": "harness"}
    if state["status"] == "FAILED":
        return {**base, "action": "classify_rework", "role": "harness"}
    return {**base, "action": None}


def _missing_criteria(
    task: dict[str, Any], stage: dict[str, Any]
) -> list[str]:
    frozen = task.get("criteria", {})
    return [
        kind
        for kind in stage.get("required_criteria", [])
        if frozen.get(kind) is None
    ]
