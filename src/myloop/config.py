from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from myloop.canonical import content_digest
from myloop.errors import ValidationError
from myloop.model_routing import validate_model_routing
from myloop.models import DelegationPolicy


def load_json_yaml(path: Path) -> dict[str, Any]:
    """Load the project's documented JSON-compatible YAML subset."""

    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ValidationError(f"configuration file is missing: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ValidationError(
            f"{path} must use JSON-compatible YAML: {exc.msg} at line {exc.lineno}"
        ) from exc
    if not isinstance(value, dict):
        raise ValidationError(f"configuration root must be an object: {path}")
    return value


def load_policy(root: Path) -> dict[str, Any]:
    document = load_json_yaml(root / ".myloop/policies/strict.yaml")
    policy = document.get("policy")
    if not isinstance(policy, dict):
        raise ValidationError("strict policy must contain a policy object")
    validate_policy(policy)
    return policy


def load_workflows(root: Path) -> dict[str, Any]:
    document = load_json_yaml(root / ".myloop/workflows/default.yaml")
    workflows = document.get("workflows")
    if not isinstance(workflows, dict):
        raise ValidationError("workflow configuration must contain a workflows object")
    default_profile = workflows.get("default_profile")
    profiles = workflows.get("profiles")
    if not isinstance(default_profile, str) or not default_profile:
        raise ValidationError("workflows.default_profile must be a non-empty string")
    if not isinstance(profiles, dict) or default_profile not in profiles:
        raise ValidationError("the default workflow profile must exist")
    for profile_id, profile in profiles.items():
        _validate_workflow_profile(profile_id, profile)
    return workflows


def _validate_workflow_profile(profile_id: str, profile: Any) -> None:
    if not isinstance(profile_id, str) or not profile_id:
        raise ValidationError("workflow profile id must be a non-empty string")
    if not isinstance(profile, dict):
        raise ValidationError(f"workflow profile must be an object: {profile_id}")
    stages = profile.get("stages")
    if not isinstance(stages, list) or not stages:
        raise ValidationError(f"workflow profile stages must be non-empty: {profile_id}")
    if (
        isinstance(profile.get("required_inputs", 0), bool)
        or not isinstance(profile.get("required_inputs", 0), int)
        or profile.get("required_inputs", 0) < 0
    ):
        raise ValidationError(f"workflow required_inputs is invalid: {profile_id}")
    outputs = profile.get("requested_outputs")
    if not isinstance(outputs, list) or not outputs or not all(
        isinstance(item, str) and item for item in outputs
    ):
        raise ValidationError(f"workflow requested_outputs is invalid: {profile_id}")
    stage_ids: list[str] = []
    for stage in stages:
        if not isinstance(stage, dict):
            raise ValidationError(f"workflow stage must be an object: {profile_id}")
        stage_id = stage.get("id")
        role = stage.get("role")
        completion = stage.get("completion")
        if not isinstance(stage_id, str) or not stage_id:
            raise ValidationError(f"workflow stage id is invalid: {profile_id}")
        if not isinstance(role, str) or not role:
            raise ValidationError(f"workflow stage role is invalid: {profile_id}")
        if not isinstance(completion, dict):
            raise ValidationError(f"workflow completion is missing: {profile_id}/{stage_id}")
        kind = completion.get("kind")
        if kind == "artifact_set":
            artifact_types = completion.get("artifact_types")
            if not isinstance(artifact_types, list) or not artifact_types or not all(
                isinstance(item, str) and item for item in artifact_types
            ):
                raise ValidationError(
                    f"workflow artifact completion is invalid: {profile_id}/{stage_id}"
                )
        elif kind == "gate":
            if completion.get("gate") not in {"review", "test"}:
                raise ValidationError(
                    f"workflow gate completion is invalid: {profile_id}/{stage_id}"
                )
        else:
            raise ValidationError(
                f"unknown workflow completion kind: {profile_id}/{stage_id}"
            )
        criteria = stage.get("required_criteria", [])
        if not isinstance(criteria, list) or any(
            item not in {"review", "test"} for item in criteria
        ):
            raise ValidationError(
                f"workflow criteria is invalid: {profile_id}/{stage_id}"
            )
        stage_ids.append(stage_id)
    if len(stage_ids) != len(set(stage_ids)):
        raise ValidationError(f"workflow stage ids must be unique: {profile_id}")


def validate_policy(policy: dict[str, Any]) -> None:
    required = {
        "id",
        "version",
        "execution",
        "delegation",
        "model_routing",
        "isolation",
        "gates",
    }
    missing = sorted(required - policy.keys())
    if missing:
        raise ValidationError("policy fields are missing", details={"missing": missing})

    delegation = DelegationPolicy.from_dict(policy["delegation"])
    if delegation.hard_max_active_agents_including_primary > 20:
        raise ValidationError("hard Agent limit may not exceed 20")
    if delegation.default_max_active_agents > 10:
        raise ValidationError("default active Agent target may not exceed 10")
    if delegation.max_depth > 2:
        raise ValidationError("delegation depth may not exceed 2")

    validate_model_routing(policy)

    for stage in ("review", "test"):
        execution = policy["execution"][stage]
        instances = execution["instances_per_input"]
        completed = execution["required_completed_reports"]
        passes = execution["required_passes"]
        if not (passes <= completed <= instances):
            raise ValidationError(
                f"invalid fan-out quorum for {stage}",
                details={
                    "required_passes": passes,
                    "required_completed_reports": completed,
                    "instances_per_input": instances,
                },
            )


def pinned_config(value: dict[str, Any]) -> dict[str, Any]:
    return {"value": value, "content_digest": content_digest(value)}
