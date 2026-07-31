from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from myloop.canonical import content_digest
from myloop.errors import ValidationError
from myloop.schemas import validate_finding


NON_BLOCKING_TYPES = {
    "exploratory_observation",
    "optional_improvement",
    "scope_change_request",
    "environment_blocked",
}
SEVERITY_RANK = {"info": 0, "minor": 1, "major": 2, "critical": 3, "blocker": 4}


def evaluate_finding(
    finding: dict[str, Any],
    *,
    frozen_authority_refs: set[str],
    fail_on_severity: set[str],
    non_blocking_absences: set[str] | None = None,
) -> dict[str, Any]:
    validate_finding(finding)
    reasons: list[str] = []
    valid_refs = sorted(set(finding["authority_refs"]) & frozen_authority_refs)
    if not valid_refs:
        reasons.append("no_valid_authority_reference")
    if not finding["demonstrated_violation"]:
        reasons.append("violation_not_demonstrated")
    if finding["finding_type"] in NON_BLOCKING_TYPES:
        reasons.append("non_blocking_finding_type")
    if finding["scope_delta"] in {"optional", "new_requirement"}:
        reasons.append("outside_frozen_scope")
    if not finding["correction_condition"]:
        reasons.append("missing_outcome_correction_condition")
    if finding.get("prescribes_implementation", False):
        reasons.append("implementation_prescription")
    if finding.get("test_only_product_logic", False):
        reasons.append("test_only_product_logic")
    if finding["severity"] not in fail_on_severity:
        reasons.append("below_blocking_severity")
    if not finding["blocking_recommendation"]:
        reasons.append("not_recommended_as_blocking")
    absence = finding.get("absence_category")
    if absence and absence in (non_blocking_absences or set()):
        reasons.append("maturity_not_required")
    eligible = not reasons
    evaluation = {
        "finding_id": finding["finding_id"],
        "eligible": eligible,
        "reasons": reasons,
        "valid_authority_refs": valid_refs,
        "finding_digest": content_digest(finding),
    }
    return evaluation


@dataclass(frozen=True)
class GateResult:
    gate_type: str
    decision: str
    target_artifact_digest: str
    report_ids: list[str]
    eligible_blocking_finding_ids: list[str]
    reasons: list[str]
    finding_evaluations: list[dict[str, Any]]
    accepted_report_slots: list[dict[str, Any]] | None = None
    rejected_reports: list[dict[str, Any]] | None = None
    distinct_run_ids: list[str] | None = None
    distinct_isolation_group_ids: list[str] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "gate_type": self.gate_type,
            "decision": self.decision,
            "target_artifact_digest": self.target_artifact_digest,
            "report_ids": self.report_ids,
            "eligible_blocking_finding_ids": self.eligible_blocking_finding_ids,
            "reasons": self.reasons,
            "finding_evaluations": self.finding_evaluations,
            "accepted_report_slots": self.accepted_report_slots or [],
            "rejected_reports": self.rejected_reports or [],
            "distinct_run_ids": self.distinct_run_ids or [],
            "distinct_isolation_group_ids": self.distinct_isolation_group_ids or [],
        }


def evaluate_gate(
    *,
    gate_type: str,
    reports: list[dict[str, Any]],
    target_artifact_digest: str,
    required_criteria_ids: set[str],
    frozen_authority_refs: set[str],
    instances_per_input: int,
    required_completed_reports: int,
    required_passes: int,
    fail_on_severity: set[str],
    registered_runs: dict[str, dict[str, Any]] | None = None,
    assignments: dict[str, dict[str, Any]] | None = None,
    task_config_bundle_digest: str | None = None,
    non_blocking_absences: set[str] | None = None,
) -> GateResult:
    if gate_type not in {"review", "test"}:
        raise ValidationError("gate_type must be review or test")
    if not (required_passes <= required_completed_reports <= instances_per_input):
        raise ValidationError("invalid gate quorum")
    reasons: list[str] = []
    rejected: list[dict[str, Any]] = []
    accepted_slots: list[dict[str, Any]] = []
    seen_runs: set[str] = set()
    seen_groups: set[str] = set()
    active_reports = [
        report
        for report in reports
        if report.get("run_status") not in {"superseded", "cancelled"}
    ]
    if registered_runs is not None:
        canonical_reports = []
        for report in active_reports:
            run_id = report.get("run_id")
            run = registered_runs.get(str(run_id))
            reason = None
            if not run: reason = "unknown_run"
            elif not run.get("canonical", True): reason = "noncanonical_run"
            elif run.get("status") in {"SUPERSEDED", "CANCELLED"}: reason = "inactive_run"
            elif report.get("producer_run_id", run_id) != run_id: reason = "producer_run_mismatch"
            elif report.get("metadata_producer_run_id", run_id) != run_id: reason = "metadata_producer_run_mismatch"
            elif run.get("role") != ("reviewer" if gate_type == "review" else "tester"): reason = "run_role_mismatch"
            elif run.get("status") not in {"COMPLETED", "RUNNING", "BLOCKED", "FAILED"}: reason = "run_status_mismatch"
            elif run.get("target_artifact_digest") != report.get("target_artifact_digest"): reason = "run_target_mismatch"
            elif task_config_bundle_digest and run.get("task_config_bundle_digest") != task_config_bundle_digest: reason = "config_binding_mismatch"
            elif assignments is not None and (not assignments.get(str(run_id)) or assignments[str(run_id)].get("expected_report_artifact_id") not in {None, report.get("artifact_id"), report.get("report_id")}): reason = "assignment_mismatch"
            group = run.get("isolation_group_id") if run else None
            if not reason and (run_id in seen_runs or group in seen_groups): reason = "duplicate_run_or_group"
            if reason:
                rejected.append({"report_id": report.get("report_id"), "reason": reason})
            else:
                seen_runs.add(str(run_id)); seen_groups.add(str(group)); canonical_reports.append(report)
                accepted_slots.append({"run_id": run_id, "isolation_group_id": group, "report_id": report.get("report_id")})
        active_reports = canonical_reports
    report_ids = [str(report.get("report_id", report.get("run_id"))) for report in active_reports]
    if any(report.get("run_status") == "blocked" for report in active_reports):
        return GateResult(gate_type, "blocked", target_artifact_digest, report_ids, [], ["one_or_more_runs_blocked"], [], accepted_slots, rejected, sorted(seen_runs), sorted(seen_groups))
    completed = [
        report for report in active_reports if report.get("run_status") == "completed"
    ]
    if len(completed) < required_completed_reports:
        return GateResult(gate_type, "incomplete", target_artifact_digest, report_ids, [], ["insufficient_completed_reports"], [], accepted_slots, rejected, sorted(seen_runs), sorted(seen_groups))
    if len(active_reports) != instances_per_input:
        reasons.append("unexpected_report_count")
    if any(
        report.get("target_artifact_digest") != target_artifact_digest
        for report in completed
    ):
        reasons.append("target_digest_mismatch")
    missing_coverage = {
        report.get("run_id", "unknown"): sorted(
            required_criteria_ids - set(report.get("criteria_coverage", []))
        )
        for report in completed
    }
    missing_coverage = {
        run_id: missing for run_id, missing in missing_coverage.items() if missing
    }
    if missing_coverage:
        reasons.append("criteria_coverage_incomplete")

    finding_evaluations: list[dict[str, Any]] = []
    eligible_blockers: list[str] = []
    report_passes = 0
    for report in completed:
        report_blocked = False
        for finding in report.get("findings", []):
            evaluation = evaluate_finding(
                finding,
                frozen_authority_refs=frozen_authority_refs,
                fail_on_severity=fail_on_severity,
                non_blocking_absences=non_blocking_absences,
            )
            finding_evaluations.append(evaluation)
            if evaluation["eligible"]:
                report_blocked = True
                eligible_blockers.append(evaluation["finding_id"])
        if gate_type == "test":
            statuses = {
                case.get("criteria_id"): case.get("status")
                for case in report.get("test_cases", [])
            }
            if any(statuses.get(criteria_id) != "pass" for criteria_id in required_criteria_ids):
                report_blocked = True
                reasons.append("mandatory_test_case_not_passed")
        if not report_blocked:
            report_passes += 1
    if eligible_blockers:
        reasons.append("eligible_blocking_findings")
    if report_passes < required_passes:
        reasons.append("insufficient_passing_reports")
    decision = "pass" if not reasons else "fail"
    return GateResult(
        gate_type,
        decision,
        target_artifact_digest,
        report_ids,
        sorted(set(eligible_blockers)),
        sorted(set(reasons)),
        finding_evaluations, accepted_slots, rejected, sorted(seen_runs), sorted(seen_groups),
    )


def evaluate_finding_churn(
    *,
    finding: dict[str, Any],
    previous_finding_ids: set[str],
    target_location_changed: bool,
    previously_unavailable_evidence: bool,
    critical_security_justification: bool,
) -> dict[str, Any]:
    """Apply the frozen anti-churn rule without mutating the finding."""

    is_new = finding["finding_id"] not in previous_finding_ids
    blocker_candidate = finding.get("severity") in {"major", "critical", "blocker"}
    allowed_reason = (
        target_location_changed
        or previously_unavailable_evidence
        or critical_security_justification
    )
    accepted = not (is_new and blocker_candidate and not allowed_reason)
    return {
        "finding_id": finding["finding_id"],
        "accepted": accepted,
        "is_new": is_new,
        "reasons": [] if accepted else ["new_blocker_on_unchanged_scope"],
    }


def classify_finding_output(finding: dict[str, Any]) -> dict[str, Any] | None:
    if finding.get("scope_delta") != "new_requirement" and finding.get(
        "finding_type"
    ) != "scope_change_request":
        return None
    return {
        "request_id": f"change-{finding['finding_id']}",
        "source_finding_id": finding["finding_id"],
        "proposed_requirement": finding.get("correction_condition", ""),
        "rationale": finding.get("impact", ""),
        "impact": finding.get("impact", ""),
        "blocks_current_scope": False,
        "status": "proposed",
    }


def route_rework(finding_types: set[str], *, gate_type: str) -> str:
    if "environment_blocked" in finding_types:
        return "retry_test_environment"
    if "scope_change_request" in finding_types:
        return "change_request"
    if "contract_ambiguity" in finding_types or gate_type == "review":
        return "design"
    if "implementation_defect" in finding_types:
        return "development"
    return "pause"


def build_rework_request(
    *,
    gate_type: str,
    target_digest: str,
    findings: list[dict[str, Any]],
    evaluations: list[dict[str, Any]],
) -> dict[str, Any]:
    eligible_ids = {
        evaluation["finding_id"]
        for evaluation in evaluations
        if evaluation.get("eligible")
    }
    eligible_findings = [
        finding for finding in findings if finding["finding_id"] in eligible_ids
    ]
    return {
        "target_stage": route_rework(
            {finding["finding_type"] for finding in eligible_findings},
            gate_type=gate_type,
        ),
        "eligible_finding_ids": sorted(eligible_ids),
        "target_digest": target_digest,
    }
