from __future__ import annotations

import os
import json
import re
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
    ".gitignore",
    "pyproject.toml",
    "ai-development-harness-master-prompt-ko.md",
    "src/myloop",
    "scripts/myloop",
    "scripts/myloop-hook",
    ".codex",
    ".agents/skills/myloop",
    ".agents/skills/myloop-init",
    ".agents/skills/myloop-goal",
    ".agents/skills/myloop-design",
    ".agents/skills/myloop-review",
    ".agents/skills/myloop-implement",
    ".agents/skills/myloop-test",
    ".agents/skills/myloop-artifacts",
    ".agents/skills/myloop-scope-control",
    ".agents/skills/ponytail",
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
    ".agents/skills/myloop-init",
    ".agents/skills/myloop-goal",
    ".agents/skills/myloop-design",
    ".agents/skills/myloop-review",
    ".agents/skills/myloop-implement",
    ".agents/skills/myloop-test",
    ".agents/skills/myloop-artifacts",
    ".agents/skills/myloop-scope-control",
    ".agents/skills/ponytail",
    ".myloop/workflows",
    ".myloop/policies",
    ".myloop/skills",
    ".myloop/schemas",
)

MANIFEST_RELATIVE = Path(".myloop/private/install-manifest.json")
INIT_SESSION_DIR = Path(".myloop/private/init-sessions")
_FACTS = ("purpose", "outcomes", "constraints", "commands")
_FACT_PATTERNS = {
    "purpose": re.compile(r"^(?:purpose|project purpose|목적)\s*:\s*(.+)$", re.I),
    "outcomes": re.compile(r"^(?:outcomes?|intended outcomes?|결과)\s*:\s*(.+)$", re.I),
    "constraints": re.compile(r"^(?:constraints?|working constraints?|제약)\s*:\s*(.+)$", re.I),
    "commands": re.compile(r"^(?:commands?|operational commands?|명령)\s*:\s*(.+)$", re.I),
}
_SECTION_FACTS = {
    "purpose": "purpose",
    "intended outcomes": "outcomes",
    "constraints": "constraints",
    "commands": "commands",
}
_MARKDOWN_HEADING = re.compile(
    r"^#{1,6}[ \t]+(.+?)(?:[ \t]+#+)?[ \t]*$"
)
_MARKDOWN_LIST_PREFIX = re.compile(r"^(?:[-*+]|\d+[.)])[ \t]+")


def initialize_project(
    target: Path,
    template: Path,
    *,
    resume: str | None = None,
    answers: Path | None = None,
    cancel: bool = False,
    interactive: bool = False,
) -> dict[str, Any]:
    target = target.resolve()
    template = template.resolve()
    target.mkdir(parents=True, exist_ok=True)
    agents = target / "AGENTS.md"
    if agents.is_symlink():
        raise ValidationError("init path contains a symlink: AGENTS.md")
    if agents.is_file() and resume is None and answers is None and not cancel:
        return {
            "status": "preserved_existing",
            "root": str(target),
            "copied": [],
            "evidence": {},
            "warnings": [],
        }
    _assert_runtime_boundary(target)
    if (answers is not None or cancel) and not resume:
        raise ValidationError("--answers and --cancel require --resume")
    if answers is not None and cancel:
        raise ValidationError("--answers and --cancel cannot be used together")
    facts, evidence = _research(target)
    store = WorkspaceStore(target)
    store.initialize()
    with store.lock("init"):
        session = _load_session(target, resume) if resume else _load_pending_session(target)
        if session and session["status"] == "completed":
            return session["result"]
        if session and session["status"] == "cancelled":
            raise ValidationError("cancelled init session cannot be resumed")
        if cancel:
            assert session is not None
            session["status"] = "cancelled"
            _save_session(target, session)
            return {"status": "cancelled", "root": str(target), "session_id": session["session_id"]}
        if answers is not None:
            assert session is not None
            _merge_answers(session["answers"], _read_answers(answers))
            session["status"] = "researching"
            _save_session(target, session)
        if session:
            facts.update(session["answers"])
            for key in session["answers"]:
                evidence[key] = [{"source": f"session:{session['session_id']}", "line": 0}]
        missing = [key for key in _FACTS if not facts.get(key)]
        copied = _project_init(target, template)
        if missing:
            if session is None:
                session = {"session_id": f"init-{uuid4().hex}", "status": "needs_input", "answers": {}}
            session["status"] = "needs_input"
            _save_session(target, session)
            result = _needs_input(target, session["session_id"], missing)
            if interactive:
                supplied = _prompt_answers(missing)
                if supplied is None:
                    session["status"] = "cancelled"
                    _save_session(target, session)
                    return {"status": "cancelled", "root": str(target), "session_id": session["session_id"]}
                _merge_answers(session["answers"], supplied)
                _save_session(target, session)
                facts.update(supplied)
                for key in supplied:
                    evidence[key] = [{"source": f"session:{session['session_id']}", "line": 0}]
                if any(not facts.get(key) for key in _FACTS):
                    return result
            else:
                return result
        result = _finish_init(target, facts, evidence, copied)
        if session:
            session["status"] = "completed"
            session["result"] = result
            _save_session(target, session)
        return result


def _project_init(target: Path, template: Path) -> list[str]:
    copied: list[str] = []
    for relative, source in _template_files(template, INIT_COMPONENTS):
        destination = _safe_destination(target, relative)
        if _has_symlink_component(target, destination):
            raise ValidationError(f"init path contains a symlink: {relative}")
        if destination.exists() or destination.is_symlink():
            continue
        if _copy_if_absent(source, destination):
            copied.append(relative)
    _write_manifest(target, template)
    return copied


def _finish_init(target: Path, facts: dict[str, str], evidence: dict[str, list[dict[str, Any]]], copied: list[str]) -> dict[str, Any]:
    agents = target / "AGENTS.md"
    if _has_symlink_component(target, agents):
        raise ValidationError("init path contains a symlink: AGENTS.md")
    status = "initialized"
    if agents.exists():
        status = "preserved_existing"
    else:
        body = _render_agents(facts, evidence).encode("utf-8")
        try:
            descriptor = os.open(agents, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        except FileExistsError:
            status = "preserved_existing"
        else:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(body)
                handle.flush()
                os.fsync(handle.fileno())
    warnings = _gitignore_warnings(target)

    return {"status": status, "root": str(target), "copied": copied, "evidence": evidence, "warnings": warnings}


def _gitignore_warnings(target: Path) -> list[str]:
    gitignore = target / ".gitignore"
    if gitignore.is_file() and ".myloop/private" not in gitignore.read_text(encoding="utf-8", errors="replace"):
        return ["preserved .gitignore does not exclude .myloop/private; add it manually"]
    return []


def _research(target: Path) -> tuple[dict[str, str], dict[str, list[dict[str, Any]]]]:
    facts: dict[str, str] = {}
    evidence: dict[str, list[dict[str, Any]]] = {}
    conflicts: set[str] = set()
    excluded = {".git", ".myloop", ".agents", ".codex", "node_modules", "vendor", "build", "dist", "__pycache__"}
    documents = 0
    total = 0
    candidates: list[Path] = []
    for path in sorted(target.rglob("*")):
        if any(part in excluded for part in path.relative_to(target).parts) or path.is_symlink() or not path.is_file():
            continue
        relative = path.relative_to(target)
        if len(relative.parts) > 3 or (path.suffix.lower() not in {".md", ".txt", ".toml", ".json", ".yaml", ".yml"} and path.name not in {"README", "README.md", "package.json", "pyproject.toml"}):
            continue
        candidates.append(path)
    for path in candidates[:64]:
        try:
            data = path.read_bytes()[:262144]
        except OSError:
            continue
        total += len(data)
        if total > 2 * 1024 * 1024:
            break
        text = data.decode("utf-8", errors="replace")
        section_key: str | None = None
        for line_no, line in enumerate(text.splitlines(), 1):
            stripped = line.strip()
            heading = _MARKDOWN_HEADING.fullmatch(stripped)
            if heading:
                section_key = _SECTION_FACTS.get(
                    heading.group(1).strip().casefold()
                )
                continue
            line_candidates: list[tuple[str, str]] = []
            for key, pattern in _FACT_PATTERNS.items():
                match = pattern.match(line.strip(" #-*\t"))
                if match and _valid_answer(key, match.group(1)):
                    line_candidates.append((key, match.group(1).strip()))
            if section_key and stripped and not line_candidates:
                value = _MARKDOWN_LIST_PREFIX.sub("", stripped).strip()
                if re.fullmatch(r"`[^`\r\n]+`", value):
                    value = value[1:-1].strip()
                if _valid_answer(section_key, value):
                    line_candidates.append((section_key, value))
            if section_key and stripped:
                section_key = None
            for key, value in line_candidates:
                if key not in conflicts:
                    item = {"source": path.relative_to(target).as_posix(), "line": line_no, "sha256": file_digest(path)}
                    if key in facts and facts[key] != value:
                        facts.pop(key)
                        evidence.setdefault(key, []).append(item)
                        conflicts.add(key)
                    elif key not in facts:
                        facts[key] = value
                        evidence[key] = [item]
        documents += 1
    return facts, evidence


def _read_answers(path: Path) -> dict[str, str]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValidationError(f"cannot load answers: {exc}") from exc
    if not isinstance(raw, dict):
        raise ValidationError("answers must be a JSON object")
    result: dict[str, str] = {}
    for key, value in raw.items():
        if key not in _FACTS or not isinstance(value, str) or not _valid_answer(key, value):
            raise ValidationError(f"invalid answer for {key}")
        result[key] = value.strip()
    return result


def _valid_answer(key: str, value: str) -> bool:
    return bool(value.strip()) and len(value) <= 4096 and not any(ord(char) < 32 and char not in "\t\n" for char in value) and (key != "commands" or "\n" not in value)


def _merge_answers(current: dict[str, str], supplied: dict[str, str]) -> None:
    current.update(supplied)


def _session_path(target: Path, session_id: str) -> Path:
    if not re.fullmatch(r"init-[0-9a-f]{32}", session_id):
        raise ValidationError("invalid init session id")
    return target / INIT_SESSION_DIR / f"{session_id}.json"


def _load_session(target: Path, session_id: str | None) -> dict[str, Any]:
    if session_id is None:
        raise ValidationError("missing init session id")
    return WorkspaceStore.read_json(_session_path(target, session_id))


def _load_pending_session(target: Path) -> dict[str, Any] | None:
    directory = target / INIT_SESSION_DIR
    if not directory.is_dir():
        return None
    for path in sorted(directory.glob("init-*.json")):
        if path.is_symlink() or not path.is_file():
            continue
        session = WorkspaceStore.read_json(path)
        if session.get("status") in {"needs_input", "researching"}:
            return session
    return None


def _save_session(target: Path, session: dict[str, Any]) -> None:
    path = _session_path(target, session["session_id"])
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.parent.chmod(0o700)
    WorkspaceStore(target).atomic_write_json(path, session, mode=0o600)


def _needs_input(target: Path, session_id: str, missing: list[str]) -> dict[str, Any]:
    questions = [{"category": key, "question": f"Provide the project {key}."} for key in missing]
    return {"status": "needs_input", "root": str(target), "session_id": session_id, "missing": missing, "questions": questions, "warnings": _gitignore_warnings(target)}


def _prompt_answers(missing: list[str]) -> dict[str, str] | None:
    # Kept deliberately small: non-interactive callers receive structured gaps.
    try:
        answers: dict[str, str] = {}
        for key in missing:
            value = input(f"{key} (:cancel to cancel): ").strip()
            if value == ":cancel":
                return None
            if not _valid_answer(key, value):
                raise ValidationError(f"invalid answer for {key}")
            answers[key] = value
    except (EOFError, KeyboardInterrupt):
        return None
    return answers


def _render_agents(facts: dict[str, str], evidence: dict[str, list[dict[str, Any]]]) -> str:
    labels = lambda key: ", ".join(f"{item['source']}:{item['line']}" for item in evidence[key])
    return "\n".join((
        "# AGENTS.md", "", f"## Purpose\n\n{facts['purpose']}", f"## Intended outcomes\n\n{facts['outcomes']}", f"## Working constraints\n\n{facts['constraints']}", f"## Operational commands\n\n{facts['commands']}", "## Evidence", "", *(f"- {key}: {labels(key)}" for key in _FACTS), "",
    ))


def _copy_if_absent(source: Path, destination: Path) -> bool:
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        descriptor = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    except FileExistsError:
        return False
    with os.fdopen(descriptor, "wb") as handle, source.open("rb") as input_file:
        shutil.copyfileobj(input_file, handle)
        handle.flush()
        os.fsync(handle.fileno())
    return True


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
