from __future__ import annotations

import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from myloop.models import AgentRun, Role
from myloop.storage import WorkspaceStore
from myloop.workflow import WorkflowService


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class RepositoryFixture:
    def __init__(self) -> None:
        self.temporary = TemporaryDirectory()
        self.root = Path(self.temporary.name)
        for relative in (
            ".myloop/policies",
            ".myloop/workflows",
            ".myloop/schemas",
        ):
            shutil.copytree(PROJECT_ROOT / relative, self.root / relative)
        WorkspaceStore(self.root).initialize()

    def close(self) -> None:
        self.temporary.cleanup()

    def task(self, task_id: str = "task-test") -> dict[str, Any]:
        return WorkflowService(self.root).create_task(
            "Implement the frozen requirement.", task_id=task_id
        )


def run_fixture(
    *,
    run_id: str,
    role: Role,
    group: str,
    status: str = "QUEUED",
    depth: int = 1,
    parent: str | None = None,
    target: str | None = "sha256:" + "a" * 64,
) -> AgentRun:
    from myloop.models import RunStatus

    return AgentRun(
        run_id=run_id,
        agent_profile_version="profile-v1",
        role=role,
        parent_run_id=parent,
        isolation_group_id=group,
        attempt=1,
        supersedes_run_id=None,
        context_envelope_digest="sha256:" + "b" * 64,
        workflow_version=1,
        policy_version=1,
        resolved_skill_set_digest="sha256:" + "c" * 64,
        target_artifact_digest=target,
        status=RunStatus(status),
        depth=depth,
    )


def finding_fixture(
    *,
    finding_id: str = "F-1",
    finding_type: str = "implementation_defect",
    authority_refs: list[str] | None = None,
    severity: str = "major",
    scope_delta: str = "none",
    blocking: bool = True,
    prescribes: bool = False,
    test_only: bool = False,
) -> dict[str, Any]:
    return {
        "finding_id": finding_id,
        "finding_type": finding_type,
        "authority_refs": authority_refs or ["REQ-1"],
        "target_artifact_digest": "sha256:" + "d" * 64,
        "artifact_locations": ["output"],
        "severity": severity,
        "confidence": "high",
        "evidence": {"actual": "bad", "expected": "good"},
        "demonstrated_violation": "Observed bad instead of good.",
        "impact": "The frozen outcome is not met.",
        "correction_condition": "The frozen outcome is met.",
        "scope_delta": scope_delta,
        "blocking_recommendation": blocking,
        "prescribes_implementation": prescribes,
        "test_only_product_logic": test_only,
    }
