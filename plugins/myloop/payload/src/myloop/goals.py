from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any
from uuid import uuid4

from myloop.errors import (
    ConflictError,
    NotFoundError,
    TransitionError,
    ValidationError,
)
from myloop.storage import WorkspaceStore, utc_now


class GoalStatus(StrEnum):
    ACTIVE = "ACTIVE"
    PAUSED = "PAUSED"
    BLOCKED = "BLOCKED"
    COMPLETED = "COMPLETED"


UNFINISHED_GOAL_STATUSES = {
    GoalStatus.ACTIVE.value,
    GoalStatus.PAUSED.value,
    GoalStatus.BLOCKED.value,
}

TERMINAL_TASK_STATUSES = {"COMPLETED", "CANCELLED", "FAILED"}


class GoalService:
    def __init__(self, root: Path) -> None:
        self.store = WorkspaceStore(root)

    def create(
        self,
        objective: str,
        *,
        goal_id: str | None = None,
        token_budget: int | None = None,
    ) -> dict[str, Any]:
        objective = objective.strip()
        if not objective:
            raise ValidationError("Goal objective must not be empty")
        if token_budget is not None and token_budget <= 0:
            raise ValidationError("Goal token budget must be positive")
        self.store.initialize()
        with self.store.lock("goal-registry"):
            unfinished = [
                goal
                for goal in self.store.list_goals()
                if goal["status"] in UNFINISHED_GOAL_STATUSES
            ]
            if unfinished:
                raise ConflictError(
                    f"unfinished Goal already exists: {unfinished[0]['goal_id']}"
                )
            now = utc_now()
            goal = {
                "goal_id": goal_id or f"goal-{uuid4().hex[:12]}",
                "objective": objective,
                "status": GoalStatus.ACTIVE.value,
                "token_budget": token_budget,
                "token_usage": 0,
                "blocked_reason": None,
                "created_at": now,
                "updated_at": now,
                "completed_at": None,
            }
            self.store.save_goal(goal, create=True)
            self.store.set_current_goal(goal["goal_id"])
        self.store.append_audit(
            {
                "event_type": "goal.created",
                "goal_id": goal["goal_id"],
                "token_budget": token_budget,
            }
        )
        return self._view(goal)

    def status(self, goal_id: str | None = None) -> dict[str, Any]:
        return self._view(self._load(goal_id))

    def list(self) -> dict[str, Any]:
        task_ids_by_goal: dict[str, list[str]] = {}
        for task in self.store.list_tasks():
            goal_id = task.get("goal_id")
            if goal_id is not None:
                task_ids_by_goal.setdefault(goal_id, []).append(task["task_id"])
        goals = [
            self._view(
                goal,
                task_ids=sorted(task_ids_by_goal.get(goal["goal_id"], [])),
            )
            for goal in self.store.list_goals()
        ]
        try:
            current_goal_id = self.store.current_goal_id()
        except NotFoundError:
            current_goal_id = None
        return {"current_goal_id": current_goal_id, "goals": goals}

    def assert_can_attach(self, goal_id: str) -> dict[str, Any]:
        goal = self.store.load_goal(goal_id)
        self._assert_active(goal)
        return goal

    def assert_can_schedule(self, goal_id: str) -> None:
        goal = self.store.load_goal(goal_id)
        self._assert_active(goal)

    def pause(self, goal_id: str | None = None) -> dict[str, Any]:
        with self.store.lock("goal-registry"):
            goal = self._load(goal_id)
            return self._transition(
                goal,
                expected={GoalStatus.ACTIVE},
                target=GoalStatus.PAUSED,
                event_type="goal.paused",
            )

    def resume(self, goal_id: str | None = None) -> dict[str, Any]:
        with self.store.lock("goal-registry"):
            goal = self._load(goal_id)
            goal["blocked_reason"] = None
            return self._transition(
                goal,
                expected={GoalStatus.PAUSED, GoalStatus.BLOCKED},
                target=GoalStatus.ACTIVE,
                event_type="goal.resumed",
            )

    def block(
        self, goal_id: str | None = None, *, reason: str
    ) -> dict[str, Any]:
        reason = reason.strip()
        if not reason:
            raise ValidationError("blocked Goal requires a reason")
        with self.store.lock("goal-registry"):
            goal = self._load(goal_id)
            goal["blocked_reason"] = reason
            return self._transition(
                goal,
                expected={GoalStatus.ACTIVE},
                target=GoalStatus.BLOCKED,
                event_type="goal.blocked",
                extra_event={"reason": reason},
            )

    def complete(self, goal_id: str | None = None) -> dict[str, Any]:
        with self.store.lock("goal-registry"):
            goal = self._load(goal_id)
            if GoalStatus(goal["status"]) != GoalStatus.ACTIVE:
                raise TransitionError("only an active Goal can complete")
            nonterminal = [
                task["task_id"]
                for task in self.store.list_tasks()
                if task.get("goal_id") == goal["goal_id"]
                and (
                    task["status"] not in TERMINAL_TASK_STATUSES
                    or task.get("active_run_ids")
                )
            ]
            if nonterminal:
                raise ConflictError(
                    "Goal has nonterminal Tasks",
                    details={"task_ids": nonterminal},
                )
            goal["completed_at"] = utc_now()
            return self._transition(
                goal,
                expected={GoalStatus.ACTIVE},
                target=GoalStatus.COMPLETED,
                event_type="goal.completed",
            )

    def record_usage(
        self, goal_id: str | None = None, *, tokens: int
    ) -> dict[str, Any]:
        if tokens <= 0:
            raise ValidationError("recorded token usage must be positive")
        with self.store.lock("goal-registry"):
            goal = self._load(goal_id)
            if goal["status"] == GoalStatus.COMPLETED.value:
                raise ConflictError("completed Goal usage is immutable")
            goal["token_usage"] = int(goal.get("token_usage", 0)) + tokens
            goal["updated_at"] = utc_now()
            self.store.save_goal(goal)
            self.store.append_audit(
                {
                    "event_type": "goal.usage_recorded",
                    "goal_id": goal["goal_id"],
                    "tokens": tokens,
                    "token_usage": goal["token_usage"],
                }
            )
            return self._view(goal)

    def _load(self, goal_id: str | None) -> dict[str, Any]:
        return self.store.load_goal(
            goal_id if goal_id is not None else self.store.current_goal_id()
        )

    def _assert_active(self, goal: dict[str, Any]) -> None:
        if goal["status"] != GoalStatus.ACTIVE.value:
            raise ValidationError(f"Goal is {goal['status']}")
        budget = goal.get("token_budget")
        if budget is not None and int(goal.get("token_usage", 0)) >= int(budget):
            raise ValidationError("Goal token budget is exhausted")

    def _transition(
        self,
        goal: dict[str, Any],
        *,
        expected: set[GoalStatus],
        target: GoalStatus,
        event_type: str,
        extra_event: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        current = GoalStatus(goal["status"])
        if current not in expected:
            allowed = ", ".join(sorted(item.value for item in expected))
            raise TransitionError(
                f"Goal {current.value} cannot transition to {target.value}; "
                f"expected {allowed}"
            )
        goal["status"] = target.value
        goal["updated_at"] = utc_now()
        self.store.save_goal(goal)
        self.store.append_audit(
            {
                "event_type": event_type,
                "goal_id": goal["goal_id"],
                "from": current.value,
                "to": target.value,
                **(extra_event or {}),
            }
        )
        return self._view(goal)

    def _view(
        self,
        goal: dict[str, Any],
        *,
        task_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        result = dict(goal)
        result["task_ids"] = (
            sorted(
                task["task_id"]
                for task in self.store.list_tasks()
                if task.get("goal_id") == result["goal_id"]
            )
            if task_ids is None
            else task_ids
        )
        budget = result.get("token_budget")
        usage = int(result.get("token_usage", 0))
        result["remaining_token_budget"] = (
            None if budget is None else max(0, int(budget) - usage)
        )
        result["budget_exhausted"] = (
            budget is not None and usage >= int(budget)
        )
        created_at = datetime.fromisoformat(
            str(result["created_at"]).replace("Z", "+00:00")
        )
        elapsed_until = (
            datetime.fromisoformat(
                str(result["completed_at"]).replace("Z", "+00:00")
            )
            if result.get("completed_at")
            else datetime.now(UTC)
        )
        result["elapsed_seconds"] = max(
            0, int((elapsed_until - created_at).total_seconds())
        )
        result["native_projection"] = {
            "provider": "codex",
            "objective": result["objective"],
            "token_budget": budget,
        }
        return result
