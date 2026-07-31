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
class NativeSpawnPlan:
    run_id: str
    agent_type: str
    model: str
    reasoning_effort: str
    fork_turns: str
    claim_id: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "agent_type": self.agent_type,
            "model": self.model,
            "reasoning_effort": self.reasoning_effort,
            "fork_turns": self.fork_turns,
            "claim_id": self.claim_id,
        }


@dataclass(frozen=True)
class CodexLaunchPlan:
    mode: str
    run_id: str
    cwd: str
    command: list[str]
    staged_inputs: list[str]
    source_mounted: bool
    model: str
    reasoning_effort: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "run_id": self.run_id,
            "cwd": self.cwd,
            "command": self.command,
            "staged_inputs": self.staged_inputs,
            "source_mounted": self.source_mounted,
            "model": self.model,
            "reasoning_effort": self.reasoning_effort,
        }


def prepare_native_spawn(*, root: Path, run_id: str) -> NativeSpawnPlan:
    run = WorkspaceStore(root).load_run(run_id)
    if run.get("status") != "QUEUED":
        raise ValidationError("native spawn requires a QUEUED Run")
    model = run.get("model")
    reasoning_effort = run.get("model_reasoning_effort")
    if not isinstance(model, str) or not isinstance(reasoning_effort, str):
        raise ValidationError("Run must pin model and reasoning effort before spawn")
    claim_id = run.get("launch_claim", {}).get("claim_id")
    if not isinstance(claim_id, str):
        raise ValidationError("native spawn requires a prepared launch claim")
    return NativeSpawnPlan(
        run_id=run_id,
        agent_type=run["role"],
        model=model,
        reasoning_effort=reasoning_effort,
        fork_turns="none",
        claim_id=claim_id,
    )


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
    run = store.load_run(run_id)
    if run.get("status") != "QUEUED":
        raise ValidationError("strict launch requires a QUEUED Run")
    if run.get("role") != role:
        raise ValidationError("strict launch role does not match the registered Run")
    if run.get("isolation_group_id") != isolation_group_id:
        raise ValidationError(
            "strict launch isolation group does not match the registered Run"
        )
    model = run.get("model")
    reasoning_effort = run.get("model_reasoning_effort")
    if not isinstance(model, str) or not isinstance(reasoning_effort, str):
        raise ValidationError("Run must pin model and reasoning effort before launch")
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
        "--model",
        model,
        "--config",
        f'model_reasoning_effort="{reasoning_effort}"',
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
        model=model,
        reasoning_effort=reasoning_effort,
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
