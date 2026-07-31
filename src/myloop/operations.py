from __future__ import annotations

from pathlib import Path
from typing import Any
from uuid import uuid4

from myloop.canonical import content_digest
from myloop.errors import ValidationError
from myloop.models import AgentRun, RunStatus, parse_role
from myloop.reconcile import reconcile
from myloop.runs import RunService
from myloop.storage import WorkspaceStore
from myloop.workflow import WorkflowService


_REQUIRED_PAYLOAD_FIELDS = {
    "stage-launch": ("run_id", "profile_version", "role", "isolation_group_id", "resolved_skill_set_digest", "target_artifact_digest"),
    "peer-launch": ("run_id", "profile_version", "role", "isolation_group_id", "resolved_skill_set_digest", "target_artifact_digest"),
    "bind-launch": ("claim_id", "agent_id", "session_id", "turn_id"),
    "ingest-output": ("artifact_id",),
    "gate": ("artifact_id", "gate_type", "decision"),
}


class OperationService:
    """Small, durable OP control-plane boundary; never spawns agents itself."""
    def __init__(self, root: Path) -> None:
        self.root, self.store = root.resolve(), WorkspaceStore(root)

    def execute(self, *, task_id: str, action: str, idempotency_key: str, payload: dict[str, Any]) -> dict[str, Any]:
        missing = [field for field in _REQUIRED_PAYLOAD_FIELDS.get(action, ()) if field not in payload]
        if missing:
            raise ValidationError(f"missing required payload fields for {action}: {', '.join(missing)}")
        operation = self.store.begin_operation(operation_id=f"op-{uuid4().hex}", task_id=task_id, kind=action, idempotency_key=idempotency_key, input_digest=content_digest(payload))
        if operation["status"] == "COMMITTED":
            return operation
        try:
            result = self._execute(task_id, action, payload)
        except Exception:
            operation["status"] = "ABORTED"
            self.store.atomic_write_json(self.store.operation_path(operation["operation_id"]), operation)
            raise
        if result.get("checkpoint"):
            operation.update({"status": "CHECKPOINT_REQUIRED", "result": result})
            self.store.atomic_write_json(self.store.operation_path(operation["operation_id"]), operation)
            return operation
        committed = self.store.commit_operation(operation["operation_id"], result.get("result_refs", []))
        committed["result"] = result
        return committed

    def _execute(self, task_id: str, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        if action in {"stage-launch", "peer-launch"}:
            task = self.store.load_task(task_id)
            binding = task["config_binding"]
            run = AgentRun(run_id=payload["run_id"], agent_profile_version=payload["profile_version"], role=parse_role(payload["role"]), parent_run_id=None, isolation_group_id=payload["isolation_group_id"], attempt=1, supersedes_run_id=None, context_envelope_digest=payload.get("context_envelope_digest", "pending"), workflow_version=binding["workflow"]["version"], policy_version=binding["policy"]["version"], resolved_skill_set_digest=payload["resolved_skill_set_digest"], target_artifact_digest=payload["target_artifact_digest"], status=RunStatus.QUEUED, depth=1)
            registered = RunService(self.root).register(run, task_id=task_id)
            stage = task["workflow_stages"][task["current_stage_index"]]
            state = task["stage_states"][task["current_stage_index"]]
            if stage["role"] == payload["role"] and state["status"] in {"READY", "BLOCKED"}:
                WorkflowService(self.root).start_current_stage(task_id, payload["role"])
            return {"result_refs": [registered.run_id, self.store.load_run(registered.run_id)["launch_claim"]["claim_id"]]}
        if action == "bind-launch":
            run = RunService(self.root).bind_claim(payload["claim_id"], agent_id=payload["agent_id"], session_id=payload["session_id"], turn_id=payload["turn_id"])
            return {"result_refs": [run["run_id"], payload["claim_id"]]}
        if action == "ingest-output":
            artifact = self.store.load_artifact(task_id, payload["artifact_id"], int(payload.get("version", 1)))
            task = WorkflowService(self.root).record_artifact(task_id, artifact)
            return {"result_refs": [payload["artifact_id"], task["status"]]}
        if action == "gate":
            artifact = self.store.load_artifact(task_id, payload["artifact_id"], int(payload.get("version", 1)))
            task = WorkflowService(self.root).record_gate(task_id, gate=payload["gate_type"], decision=payload["decision"], artifact=artifact)
            return {"result_refs": [payload["artifact_id"], task["status"]]}
        if action == "status":
            return {"result_refs": [str(WorkflowService(self.root).next_action(self.store.load_task(task_id)))]}
        if action == "reconcile":
            result = reconcile(self.store, task_id, apply=bool(payload.get("apply")))
            return {"result_refs": result["actions"], "checkpoint": "user_checkpoint_pending_operation" in result["actions"]}
        raise ValueError(f"unknown operation action: {action}")
