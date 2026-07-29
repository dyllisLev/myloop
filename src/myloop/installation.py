from __future__ import annotations

import os
import shutil
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterable
from uuid import uuid4

from myloop.canonical import file_digest
from myloop.errors import ValidationError
from myloop.storage import WorkspaceStore, utc_now


INIT_COMPONENTS = (
    "AGENTS.md",
    ".gitignore",
    "pyproject.toml",
    "ai-development-harness-master-prompt-ko.md",
    "src/myloop",
    "scripts/myloop",
    "scripts/myloop-hook",
    ".codex",
    ".agents/skills/myloop",
    ".agents/skills/myloop-design",
    ".agents/skills/myloop-review",
    ".agents/skills/myloop-implement",
    ".agents/skills/myloop-test",
    ".agents/skills/myloop-artifacts",
    ".agents/skills/myloop-scope-control",
    ".myloop/workflows",
    ".myloop/policies",
    ".myloop/skills",
    ".myloop/schemas",
)

# These paths are owned by MyLoop after initialization. Project-owned files such
# as AGENTS.md, .gitignore, pyproject.toml, and .codex/config.toml are never
# overwritten by upgrade.
UPGRADE_COMPONENTS = (
    "ai-development-harness-master-prompt-ko.md",
    "src/myloop",
    "scripts/myloop",
    "scripts/myloop-hook",
    ".codex/agents",
    ".codex/hooks.json",
    ".agents/skills/myloop",
    ".agents/skills/myloop-design",
    ".agents/skills/myloop-review",
    ".agents/skills/myloop-implement",
    ".agents/skills/myloop-test",
    ".agents/skills/myloop-artifacts",
    ".agents/skills/myloop-scope-control",
    ".myloop/workflows",
    ".myloop/policies",
    ".myloop/skills",
    ".myloop/schemas",
)

MANIFEST_RELATIVE = Path(".myloop/private/install-manifest.json")


def initialize_project(target: Path, template: Path) -> dict[str, Any]:
    target = target.resolve()
    template = template.resolve()
    target.mkdir(parents=True, exist_ok=True)
    _assert_runtime_boundary(target)
    copied: list[str] = []
    for relative, source in _template_files(template, INIT_COMPONENTS):
        destination = _safe_destination(target, relative)
        if _has_symlink_component(target, destination):
            raise ValidationError(f"init path contains a symlink: {relative}")
        if destination.exists() or destination.is_symlink():
            continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
        copied.append(relative)
    store = WorkspaceStore(target)
    store.initialize()
    _write_manifest(target, template)
    return {"status": "initialized", "root": str(target), "copied": copied}


def upgrade_project(
    target: Path,
    template: Path,
    *,
    apply: bool,
    force: bool,
) -> dict[str, Any]:
    if force and not apply:
        raise ValidationError("--force requires --apply")
    target = target.resolve()
    template = template.resolve()
    if not (target / ".myloop").is_dir():
        raise ValidationError(
            "target is not initialized; run myloop init before upgrade"
        )
    _assert_runtime_boundary(target)
    plan = _upgrade_plan(target, template)
    result = {
        "mode": "apply" if apply else "dry-run",
        "root": str(target),
        "template": str(template),
        "added": plan["added"],
        "updated": plan["updated"],
        "conflicts": plan["conflicts"],
        "unsafe": plan["unsafe"],
        "obsolete_managed": plan["obsolete_managed"],
        "unchanged_count": len(plan["unchanged"]),
        "summary": {
            key: len(value)
            for key, value in plan.items()
        },
        "backup_dir": None,
    }
    if not apply:
        result["status"] = "planned"
        result["requires_force"] = bool(plan["conflicts"])
        return result
    if plan["unsafe"]:
        result["status"] = "blocked"
        result["requires_force"] = False
        return result
    if plan["conflicts"] and not force:
        result["status"] = "conflicts"
        result["requires_force"] = True
        return result

    replacements = list(plan["updated"])
    if force:
        replacements.extend(plan["conflicts"])
    additions = list(plan["added"])
    backup_dir = _backup_dir(target) if replacements else None
    applied: list[str] = []
    try:
        for entry in replacements:
            relative = entry["path"]
            source = template / relative
            destination = _safe_destination(target, relative)
            if _has_symlink_component(target, destination):
                raise ValidationError(f"upgrade path contains a symlink: {relative}")
            if file_digest(source) != entry["template_digest"]:
                raise ValidationError(
                    f"template file changed while upgrade was running: {relative}"
                )
            if file_digest(destination) != entry["installed_digest"]:
                raise ValidationError(
                    f"managed file changed while upgrade was running: {relative}"
                )
            assert backup_dir is not None
            backup = backup_dir / relative
            backup.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(destination, backup)
            _atomic_copy(source, destination)
            applied.append(relative)
        for entry in additions:
            relative = entry["path"]
            source = template / relative
            destination = _safe_destination(target, relative)
            if _has_symlink_component(target, destination):
                raise ValidationError(f"upgrade path contains a symlink: {relative}")
            if file_digest(source) != entry["template_digest"]:
                raise ValidationError(
                    f"template file changed while upgrade was running: {relative}"
                )
            if destination.exists():
                raise ValidationError(
                    f"managed file appeared while upgrade was running: {relative}"
                )
            _atomic_copy(source, destination)
            applied.append(relative)
    except Exception:
        _rollback(target, backup_dir, applied, additions)
        raise

    if backup_dir is not None:
        WorkspaceStore(target).atomic_write_json(
            backup_dir / "backup-manifest.json",
            {
                "created_at": utc_now(),
                "files": replacements,
            },
        )
    _write_manifest(target, template)
    result["status"] = "upgraded"
    result["applied"] = applied
    result["backup_dir"] = str(backup_dir) if backup_dir is not None else None
    result["requires_force"] = False
    return result


def _upgrade_plan(target: Path, template: Path) -> dict[str, list[dict[str, Any]]]:
    installed = _load_manifest(target).get("files", {})
    current_template_files = dict(_template_files(template, UPGRADE_COMPONENTS))
    plan: dict[str, list[dict[str, Any]]] = {
        "added": [],
        "updated": [],
        "unchanged": [],
        "conflicts": [],
        "unsafe": [],
        "obsolete_managed": [],
    }
    for relative, source in current_template_files.items():
        destination = target / relative
        source_digest = file_digest(source)
        if _has_symlink_component(target, destination):
            plan["unsafe"].append(
                {"path": relative, "reason": "symlink_path"}
            )
            continue
        if not destination.exists():
            plan["added"].append(
                {"path": relative, "template_digest": source_digest}
            )
            continue
        if not destination.is_file():
            plan["unsafe"].append(
                {"path": relative, "reason": "non_regular_file"}
            )
            continue
        destination_digest = file_digest(destination)
        entry = {
            "path": relative,
            "installed_digest": destination_digest,
            "template_digest": source_digest,
        }
        if destination_digest == source_digest:
            plan["unchanged"].append(entry)
        elif installed.get(relative) == destination_digest:
            plan["updated"].append(entry)
        else:
            plan["conflicts"].append(entry)
    for relative in sorted(set(installed) - set(current_template_files)):
        plan["obsolete_managed"].append(
            {"path": relative, "installed_digest": installed[relative]}
        )
    return plan


def _template_files(
    template: Path, components: Iterable[str]
) -> list[tuple[str, Path]]:
    files: list[tuple[str, Path]] = []
    for component in components:
        source = template / component
        if not source.exists():
            raise ValidationError(f"template component is missing: {source}")
        if _has_symlink_component(template, source):
            raise ValidationError(f"template component must not be a symlink: {source}")
        _assert_within(template, source, "template")
        if source.is_file():
            files.append((component, source))
            continue
        for member in sorted(source.rglob("*")):
            if (
                member.is_dir()
                or "__pycache__" in member.parts
                or member.suffix in {".pyc", ".pyo"}
            ):
                continue
            if (
                _has_symlink_component(template, member)
                or not member.is_file()
            ):
                raise ValidationError(
                    f"template member must be a regular file: {member}"
                )
            _assert_within(template, member, "template")
            relative = member.relative_to(template).as_posix()
            files.append((relative, member))
    return files


def _safe_destination(target: Path, relative: str) -> Path:
    destination = target / relative
    _assert_within(target, destination, "upgrade target")
    return destination


def _assert_within(base: Path, path: Path, label: str) -> None:
    try:
        path.resolve(strict=False).relative_to(base)
    except ValueError as exc:
        raise ValidationError(f"path escapes {label}: {path}") from exc


def _assert_runtime_boundary(target: Path) -> None:
    for path in (
        target / ".myloop",
        target / ".myloop/private",
    ):
        if _has_symlink_component(target, path):
            raise ValidationError(f"MyLoop runtime path contains a symlink: {path}")
        _assert_within(target, path, "target")


def _has_symlink_component(target: Path, destination: Path) -> bool:
    current = destination
    while current != target:
        if current.is_symlink():
            return True
        current = current.parent
    return False


def _atomic_copy(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(
        prefix=f".{destination.name}.upgrade-", dir=destination.parent
    )
    os.close(descriptor)
    temporary_path = Path(temporary)
    try:
        shutil.copy2(source, temporary_path)
        os.replace(temporary_path, destination)
    finally:
        if temporary_path.exists():
            temporary_path.unlink()


def _backup_dir(target: Path) -> Path:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    path = (
        target
        / ".myloop/private/upgrades"
        / f"{stamp}-{uuid4().hex[:8]}"
    )
    path.mkdir(parents=True, exist_ok=False)
    return path


def _rollback(
    target: Path,
    backup_dir: Path | None,
    applied: list[str],
    additions: list[dict[str, Any]],
) -> None:
    added_paths = {entry["path"] for entry in additions}
    for relative in reversed(applied):
        destination = target / relative
        backup = backup_dir / relative if backup_dir is not None else None
        if backup is not None and backup.is_file():
            _atomic_copy(backup, destination)
        elif relative in added_paths and destination.is_file():
            destination.unlink()


def _load_manifest(target: Path) -> dict[str, Any]:
    path = target / MANIFEST_RELATIVE
    if not path.is_file():
        return {"files": {}}
    manifest = WorkspaceStore.read_json(path)
    files = manifest.get("files")
    if not isinstance(files, dict) or not all(
        isinstance(key, str) and isinstance(value, str)
        for key, value in files.items()
    ):
        raise ValidationError("MyLoop install manifest is invalid")
    return manifest


def _write_manifest(target: Path, template: Path) -> None:
    files: dict[str, str] = {}
    for relative, source in _template_files(template, UPGRADE_COMPONENTS):
        destination = target / relative
        source_digest = file_digest(source)
        if (
            not _has_symlink_component(target, destination)
            and destination.is_file()
            and file_digest(destination) == source_digest
        ):
            files[relative] = source_digest
    store = WorkspaceStore(target)
    store.initialize()
    store.atomic_write_json(
        target / MANIFEST_RELATIVE,
        {
            "schema_version": 1,
            "created_at": utc_now(),
            "files": files,
        },
    )
