from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from myloop.doctor import report
from myloop.errors import PreflightError, ValidationError
from myloop.storage import WorkspaceStore


@dataclass(frozen=True)
class CodexLaunchPlan:
    mode: str
    run_id: str
    cwd: str
    command: list[str]
    staged_inputs: list[str]
    source_mounted: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "run_id": self.run_id,
            "cwd": self.cwd,
            "command": self.command,
            "staged_inputs": self.staged_inputs,
            "source_mounted": self.source_mounted,
        }


def prepare_strict_launch(
    *,
    root: Path,
    task_id: str,
    run_id: str,
    role: str,
    isolation_group_id: str,
    input_files: list[Path],
    output_schema: Path,
    prompt: str,
) -> CodexLaunchPlan:
    if role not in {"reviewer", "tester"}:
        raise ValidationError(
            "strict staged-session adapter currently supports Reviewer and Tester only"
        )
    store = WorkspaceStore(root)
    group_root = (
        store.control
        / "private"
        / task_id
        / isolation_group_id
        / "strict-session"
        / run_id
    )
    input_root = group_root / "input"
    scratch_root = group_root / "scratch"
    for directory in (group_root, input_root, scratch_root):
        directory.mkdir(parents=True, exist_ok=True)
        directory.chmod(0o700)
    staged: list[str] = []
    for source in input_files:
        resolved = source.resolve()
        if not resolved.is_file():
            raise ValidationError(f"strict input is not a file: {source}")
        if role == "tester":
            try:
                resolved.relative_to((store.control / "artifacts").resolve())
            except ValueError as exc:
                raise ValidationError(
                    "Tester strict input must be a sealed artifact projection"
                ) from exc
        destination = input_root / resolved.name
        if destination.exists():
            raise ValidationError(f"duplicate strict input name: {resolved.name}")
        shutil.copy2(resolved, destination)
        destination.chmod(0o400)
        staged.append(str(destination))
    schema_destination = group_root / "output.schema.json"
    shutil.copy2(output_schema.resolve(), schema_destination)
    schema_destination.chmod(0o400)
    command = [
        "codex",
        "exec",
        "--ephemeral",
        "--ignore-user-config",
        "--json",
        "--sandbox",
        "read-only" if role in {"reviewer", "tester"} else "workspace-write",
        "--output-schema",
        str(schema_destination),
        "--cd",
        str(group_root),
        prompt,
    ]
    return CodexLaunchPlan(
        mode="strict",
        run_id=run_id,
        cwd=str(group_root),
        command=command,
        staged_inputs=staged,
        source_mounted=False,
    )


def execute_codex_plan(root: Path, plan: CodexLaunchPlan) -> subprocess.CompletedProcess[str]:
    preflight = report(root, include_runtime=True)
    if preflight["overall_status"] != "ok":
        blockers = [
            check_id
            for check_id, value in preflight["checks"].items()
            if value["status"] == "blocker"
        ]
        raise PreflightError(
            "doctor blockers prevent actual Codex Agent execution",
            details={"blockers": blockers},
        )
    return subprocess.run(
        plan.command,
        cwd=plan.cwd,
        text=True,
        capture_output=True,
        check=False,
    )
