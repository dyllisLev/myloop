from __future__ import annotations

import json
import os
import re
import tempfile
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterator

from myloop.canonical import canonical_json_bytes, content_digest
from myloop.errors import ConflictError, NotFoundError, ValidationError

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows is documented as unsupported.
    fcntl = None


COMPONENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


def utc_now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def safe_component(value: str, label: str) -> str:
    if not COMPONENT.fullmatch(value):
        raise ValidationError(f"invalid {label}: {value!r}")
    return value


class WorkspaceStore:
    VERSIONED_DIRS = (
        "workflows",
        "policies",
        "skills",
        "schemas",
    )
    RUNTIME_DIRS = (
        "state/tasks",
        "artifacts",
        "runs",
        "audit",
        "private",
        "private/goals",
        "locks",
    )

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.control = self.root / ".myloop"

    def initialize(self) -> None:
        for relative in (*self.VERSIONED_DIRS, *self.RUNTIME_DIRS):
            path = self.control / relative
            path.mkdir(parents=True, exist_ok=True)
        self._ensure_within(self.control / "private").chmod(0o700)

    def _ensure_within(self, path: Path) -> Path:
        resolved = path.resolve(strict=False)
        try:
            resolved.relative_to(self.control)
        except ValueError as exc:
            raise ValidationError(f"path escapes .myloop: {path}") from exc
        return resolved

    @contextmanager
    def lock(self, name: str) -> Iterator[None]:
        safe_component(name, "lock name")
        path = self._ensure_within(self.control / "locks" / f"{name}.lock")
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a+", encoding="utf-8") as handle:
            if fcntl is not None:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                if fcntl is not None:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

    def atomic_write_json(self, path: Path, value: Any, mode: int = 0o600) -> None:
        path = self._ensure_within(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = canonical_json_bytes(value) + b"\n"
        descriptor, temporary = tempfile.mkstemp(
            prefix=f".{path.name}.", dir=path.parent
        )
        temporary_path = Path(temporary)
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(temporary_path, mode)
            os.replace(temporary_path, path)
        finally:
            if temporary_path.exists():
                temporary_path.unlink()

    def exclusive_write_json(self, path: Path, value: Any) -> None:
        path = self._ensure_within(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = canonical_json_bytes(value) + b"\n"
        try:
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError as exc:
            raise ConflictError(f"immutable record already exists: {path}") from exc
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())

    @staticmethod
    def read_json(path: Path) -> dict[str, Any]:
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise NotFoundError(f"record not found: {path}") from exc
        except json.JSONDecodeError as exc:
            raise ValidationError(f"invalid JSON record: {path}") from exc
        if not isinstance(value, dict):
            raise ValidationError(f"record root must be an object: {path}")
        return value

    def task_path(self, task_id: str) -> Path:
        safe_component(task_id, "task id")
        return self._ensure_within(self.control / "state/tasks" / f"{task_id}.json")

    def load_task(self, task_id: str) -> dict[str, Any]:
        return self.read_json(self.task_path(task_id))

    def save_task(self, task: dict[str, Any]) -> None:
        task_id = safe_component(str(task["task_id"]), "task id")
        with self.lock(f"task-{task_id}"):
            self.atomic_write_json(self.task_path(task_id), task)

    def list_tasks(self) -> list[dict[str, Any]]:
        tasks_dir = self.control / "state/tasks"
        if not tasks_dir.exists():
            return []
        return [
            self.read_json(path)
            for path in sorted(tasks_dir.glob("*.json"))
            if path.is_file()
        ]

    def goal_path(self, goal_id: str) -> Path:
        safe_component(goal_id, "goal id")
        return self._ensure_within(
            self.control / "private/goals" / f"{goal_id}.json"
        )

    def load_goal(self, goal_id: str) -> dict[str, Any]:
        return self.read_json(self.goal_path(goal_id))

    def save_goal(
        self, goal: dict[str, Any], *, create: bool = False
    ) -> None:
        goal_id = safe_component(str(goal["goal_id"]), "goal id")
        with self.lock(f"goal-{goal_id}"):
            if create:
                self.exclusive_write_json(self.goal_path(goal_id), goal)
            else:
                self.atomic_write_json(self.goal_path(goal_id), goal)

    def list_goals(self) -> list[dict[str, Any]]:
        goals_dir = self.control / "private/goals"
        if not goals_dir.exists():
            return []
        return [
            self.read_json(path)
            for path in sorted(goals_dir.glob("*.json"))
            if path.is_file()
        ]

    def set_current_goal(self, goal_id: str) -> None:
        safe_component(goal_id, "goal id")
        self.atomic_write_json(
            self.control / "private/current-goal.json",
            {"goal_id": goal_id},
        )

    def current_goal_id(self) -> str:
        record = self.read_json(self.control / "private/current-goal.json")
        return safe_component(str(record["goal_id"]), "goal id")

    def artifact_path(self, task_id: str, artifact_id: str, version: int) -> Path:
        safe_component(task_id, "task id")
        safe_component(artifact_id, "artifact id")
        if version < 1:
            raise ValidationError("artifact version must be positive")
        return self._ensure_within(
            self.control
            / "artifacts"
            / task_id
            / artifact_id
            / f"{version}.json"
        )

    def seal_artifact(
        self,
        *,
        task_id: str,
        artifact_type: str,
        artifact_id: str,
        logical_artifact_id: str,
        version: int,
        content: dict[str, Any],
        producer_kind: str,
        producer_role: str,
        producer_run_id: str | None,
        parent_artifact_ids: list[str] | None = None,
        target_artifact_id: str | None = None,
        target_artifact_digest: str | None = None,
        schema_version: int = 1,
    ) -> dict[str, Any]:
        digest = content_digest(content)
        envelope = {
            "artifact": {
                "artifact_id": artifact_id,
                "logical_artifact_id": logical_artifact_id,
                "artifact_type": artifact_type,
                "version": version,
                "producer_kind": producer_kind,
                "producer_role": producer_role,
                "producer_run_id": producer_run_id,
                "content_digest": digest,
                "parent_artifact_ids": parent_artifact_ids or [],
                "target_artifact_id": target_artifact_id,
                "target_artifact_digest": target_artifact_digest,
                "schema_version": schema_version,
                "created_at": utc_now(),
            },
            "content": content,
        }
        path = self.artifact_path(task_id, artifact_id, version)
        with self.lock(f"artifact-{task_id}-{artifact_id}"):
            if path.exists():
                existing = self.read_json(path)
                if existing["artifact"]["content_digest"] == digest:
                    return existing
                raise ConflictError(
                    "artifact identity is immutable and already has different content"
                )
            self.exclusive_write_json(path, envelope)
        self.append_audit(
            {
                "event_type": "artifact.sealed",
                "task_id": task_id,
                "artifact_id": artifact_id,
                "artifact_type": artifact_type,
                "content_digest": digest,
            }
        )
        return envelope

    def load_artifact(
        self, task_id: str, artifact_id: str, version: int = 1
    ) -> dict[str, Any]:
        return self.read_json(self.artifact_path(task_id, artifact_id, version))

    def run_path(self, run_id: str) -> Path:
        safe_component(run_id, "run id")
        return self._ensure_within(self.control / "runs" / f"{run_id}.json")

    def load_run(self, run_id: str) -> dict[str, Any]:
        return self.read_json(self.run_path(run_id))

    def save_run(self, run: dict[str, Any], *, create: bool = False) -> None:
        run_id = safe_component(str(run["run_id"]), "run id")
        with self.lock(f"run-{run_id}"):
            if create:
                self.exclusive_write_json(self.run_path(run_id), run)
            else:
                self.atomic_write_json(self.run_path(run_id), run)

    def list_runs(self) -> list[dict[str, Any]]:
        runs_dir = self.control / "runs"
        if not runs_dir.exists():
            return []
        return [
            self.read_json(path)
            for path in sorted(runs_dir.glob("*.json"))
            if path.is_file()
        ]

    def append_audit(self, event: dict[str, Any]) -> dict[str, Any]:
        record = {
            "audit_event_id": event.get(
                "audit_event_id",
                "evt-" + content_digest({"event": event, "at": utc_now()})[-16:],
            ),
            "created_at": utc_now(),
            **event,
        }
        path = self._ensure_within(self.control / "audit/events.jsonl")
        path.parent.mkdir(parents=True, exist_ok=True)
        line = canonical_json_bytes(record) + b"\n"
        with self.lock("audit"):
            descriptor = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
            with os.fdopen(descriptor, "ab") as handle:
                handle.write(line)
                handle.flush()
                os.fsync(handle.fileno())
        return record

    def audit_events(
        self,
        task_id: str | None = None,
        goal_id: str | None = None,
    ) -> list[dict[str, Any]]:
        path = self.control / "audit/events.jsonl"
        if not path.exists():
            return []
        events = [
            json.loads(line)
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        if task_id is not None:
            events = [
                event for event in events if event.get("task_id") == task_id
            ]
        if goal_id is not None:
            self.load_goal(goal_id)
            linked_task_ids = {
                task["task_id"]
                for task in self.list_tasks()
                if task.get("goal_id") == goal_id
            }
            events = [
                event
                for event in events
                if event.get("goal_id") == goal_id
                or event.get("task_id") in linked_task_ids
            ]
        return events
