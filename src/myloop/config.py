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
