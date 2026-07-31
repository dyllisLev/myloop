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
        "blobs/sha256",
        "private/storage-migrations",
        "private/operations",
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
        envelope = self.read_json(self.artifact_path(task_id, artifact_id, version))
        reference = envelope.get("storage_ref")
        if isinstance(reference, dict) and "content" not in envelope:
            raw = self.get_blob(reference["blob_digest"])
            envelope["content"] = json.loads(raw)
        return envelope

    def blob_path(self, digest: str) -> Path:
        if not isinstance(digest, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
            raise ValidationError("invalid blob digest")
        value = digest.removeprefix("sha256:")
        return self._ensure_within(self.control / "blobs" / "sha256" / value[:2] / value[2:])

    def put_blob_if_absent(self, value: bytes) -> dict[str, Any]:
        digest = "sha256:" + __import__("hashlib").sha256(value).hexdigest()
        path = self.blob_path(digest)
        with self.lock(f"blob-{digest[-32:]}"):
            if path.exists():
                if path.read_bytes() != value:
                    raise ConflictError("blob digest collision")
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                descriptor, temporary = tempfile.mkstemp(prefix=".blob.", dir=path.parent)
                temporary_path = Path(temporary)
                try:
                    with os.fdopen(descriptor, "wb") as handle:
                        handle.write(value); handle.flush(); os.fsync(handle.fileno())
                    os.replace(temporary_path, path)
                finally:
                    if temporary_path.exists(): temporary_path.unlink()
        return {"blob_digest": digest, "size": len(value)}

    def get_blob(self, digest: str) -> bytes:
        path = self.blob_path(digest)
        try:
            value = path.read_bytes()
        except FileNotFoundError as exc:
            raise NotFoundError("blob not found") from exc
        if "sha256:" + __import__("hashlib").sha256(value).hexdigest() != digest:
            raise ValidationError("blob digest mismatch")
        return value

    def migrate_artifact_storage(self, task_id: str, *, apply: bool = False, compact: bool = False, operation_id: str | None = None) -> list[dict[str, Any]]:
        """Create reversible CAS sidecars; compact never changes content identity."""
        results = []
        planned: list[tuple[Path, dict[str, Any], bytes, dict[str, Any]]] = []
        backups: list[dict[str, Any]] = []
        for path in sorted((self.control / "artifacts" / task_id).glob("*/*.json")):
            envelope = self.load_artifact(task_id, path.parent.name, int(path.stem))
            raw = canonical_json_bytes(envelope["content"])
            digest = "sha256:" + __import__("hashlib").sha256(raw).hexdigest()
            reference = {"blob_digest": digest, "size": len(raw), "encoding": "jcs-json", "media_type": "application/json", "source_bytes_digest": None}
            results.append({"artifact_id": envelope["artifact"]["artifact_id"], "reference": reference, "changed": apply})
            planned.append((path, envelope, raw, reference))
        if apply:
            phase = "COMPACTED" if compact else "DUAL_WRITTEN"
            input_digest = content_digest({
                "task_id": task_id,
                "phase": phase,
                "artifacts": [
                    {"artifact_id": item["artifact_id"], "blob_digest": item["reference"]["blob_digest"]}
                    for item in results
                ],
            })
            record_id = operation_id or f"migration-{phase.lower()}-{input_digest[-16:]}"
            record_path = self.control / "private/storage-migrations" / f"{record_id}.json"
            if record_path.exists():
                existing = self.read_json(record_path)
                if existing.get("task_id") == task_id and existing.get("phase") == phase and existing.get("input_digest") == input_digest:
                    return results
                raise ConflictError("migration operation identity already has different input")
            for path, envelope, raw, reference in planned:
                self.put_blob_if_absent(raw)
                original_bytes = path.read_bytes()
                original_blob = self.put_blob_if_absent(original_bytes)
                updated = dict(envelope); updated["storage_ref"] = reference
                if compact: updated.pop("content", None)
                self.atomic_write_json(path, updated)
                backups.append({"path": str(path.relative_to(self.root)), "artifact_id": envelope["artifact"]["artifact_id"], "version": envelope["artifact"]["version"], "content_digest": envelope["artifact"]["content_digest"], "original_envelope_digest": "sha256:" + __import__("hashlib").sha256(original_bytes).hexdigest(), "original_envelope_ref": original_blob, "storage_ref": reference})
            record = {"operation_id": record_id, "operation": "artifact-storage-migration", "task_id": task_id, "phase": phase, "compact": compact, "input_digest": input_digest, "artifacts": results, "backups": backups, "created_at": utc_now()}
            self.exclusive_write_json(self.control / "private/storage-migrations" / f"{record['operation_id']}.json", record)
            self.append_audit({"event_type": "artifact.storage_migrated", "task_id": task_id, "operation_id": record["operation_id"], "phase": record["phase"]})
        return results

    def hydrate_artifact_storage(self, task_id: str) -> list[str]:
        restored = []
        for path in sorted((self.control / "artifacts" / task_id).glob("*/*.json")):
            envelope = self.read_json(path)
            if "content" not in envelope and isinstance(envelope.get("storage_ref"), dict):
                envelope["content"] = json.loads(self.get_blob(envelope["storage_ref"]["blob_digest"]))
                self.atomic_write_json(path, envelope); restored.append(str(path))
        return restored

    def rollback_artifact_storage(self, operation_id: str) -> list[str]:
        record = self.read_json(self.control / "private/storage-migrations" / f"{safe_component(operation_id, 'operation id')}.json")
        restored: list[str] = []
        for backup in record["backups"]:
            path = self._ensure_within(self.root / backup["path"])
            original = self.get_blob(backup["original_envelope_ref"]["blob_digest"])
            if "sha256:" + __import__("hashlib").sha256(original).hexdigest() != backup["original_envelope_digest"]:
                raise ValidationError("migration backup digest mismatch")
            path.parent.mkdir(parents=True, exist_ok=True)
            descriptor, temporary = tempfile.mkstemp(prefix=".restore.", dir=path.parent)
            temporary_path = Path(temporary)
            try:
                with os.fdopen(descriptor, "wb") as handle:
                    handle.write(original); handle.flush(); os.fsync(handle.fileno())
                os.replace(temporary_path, path)
            finally:
                if temporary_path.exists(): temporary_path.unlink()
            restored.append(str(path))
        record["rollback"] = {"phase": "ROLLED_BACK", "at": utc_now(), "restored": restored}
        self.atomic_write_json(self.control / "private/storage-migrations" / f"{operation_id}.json", record)
        self.append_audit({"event_type": "artifact.storage_rolled_back", "task_id": record["task_id"], "operation_id": operation_id})
        return restored

    def operation_path(self, operation_id: str) -> Path:
        safe_component(operation_id, "operation id")
        return self._ensure_within(self.control / "private/operations" / f"{operation_id}.json")

    def begin_operation(self, *, operation_id: str, task_id: str, kind: str, idempotency_key: str, input_digest: str) -> dict[str, Any]:
        """Durably reserve a task-scoped mutation; duplicate input reuses it."""
        with self.lock(f"task-{task_id}"):
            for path in (self.control / "private/operations").glob("*.json"):
                record = self.read_json(path)
                if record.get("task_id") == task_id and record.get("idempotency_key") == idempotency_key:
                    if record.get("input_digest") != input_digest:
                        raise ConflictError("IDEMPOTENCY_CONFLICT")
                    return record
            record = {"operation_id": operation_id, "task_id": task_id, "kind": kind, "idempotency_key": idempotency_key, "input_digest": input_digest, "status": "PREPARED", "receipts": [], "created_at": utc_now()}
            self.exclusive_write_json(self.operation_path(operation_id), record)
            return record

    def commit_operation(self, operation_id: str, result_refs: list[str]) -> dict[str, Any]:
        record = self.read_json(self.operation_path(operation_id))
        if record["status"] == "COMMITTED":
            return record
        record.update({"status": "COMMITTED", "result_refs": result_refs, "committed_at": utc_now()})
        self.atomic_write_json(self.operation_path(operation_id), record)
        return record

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
