from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any
from uuid import uuid4

from myloop.config import load_task_policy
from myloop.errors import ConflictError, TransitionError, ValidationError
from myloop.goals import GoalService
from myloop.model_routing import select_model
from myloop.models import (
    AgentRun,
    DelegationPolicy,
    Role,
    RunStatus,
    TERMINAL_RUN_STATUSES,
    role_name,
)
from myloop.storage import WorkspaceStore, utc_now


ACTIVE_STATUSES = {
    RunStatus.QUEUED.value,
    RunStatus.RUNNING.value,
    RunStatus.CANCEL_REQUESTED.value,
}


class RunService:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.store = WorkspaceStore(root)

    def register(
        self,
        run: AgentRun,
        *,
        task_id: str,
    ) -> AgentRun:
        task = self.store.load_task(task_id)
        policy = load_task_policy(task)
        if task["status"] in {
            "PAUSING",
            "PAUSED",
            "CANCELLING",
            "CANCELLED",
            "COMPLETED",
            "FAILED",
        }:
            raise TransitionError("task is not scheduling new Runs")
        if run.status != RunStatus.QUEUED:
            raise ValidationError("new Run must be registered in QUEUED status")
        existing_children = 0
        if run.parent_run_id is None:
            if run.depth != 1:
                raise ValidationError("top-level Lead Run must use depth 1")
        else:
            parent = self.store.load_run(run.parent_run_id)
            if parent.get("task_id") != task_id:
                raise ValidationError("child Run parent belongs to another task")
            if parent.get("isolation_group_id") != run.isolation_group_id:
                raise ValidationError("cross-group delegation is forbidden")
            if run.depth != int(parent.get("depth", 1)) + 1:
                raise ValidationError("child Run depth must be parent depth plus one")
            existing_children = sum(
                candidate.get("parent_run_id") == run.parent_run_id
                and candidate.get("status") in ACTIVE_STATUSES
                for candidate in self.store.list_runs()
            )
        delegation = DelegationPolicy.from_dict(policy["delegation"])
        run_role = role_name(run.role)
        active_spawned = sum(
            candidate.get("status") in ACTIVE_STATUSES
            for candidate in self.store.list_runs()
        )
        delegation.validate_request(
            active_spawned=active_spawned,
            requested_depth=run.depth,
            existing_children=existing_children,
            role=run_role,
        )
        binding = task["config_binding"]
        # Programmatic legacy callers did not carry binding fields.  Treat them
        # as an assertion-free request and persist only the frozen projection.
        legacy_projection = all(getattr(run, name) is None for name in ("task_config_bundle_digest", "workflow_profile_digest", "policy_digest"))
        if not legacy_projection and (run.policy_version != binding["policy"]["version"] or run.workflow_version != binding["workflow"]["version"]):
            raise ValidationError("CONFIG_BINDING_MISMATCH")
        run.workflow_version = binding["workflow"]["version"]
        run.policy_version = binding["policy"]["version"]
        for name, value in (("task_config_bundle_digest", binding["bundle_digest"]), ("workflow_profile_digest", binding["workflow"]["profile_digest"]), ("policy_digest", binding["policy"]["policy_digest"])):
            supplied = getattr(run, name)
            if supplied is not None and supplied != value:
                raise ValidationError("CONFIG_BINDING_MISMATCH")
            setattr(run, name, value)
        selection = select_model(
            policy,
            role=run.role,
            tier=run.model_tier,
            escalation_reason=run.model_escalation_reason,
        )
        if run.model is not None and run.model != selection.model:
            raise ValidationError("Run model does not match the selected policy tier")
        if (
            run.model_reasoning_effort is not None
            and run.model_reasoning_effort != selection.reasoning_effort
        ):
            raise ValidationError(
                "Run reasoning effort does not match the selected policy tier"
            )
        run.model = selection.model
        run.model_reasoning_effort = selection.reasoning_effort
        run.model_selection_source = selection.source
        run.model_escalation_reason = selection.escalation_reason
        top_level_stage = {
            Role.DESIGNER.value: "design",
            Role.REVIEWER.value: "review",
            Role.DEVELOPER.value: "development",
            Role.TESTER.value: "test",
        }.get(run_role)
        if top_level_stage is not None:
            if not run.target_artifact_digest:
                raise ValidationError("Lead Run must pin a target artifact digest")
            matching = [
                candidate
                for candidate in self.store.list_runs()
                if candidate.get("task_id") == task_id
                and candidate.get("role") == run_role
                and candidate.get("target_artifact_digest")
                == run.target_artifact_digest
                and candidate.get("status") not in {"SUPERSEDED", "CANCELLED"}
            ]
            allowed_instances = policy["execution"][top_level_stage][
                "instances_per_input"
            ]
            if len(matching) >= allowed_instances:
                raise ValidationError(
                    f"{run_role} instances_per_input would be exceeded"
                )
            if run_role in {Role.REVIEWER.value, Role.TESTER.value} and any(
                candidate.get("isolation_group_id") == run.isolation_group_id
                for candidate in matching
            ):
                raise ValidationError(
                    f"{run_role} peer Runs require unique isolation groups"
                )
        payload = run.to_dict()
        payload["launch_claim"] = {
            "claim_id": f"claim-{uuid4().hex}", "status": "PREPARED", "expected_agent_type": run_role,
            "operation_id": f"op-{uuid4().hex}", "prepared_at": utc_now(), "bound_at": None,
            "codex_agent_id": None, "session_id": None, "turn_id": None, "failure_code": None,
        }
        payload["task_id"] = task_id
        payload["created_at"] = utc_now()
        goal_id = task.get("goal_id")
        if goal_id is None:
            self.store.save_run(payload, create=True)
            task["active_run_ids"] = list(
                dict.fromkeys([*task.get("active_run_ids", []), run.run_id])
            )
            self.store.save_task(task)
        else:
            with self.store.lock("goal-registry"):
                GoalService(self.root).assert_can_schedule(goal_id)
                self.store.save_run(payload, create=True)
                task["active_run_ids"] = list(
                    dict.fromkeys([*task.get("active_run_ids", []), run.run_id])
                )
                self.store.save_task(task)
        self.store.append_audit(
            {
                "event_type": "run.registered",
                "task_id": task_id,
                "run_id": run.run_id,
                "role": run_role,
                "isolation_group_id": run.isolation_group_id,
                "model": run.model,
                "model_reasoning_effort": run.model_reasoning_effort,
                "model_tier": run.model_tier,
                "model_selection_source": run.model_selection_source,
                "model_escalation_reason": run.model_escalation_reason,
            }
        )
        return run

    def prepare_claim(self, task_id: str, run: AgentRun, idempotency_key: str) -> AgentRun:
        """Register a durable, idempotent launch reservation."""
        existing = [item for item in self.store.list_runs() if item.get("task_id") == task_id and item.get("idempotency_key") == idempotency_key]
        if existing:
            if existing[0].get("idempotency_input_digest") != run.context_envelope_digest:
                raise ConflictError("IDEMPOTENCY_CONFLICT")
            return AgentRun.from_dict({key: existing[0][key] for key in AgentRun.__dataclass_fields__ if key in existing[0]})
        registered = self.register(run, task_id=task_id)
        document = self.store.load_run(registered.run_id)
        document["idempotency_key"] = idempotency_key
        document["idempotency_input_digest"] = run.context_envelope_digest
        self.store.save_run(document)
        return registered

    def bind_claim(self, claim_id: str, *, agent_id: str, session_id: str, turn_id: str) -> dict[str, Any]:
        matches = [item for item in self.store.list_runs() if item.get("launch_claim", {}).get("claim_id") == claim_id]
        if len(matches) != 1:
            raise ValidationError("CLAIM_CONFLICT")
        run = matches[0]
        identities = {agent_id, session_id, turn_id}
        if any(item.get("run_id") != run["run_id"] and identities & {value for value in (item.get("codex_agent_id"), item.get("session_id"), item.get("turn_id")) if value} for item in self.store.list_runs()):
            raise ConflictError("CLAIM_CONFLICT")
        claim = run["launch_claim"]
        if claim["status"] != "PREPARED":
            raise ConflictError("CLAIM_CONFLICT")
        claim.update({"status": "BOUND", "codex_agent_id": agent_id, "session_id": session_id, "turn_id": turn_id, "bound_at": utc_now()})
        run.update({"codex_agent_id": agent_id, "session_id": session_id, "turn_id": turn_id, "status": "RUNNING"})
        self.store.save_run(run)
        self.store.append_audit({"event_type": "run.claim_bound", "task_id": run["task_id"], "run_id": run["run_id"], "claim_id": claim_id})
        return run

    def update_status(self, run_id: str, status: RunStatus) -> dict[str, Any]:
        run = self.store.load_run(run_id)
        current = RunStatus(run["status"])
        if current in TERMINAL_RUN_STATUSES:
            raise ConflictError("terminal Run is immutable")
        allowed = {
            RunStatus.QUEUED: {
                RunStatus.RUNNING,
                RunStatus.BLOCKED,
                RunStatus.FAILED,
                RunStatus.CANCEL_REQUESTED,
                RunStatus.CANCELLED,
                RunStatus.TIMED_OUT,
            },
            RunStatus.RUNNING: {
                RunStatus.COMPLETED,
                RunStatus.BLOCKED,
                RunStatus.FAILED,
                RunStatus.CANCEL_REQUESTED,
                RunStatus.CANCELLED,
                RunStatus.TIMED_OUT,
            },
            RunStatus.CANCEL_REQUESTED: {RunStatus.CANCELLED},
        }
        if status not in allowed.get(current, set()):
            raise TransitionError(
                f"cannot transition Run {current.value} to {status.value}"
            )
        run["status"] = status.value
        run["updated_at"] = utc_now()
        self.store.save_run(run)
        if status in TERMINAL_RUN_STATUSES:
            task = self.store.load_task(run["task_id"])
            task["active_run_ids"] = [
                item for item in task.get("active_run_ids", []) if item != run_id
            ]
            self.store.save_task(task)
            if task.get("status") == "CANCELLING" and not task["active_run_ids"]:
                from myloop.workflow import TaskStatus, transition
                task = transition(task, TaskStatus.CANCELLED)
                self.store.save_task(task)
        return run

    def retry(
        self,
        run_id: str,
        *,
        new_run_id: str | None = None,
        model_tier: int | None = None,
        escalation_reason: str | None = None,
    ) -> AgentRun:
        original_document = self.store.load_run(run_id)
        original = AgentRun.from_dict(
            {
                key: original_document[key]
                for key in AgentRun.__dataclass_fields__
                if key in original_document
            }
        )
        if original.status not in {
            RunStatus.BLOCKED,
            RunStatus.FAILED,
            RunStatus.TIMED_OUT,
        }:
            raise TransitionError("only blocked, failed, or timed-out Runs can retry")
        next_tier = original.model_tier if model_tier is None else model_tier
        if next_tier < original.model_tier:
            raise ValidationError("retry model tier may not be downgraded")
        next_reason = (
            original.model_escalation_reason
            if model_tier is None or model_tier == original.model_tier
            else escalation_reason
        )
        select_model(
            load_task_policy(self.store.load_task(original_document["task_id"])),
            role=original.role,
            tier=next_tier,
            escalation_reason=next_reason,
        )
        original_document["status"] = RunStatus.SUPERSEDED.value
        original_document["updated_at"] = utc_now()
        self.store.save_run(original_document)
        retry_run = replace(
            original,
            run_id=new_run_id or f"run-{uuid4().hex[:12]}",
            attempt=original.attempt + 1,
            supersedes_run_id=original.run_id,
            status=RunStatus.QUEUED,
            session_id=None,
            codex_agent_id=None,
            model=None,
            model_reasoning_effort=None,
            model_selection_source=None,
            model_tier=next_tier,
            model_escalation_reason=next_reason,
        )
        return self.register(retry_run, task_id=original_document["task_id"])

    def close_completed_before_stage(self, task_id: str) -> list[str]:
        task = self.store.load_task(task_id)
        remaining = []
        closed = []
        for run_id in task.get("active_run_ids", []):
            run = self.store.load_run(run_id)
            if run["status"] in ACTIVE_STATUSES:
                remaining.append(run_id)
            else:
                closed.append(run_id)
        if remaining:
            raise TransitionError(
                "active Agents must finish before the next stage",
                details={"active_run_ids": remaining},
            )
        task["active_run_ids"] = []
        self.store.save_task(task)
        return closed
