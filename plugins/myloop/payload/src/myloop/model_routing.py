from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from myloop.errors import ValidationError
from myloop.models import Role, role_name


@dataclass(frozen=True)
class ModelSelection:
    model: str
    reasoning_effort: str
    tier: int
    source: str
    escalation_reason: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "model": self.model,
            "model_reasoning_effort": self.reasoning_effort,
            "model_tier": self.tier,
            "model_selection_source": self.source,
            "model_escalation_reason": self.escalation_reason,
        }


def validate_model_routing(policy: dict[str, Any]) -> None:
    routing = policy.get("model_routing")
    if not isinstance(routing, dict):
        raise ValidationError("policy must define model_routing")

    models = routing.get("available_models")
    efforts = routing.get("available_reasoning_efforts")
    if not isinstance(models, list) or not models or not all(
        isinstance(item, str) and item for item in models
    ):
        raise ValidationError("model_routing.available_models must be non-empty")
    if not isinstance(efforts, list) or not efforts or not all(
        isinstance(item, str) and item for item in efforts
    ):
        raise ValidationError(
            "model_routing.available_reasoning_efforts must be non-empty"
        )

    _validate_tier(routing.get("op"), models=models, efforts=efforts, label="op")

    role_routes = routing.get("roles")
    if not isinstance(role_routes, dict):
        raise ValidationError("model_routing.roles must be an object")
    expected_roles = {role.value for role in Role if role is not Role.OP}
    missing_roles = sorted(expected_roles - role_routes.keys())
    if missing_roles:
        raise ValidationError(
            "model routing is missing roles", details={"missing": missing_roles}
        )
    for role in role_routes:
        route = role_routes[role]
        tiers = route.get("tiers") if isinstance(route, dict) else None
        if not isinstance(tiers, list) or not tiers:
            raise ValidationError(f"model routing tiers are missing for {role}")
        seen: set[tuple[str, str]] = set()
        for index, tier in enumerate(tiers):
            model, effort = _validate_tier(
                tier,
                models=models,
                efforts=efforts,
                label=f"{role}.tiers[{index}]",
            )
            identity = (model, effort)
            if identity in seen:
                raise ValidationError(f"duplicate model tier for {role}")
            seen.add(identity)

    escalation = routing.get("escalation")
    if not isinstance(escalation, dict):
        raise ValidationError("model_routing.escalation must be an object")
    if escalation.get("authorized_role") != Role.OP.value:
        raise ValidationError("only OP may authorize model escalation")
    if escalation.get("require_reason") is not True:
        raise ValidationError("model escalation must require a reason")
    reasons = escalation.get("allowed_reasons")
    if not isinstance(reasons, list) or not reasons or not all(
        isinstance(item, str) and item for item in reasons
    ):
        raise ValidationError("model escalation reasons must be non-empty")


def select_model(
    policy: dict[str, Any],
    *,
    role: Role | str,
    tier: int = 0,
    escalation_reason: str | None = None,
) -> ModelSelection:
    validate_model_routing(policy)
    routing = policy["model_routing"]
    name = role_name(role)
    if name == Role.OP.value:
        if tier != 0 or escalation_reason is not None:
            raise ValidationError("OP model is fixed by project policy")
        selected = routing["op"]
        return ModelSelection(
            model=selected["model"],
            reasoning_effort=selected["reasoning_effort"],
            tier=0,
            source="project_default",
            escalation_reason=None,
        )

    route = routing["roles"].get(name)
    if not isinstance(route, dict):
        raise ValidationError(
            f"model routing is missing role {name}",
            details={"available_roles": sorted(routing["roles"])},
        )
    tiers = route["tiers"]
    if isinstance(tier, bool) or not isinstance(tier, int) or tier < 0:
        raise ValidationError("model tier must be a non-negative integer")
    if tier >= len(tiers):
        raise ValidationError(
            f"model tier exceeds the approved range for {name}",
            details={"requested_tier": tier, "maximum_tier": len(tiers) - 1},
        )

    if tier == 0:
        if escalation_reason is not None:
            raise ValidationError(
                "default model tier must not include an escalation reason"
            )
        source = "role_default"
    else:
        allowed_reasons = set(routing["escalation"]["allowed_reasons"])
        if escalation_reason not in allowed_reasons:
            raise ValidationError(
                "OP model escalation requires an approved reason",
                details={"allowed_reasons": sorted(allowed_reasons)},
            )
        source = "op_escalation"

    selected = tiers[tier]
    return ModelSelection(
        model=selected["model"],
        reasoning_effort=selected["reasoning_effort"],
        tier=tier,
        source=source,
        escalation_reason=escalation_reason,
    )


def _validate_tier(
    value: Any,
    *,
    models: list[str],
    efforts: list[str],
    label: str,
) -> tuple[str, str]:
    if not isinstance(value, dict):
        raise ValidationError(f"model routing tier must be an object: {label}")
    model = value.get("model")
    effort = value.get("reasoning_effort")
    if model not in models:
        raise ValidationError(
            f"model routing tier uses an unavailable model: {label}",
            details={"model": model},
        )
    if effort not in efforts:
        raise ValidationError(
            f"model routing tier uses an unavailable reasoning effort: {label}",
            details={"reasoning_effort": effort},
        )
    return model, effort
