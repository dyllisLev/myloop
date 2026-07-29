from __future__ import annotations

from typing import Any

from myloop.canonical import content_digest
from myloop.errors import ValidationError


ARTIFACT_REQUIRED: dict[str, set[str]] = {
    "ImportedArtifact": {
        "source_name",
        "media_type",
        "source_digest",
        "encoding",
        "data",
    },
    "TaskBaseline": {"task_id", "request_text", "requirements", "scope_version"},
    "DesignArtifact": {
        "task_baseline_digest",
        "requirements_traceability",
        "design",
    },
    "VerificationContract": {"contract_items", "design_artifact_digest"},
    "ReferenceManifest": {"references", "design_artifact_digest"},
    "ReviewCriteria": {"criteria", "frozen_at", "task_baseline_digest"},
    "ReviewAssignment": {
        "run_id",
        "isolation_group_id",
        "target_artifact_digest",
    },
    "ReviewReport": {
        "run_id",
        "run_status",
        "target_artifact_digest",
        "criteria_coverage",
        "findings",
        "recommendation",
    },
    "FindingEligibilityEvaluation": {
        "finding_id",
        "eligible",
        "reasons",
        "finding_digest",
    },
    "FindingChallenge": {"challenge_id", "finding_id", "reason", "evidence"},
    "ChangeRequest": {
        "request_id",
        "source_finding_id",
        "proposed_requirement",
        "blocks_current_scope",
        "status",
    },
    "ReworkRequest": {"target_stage", "eligible_finding_ids", "target_digest"},
    "TestCriteria": {
        "criteria",
        "public_acceptance_contract",
        "frozen_at",
        "task_baseline_digest",
    },
    "TestAssignment": {
        "run_id",
        "isolation_group_id",
        "environment_id",
        "target_artifact_digest",
    },
    "TestTargetDescriptor": {
        "target_implementation_digest",
        "executable_target_type",
        "entrypoint_or_endpoint_contract",
    },
    "TestPlanSeed": {
        "task_id",
        "isolation_group_id",
        "test_criteria_digest",
        "private_test_plan_seed",
    },
    "ImplementationManifest": {
        "source_base_digest",
        "design_artifact_digest",
        "changed_file_manifest",
        "source_content_digest",
        "build_commands",
        "build_output_digest",
        "executable_target_type",
        "entrypoint_or_endpoint_contract",
        "implemented_requirement_ids",
        "unit_test_summary",
        "static_analysis_summary",
        "known_deviations",
    },
    "TestEnvironmentManifest": {
        "environment_id",
        "isolation_group_id",
        "target_implementation_digest",
        "endpoint_or_cli_contract",
        "initial_state_digest",
        "credential_ref",
        "reset_strategy",
        "allowed_network_targets",
        "environment_digest",
    },
    "TestReport": {
        "run_id",
        "run_status",
        "target_artifact_digest",
        "criteria_coverage",
        "test_cases",
        "findings",
        "recommendation",
    },
    "GateEvaluation": {
        "gate_type",
        "decision",
        "target_artifact_digest",
        "report_ids",
        "eligible_blocking_finding_ids",
        "reasons",
    },
    "CompletionReport": {
        "task_id",
        "task_baseline_digest",
        "workflow_profile_id",
        "requested_outputs",
        "output_artifacts",
    },
    "AgentRunEvaluation": {"run_id", "metrics"},
    "AuditEvent": {"audit_event_id", "event_type", "created_at"},
    "ResolvedSkillSet": {
        "run_id",
        "role",
        "task_domains",
        "required_skills",
        "conditional_skills",
        "selected_skills",
        "disabled_conflicting_skills",
        "unresolved_capabilities",
        "resolution_policy_version",
        "resolved_skill_set_digest",
    },
    "ContextEnvelope": {
        "envelope_id",
        "run_id",
        "role",
        "agent_profile_version",
        "isolation_group_id",
        "task_id",
        "workflow_stage",
        "input_artifact_ids",
        "input_artifact_digests",
        "criteria_digest",
        "allowed_tools",
        "readable_roots",
        "writable_roots",
        "network_allowlist",
        "credential_refs",
        "forbidden_information_classes",
        "expected_output_schema",
        "delegation_budget",
        "envelope_digest",
    },
    "RunOutcome": {
        "run_id",
        "run_status",
        "target_artifact_digest",
        "output_artifact_ids",
        "blocking_reason",
        "capability_denied",
        "recommendation",
    },
}


def validate_artifact_content(artifact_type: str, content: dict[str, Any]) -> None:
    required = ARTIFACT_REQUIRED.get(artifact_type)
    if required is None:
        raise ValidationError(f"unknown artifact type: {artifact_type}")
    missing = sorted(required - content.keys())
    if missing:
        raise ValidationError(
            f"{artifact_type} fields are missing", details={"missing": missing}
        )
    if artifact_type == "TaskBaseline":
        _validate_id_list(content["requirements"], "requirement_id")
    elif artifact_type == "ImportedArtifact":
        if content["encoding"] != "base64":
            raise ValidationError("ImportedArtifact encoding must be base64")
    elif artifact_type in {"ReviewCriteria", "TestCriteria"}:
        _validate_id_list(content["criteria"], "criteria_id")
    elif artifact_type in {"ReviewReport", "TestReport"}:
        if content["run_status"] not in {"completed", "blocked", "failed", "cancelled"}:
            raise ValidationError("report run_status is invalid")
        for finding in content["findings"]:
            validate_finding(finding)
    elif artifact_type == "TestEnvironmentManifest":
        if content["environment_digest"] != content_digest(
            {
                key: value
                for key, value in content.items()
                if key != "environment_digest"
            }
        ):
            raise ValidationError("test environment digest mismatch")


def _validate_id_list(values: Any, id_field: str) -> None:
    if not isinstance(values, list) or not values:
        raise ValidationError(f"{id_field} collection must be a non-empty list")
    identifiers: list[str] = []
    for value in values:
        if not isinstance(value, dict) or not isinstance(value.get(id_field), str):
            raise ValidationError(f"every item must contain {id_field}")
        identifiers.append(value[id_field])
    if len(identifiers) != len(set(identifiers)):
        raise ValidationError(f"duplicate {id_field}")


FINDING_REQUIRED = {
    "finding_id",
    "finding_type",
    "authority_refs",
    "target_artifact_digest",
    "artifact_locations",
    "severity",
    "confidence",
    "evidence",
    "demonstrated_violation",
    "impact",
    "correction_condition",
    "scope_delta",
    "blocking_recommendation",
}


def validate_finding(finding: dict[str, Any]) -> None:
    missing = sorted(FINDING_REQUIRED - finding.keys())
    if missing:
        raise ValidationError("finding fields are missing", details={"missing": missing})
    if finding["finding_type"] not in {
        "requirement_violation",
        "mandatory_policy_violation",
        "contract_ambiguity",
        "implementation_defect",
        "environment_blocked",
        "exploratory_observation",
        "optional_improvement",
        "scope_change_request",
    }:
        raise ValidationError("finding_type is invalid")
    if finding["severity"] not in {
        "info",
        "minor",
        "major",
        "critical",
        "blocker",
    }:
        raise ValidationError("finding severity is invalid")
    if finding["scope_delta"] not in {
        "none",
        "required",
        "optional",
        "new_requirement",
    }:
        raise ValidationError("finding scope_delta is invalid")


def validate_envelope(document: dict[str, Any]) -> None:
    if not isinstance(document.get("artifact"), dict):
        raise ValidationError("artifact metadata is missing")
    if not isinstance(document.get("content"), dict):
        raise ValidationError("artifact content is missing")
    metadata = document["artifact"]
    metadata_required = {
        "artifact_id",
        "logical_artifact_id",
        "artifact_type",
        "version",
        "producer_kind",
        "producer_role",
        "producer_run_id",
        "content_digest",
        "parent_artifact_ids",
        "target_artifact_id",
        "target_artifact_digest",
        "schema_version",
        "created_at",
    }
    missing = sorted(metadata_required - metadata.keys())
    if missing:
        raise ValidationError("artifact metadata fields are missing", details=missing)
    validate_artifact_content(metadata["artifact_type"], document["content"])
    actual = content_digest(document["content"])
    if metadata["content_digest"] != actual:
        raise ValidationError(
            "artifact content digest mismatch",
            details={"expected": metadata["content_digest"], "actual": actual},
        )
