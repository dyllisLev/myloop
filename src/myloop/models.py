from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import Any

from myloop.canonical import content_digest
from myloop.errors import PermissionDenied, ValidationError


class Role(StrEnum):
    OP = "op"
    DESIGNER = "designer"
    REVIEWER = "reviewer"
    DEVELOPER = "developer"
    TESTER = "tester"
    REPOSITORY_EXPLORER = "repository_explorer"
    DOCUMENTATION_RESEARCHER = "documentation_researcher"
    SECURITY_ANALYST = "security_analyst"
    IMPLEMENTATION_WORKER = "implementation_worker"
    TEST_WORKER = "test_worker"


def role_name(role: Role | str) -> str:
    return role.value if isinstance(role, Role) else role


def parse_role(value: str) -> Role | str:
    try:
        return Role(value)
    except ValueError:
        if not value or any(character.isspace() for character in value):
            raise ValidationError(f"invalid role name: {value!r}") from None
        return value


class RunStatus(StrEnum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    BLOCKED = "BLOCKED"
    FAILED = "FAILED"
    CANCEL_REQUESTED = "CANCEL_REQUESTED"
    CANCELLED = "CANCELLED"
    SUPERSEDED = "SUPERSEDED"
    TIMED_OUT = "TIMED_OUT"


TERMINAL_RUN_STATUSES = {
    RunStatus.COMPLETED,
    RunStatus.BLOCKED,
    RunStatus.FAILED,
    RunStatus.CANCELLED,
    RunStatus.SUPERSEDED,
    RunStatus.TIMED_OUT,
}


@dataclass(frozen=True)
class RoleDefinitionVersion:
    role: Role
    version: int
    permission_ceiling: "PermissionSet"


@dataclass(frozen=True)
class SkillVersion:
    exact_name: str
    version: str
    source_path: str
    content_digest: str


@dataclass(frozen=True)
class AgentProfileVersion:
    profile_id: str
    version: int
    role_definition: RoleDefinitionVersion
    developer_instructions_digest: str
    prompt_digest: str
    skill_bindings_digest: str
    permission_profile: "PermissionSet"
    delegation_policy_version: int

    @property
    def identity_digest(self) -> str:
        return content_digest(
            {
                "profile_id": self.profile_id,
                "version": self.version,
                "role": self.role_definition.role.value,
                "role_definition_version": self.role_definition.version,
                "role_permission_ceiling": self.role_definition.permission_ceiling.to_dict(),
                "developer_instructions_digest": self.developer_instructions_digest,
                "prompt_digest": self.prompt_digest,
                "skill_bindings_digest": self.skill_bindings_digest,
                "permission_profile": self.permission_profile.to_dict(),
                "delegation_policy_version": self.delegation_policy_version,
            }
        )


@dataclass
class AgentRun:
    run_id: str
    agent_profile_version: str
    role: Role | str
    parent_run_id: str | None
    isolation_group_id: str
    attempt: int
    supersedes_run_id: str | None
    context_envelope_digest: str
    workflow_version: int
    policy_version: int
    resolved_skill_set_digest: str
    target_artifact_digest: str | None
    status: RunStatus = RunStatus.QUEUED
    session_id: str | None = None
    codex_agent_id: str | None = None
    depth: int = 1
    model: str | None = None
    model_reasoning_effort: str | None = None
    model_tier: int = 0
    model_selection_source: str | None = None
    model_escalation_reason: str | None = None
    task_config_bundle_digest: str | None = None
    workflow_profile_digest: str | None = None
    policy_digest: str | None = None
    stage_id: str | None = None
    canonical: bool = True
    launch_claim: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["role"] = role_name(self.role)
        result["status"] = self.status.value
        return result

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "AgentRun":
        data = dict(value)
        data["role"] = parse_role(data["role"])
        data["status"] = RunStatus(data["status"])
        return cls(**data)


@dataclass(frozen=True)
class PermissionSet:
    allowed_tools: frozenset[str] = field(default_factory=frozenset)
    readable_roots: frozenset[str] = field(default_factory=frozenset)
    writable_roots: frozenset[str] = field(default_factory=frozenset)
    network_allowlist: frozenset[str] = field(default_factory=frozenset)
    credential_refs: frozenset[str] = field(default_factory=frozenset)

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "PermissionSet":
        return cls(
            allowed_tools=frozenset(value.get("allowed_tools", [])),
            readable_roots=frozenset(value.get("readable_roots", [])),
            writable_roots=frozenset(value.get("writable_roots", [])),
            network_allowlist=frozenset(value.get("network_allowlist", [])),
            credential_refs=frozenset(value.get("credential_refs", [])),
        )

    def to_dict(self) -> dict[str, list[str]]:
        return {
            "allowed_tools": sorted(self.allowed_tools),
            "readable_roots": sorted(self.readable_roots),
            "writable_roots": sorted(self.writable_roots),
            "network_allowlist": sorted(self.network_allowlist),
            "credential_refs": sorted(self.credential_refs),
        }

    def intersect(self, *others: "PermissionSet") -> "PermissionSet":
        values = (self, *others)
        return PermissionSet(
            allowed_tools=frozenset.intersection(
                *(entry.allowed_tools for entry in values)
            ),
            readable_roots=frozenset.intersection(
                *(entry.readable_roots for entry in values)
            ),
            writable_roots=frozenset.intersection(
                *(entry.writable_roots for entry in values)
            ),
            network_allowlist=frozenset.intersection(
                *(entry.network_allowlist for entry in values)
            ),
            credential_refs=frozenset.intersection(
                *(entry.credential_refs for entry in values)
            ),
        )

    def assert_subset_of(self, parent: "PermissionSet") -> None:
        fields = (
            "allowed_tools",
            "readable_roots",
            "writable_roots",
            "network_allowlist",
            "credential_refs",
        )
        expanded = [
            name
            for name in fields
            if not getattr(self, name).issubset(getattr(parent, name))
        ]
        if expanded:
            raise PermissionDenied(
                "child permission exceeds parent envelope",
                details={"expanded_fields": expanded},
            )


@dataclass(frozen=True)
class DelegationPolicy:
    hard_max_active_agents_including_primary: int
    default_max_active_agents: int
    max_depth: int
    default_max_children_per_agent: int
    role_limits: dict[str, dict[str, int]]

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "DelegationPolicy":
        return cls(**value)

    def validate_request(
        self,
        *,
        active_spawned: int,
        requested_depth: int,
        existing_children: int,
        role: str,
    ) -> None:
        if active_spawned + 1 + 1 > self.hard_max_active_agents_including_primary:
            raise ValidationError("active Agent hard limit would be exceeded")
        if requested_depth > self.max_depth:
            raise ValidationError("delegation depth exceeds policy")
        role_limit = self.role_limits.get(role, {}).get(
            "max_helpers_per_instance", self.default_max_children_per_agent
        )
        if existing_children + 1 > role_limit:
            raise ValidationError("role helper limit would be exceeded")


def stable_dataclass_digest(value: object) -> str:
    return content_digest(asdict(value))
