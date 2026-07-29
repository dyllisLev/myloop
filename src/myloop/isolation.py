from __future__ import annotations

from pathlib import Path
from typing import Any
from uuid import uuid4

from myloop.canonical import content_digest
from myloop.errors import PermissionDenied, ValidationError
from myloop.models import PermissionSet
from myloop.storage import WorkspaceStore, safe_component


FORBIDDEN_BY_ROLE = {
    "reviewer": [
        "peer_report",
        "peer_scratch",
        "peer_helper_output",
        "peer_credential",
        "designer_transcript",
    ],
    "developer": [
        "reviewer_transcript",
        "review_report",
        "tester_transcript",
        "private_test_plan_seed",
    ],
    "implementation_worker": [
        "reviewer_transcript",
        "review_report",
        "tester_transcript",
        "private_test_plan_seed",
    ],
    "tester": [
        "product_source",
        "git_diff",
        "commit_message",
        "developer_transcript",
        "developer_self_test",
        "review_report",
        "peer_test_report",
    ],
}

DEVELOPMENT_ROLES = {"developer", "implementation_worker"}

READ_ONLY_ROLES = {
    "designer",
    "reviewer",
    "tester",
    "repository_explorer",
    "documentation_researcher",
    "security_analyst",
    "test_worker",
}


def validate_role_input_artifacts(
    *, role: str, input_artifacts: list[dict[str, Any]]
) -> None:
    if role not in DEVELOPMENT_ROLES:
        return
    for artifact in input_artifacts:
        artifact_type = artifact.get("artifact_type")
        if not isinstance(artifact_type, str):
            raise ValidationError(
                "Development input artifact metadata must include artifact_type"
            )
        if artifact_type == "ReviewReport":
            raise PermissionDenied(
                "Development roles may not receive raw ReviewReport artifacts"
            )
        if artifact_type == "ReworkRequest":
            content = artifact.get("content")
            if not isinstance(content, dict):
                raise ValidationError(
                    "ReworkRequest input metadata must include sealed content"
                )
            if content.get("target_stage") != "development":
                raise PermissionDenied(
                    "Development roles may receive only development-targeted "
                    "ReworkRequest artifacts"
                )


def validate_role_permission(
    *,
    role: str,
    permission: PermissionSet,
    product_root: Path,
    group_private_root: Path | None = None,
) -> None:
    product = product_root.resolve()
    control = (product / ".myloop").resolve()
    private = (control / "private").resolve()
    if role in READ_ONLY_ROLES and permission.writable_roots:
        raise PermissionDenied(f"Role {role} is read-only")
    if role == "op":
        for root in permission.writable_roots:
            candidate = Path(root).expanduser().resolve()
            if candidate != control and control not in candidate.parents:
                raise PermissionDenied("OP may write only under .myloop")
    if role in {"developer", "implementation_worker"}:
        for root in (*permission.readable_roots, *permission.writable_roots):
            candidate = Path(root).expanduser().resolve()
            if candidate == private or private in candidate.parents:
                raise PermissionDenied(
                    "Developer permission may not expose private validation data"
                )
        for root in permission.writable_roots:
            candidate = Path(root).expanduser().resolve()
            if candidate != product and product not in candidate.parents:
                raise PermissionDenied("Developer writable root escapes product repository")
    if role in {"reviewer", "tester", "test_worker"} and group_private_root:
        group_root = group_private_root.resolve()
        for root in permission.readable_roots:
            candidate = Path(root).expanduser().resolve()
            if candidate != group_root and group_root not in candidate.parents:
                raise PermissionDenied(
                    f"Role {role} readable root escapes its staged group"
                )


def build_context_envelope(
    *,
    run_id: str,
    role: str,
    agent_profile_version: str,
    isolation_group_id: str,
    task_id: str,
    workflow_stage: str,
    input_artifacts: list[dict[str, Any]],
    criteria_digest: str | None,
    permission: PermissionSet,
    expected_output_schema: str,
    delegation_budget: dict[str, int],
    product_root: Path,
) -> dict[str, Any]:
    product = product_root.resolve()
    validate_role_input_artifacts(role=role, input_artifacts=input_artifacts)
    validate_role_permission(
        role=role,
        permission=permission,
        product_root=product,
        group_private_root=(
            product / ".myloop" / "private" / task_id / isolation_group_id
            if isolation_group_id
            else None
        ),
    )
    if role == "tester":
        for root in permission.readable_roots:
            candidate = Path(root).expanduser().resolve()
            if candidate == product or product in candidate.parents:
                raise PermissionDenied("Tester context may not expose product source")
    if role in {"reviewer", "tester"} and not isolation_group_id:
        raise ValidationError("verification runs require an isolation group")
    envelope = {
        "envelope_id": f"env-{uuid4().hex[:16]}",
        "run_id": run_id,
        "role": role,
        "agent_profile_version": agent_profile_version,
        "isolation_group_id": isolation_group_id,
        "task_id": task_id,
        "workflow_stage": workflow_stage,
        "input_artifact_ids": [item["artifact_id"] for item in input_artifacts],
        "input_artifact_digests": [
            item["content_digest"] for item in input_artifacts
        ],
        "criteria_digest": criteria_digest,
        **permission.to_dict(),
        "forbidden_information_classes": [
            *(
                ["goal_objective", "sibling_goal_task_data"]
                if role != "op"
                else []
            ),
            *FORBIDDEN_BY_ROLE.get(role, []),
        ],
        "expected_output_schema": expected_output_schema,
        "delegation_budget": delegation_budget,
    }
    envelope["envelope_digest"] = content_digest(envelope)
    return envelope


def assert_group_access(
    *, requester_group_id: str, artifact_group_id: str, parent_group_id: str | None
) -> None:
    allowed = {requester_group_id}
    if parent_group_id:
        allowed.add(parent_group_id)
    if artifact_group_id not in allowed:
        raise PermissionDenied("cross-group artifact access is denied")


def prepare_private_group(
    root: Path, task_id: str, isolation_group_id: str
) -> dict[str, str]:
    store = WorkspaceStore(root)
    base = store.control / "private" / task_id / isolation_group_id
    scratch = base / "scratch"
    evidence = base / "evidence"
    for path in (base, scratch, evidence):
        path.mkdir(parents=True, exist_ok=True)
        path.chmod(0o700)
    return {
        "private_root": str(base.resolve()),
        "scratch_root": str(scratch.resolve()),
        "evidence_root": str(evidence.resolve()),
    }


def build_test_environment_manifest(
    *,
    environment_id: str,
    isolation_group_id: str,
    target_implementation_digest: str,
    endpoint_or_cli_contract: dict[str, Any],
    initial_state_digest: str,
    credential_ref: str,
    reset_strategy: str,
    allowed_network_targets: list[str],
) -> dict[str, Any]:
    manifest = {
        "environment_id": environment_id,
        "isolation_group_id": isolation_group_id,
        "target_implementation_digest": target_implementation_digest,
        "endpoint_or_cli_contract": endpoint_or_cli_contract,
        "initial_state_digest": initial_state_digest,
        "credential_ref": credential_ref,
        "reset_strategy": reset_strategy,
        "allowed_network_targets": sorted(allowed_network_targets),
    }
    manifest["environment_digest"] = content_digest(manifest)
    return manifest


class SealedReportVault:
    """Keep peer reports private until every expected group has sealed one."""

    def __init__(
        self, root: Path, task_id: str, report_kind: str, round_id: str = "round-1"
    ) -> None:
        if report_kind not in {"review", "test"}:
            raise ValidationError("report kind must be review or test")
        self.store = WorkspaceStore(root)
        self.task_id = task_id
        self.report_kind = report_kind
        self.round_id = safe_component(round_id, "seal round")

    def _path(self, group_id: str) -> Path:
        return (
            self.store.control
            / "private"
            / self.task_id
            / group_id
            / "sealed"
            / self.report_kind
            / f"{self.round_id}.json"
        )

    def seal(self, group_id: str, report: dict[str, Any]) -> None:
        path = self._path(group_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.parent.chmod(0o700)
        self.store.exclusive_write_json(path, report)

    def read_own(self, requester_group_id: str, owner_group_id: str) -> dict[str, Any]:
        if requester_group_id != owner_group_id:
            raise PermissionDenied("peer report is sealed")
        return self.store.read_json(self._path(owner_group_id))

    def release(self, expected_group_ids: set[str]) -> list[dict[str, Any]]:
        missing = sorted(
            group_id
            for group_id in expected_group_ids
            if not self._path(group_id).is_file()
        )
        if missing:
            raise PermissionDenied(
                "peer reports remain sealed until all groups finish",
                details={"missing_groups": missing},
            )
        return [
            self.store.read_json(self._path(group_id))
            for group_id in sorted(expected_group_ids)
        ]
