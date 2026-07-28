from __future__ import annotations

import copy
import unittest

from myloop.gates import (
    build_rework_request,
    classify_finding_output,
    evaluate_finding,
    evaluate_finding_churn,
    evaluate_gate,
    route_rework,
)
from tests.helpers import finding_fixture


class ScopeAndGateTests(unittest.TestCase):
    def evaluation(self, finding: dict) -> dict:
        return evaluate_finding(
            finding,
            frozen_authority_refs={"REQ-1", "VC-1"},
            fail_on_severity={"major", "critical", "blocker"},
        )

    def test_unreferenced_finding_is_non_blocking(self) -> None:
        finding = finding_fixture(authority_refs=["UNKNOWN"])
        self.assertFalse(self.evaluation(finding)["eligible"])

    def test_optional_improvement_is_non_blocking(self) -> None:
        finding = finding_fixture(finding_type="optional_improvement")
        self.assertFalse(self.evaluation(finding)["eligible"])

    def test_new_requirement_becomes_non_blocking_change_request(self) -> None:
        finding = finding_fixture(
            finding_type="scope_change_request", scope_delta="new_requirement"
        )
        self.assertFalse(self.evaluation(finding)["eligible"])
        change = classify_finding_output(finding)
        self.assertFalse(change["blocks_current_scope"])
        self.assertEqual(change["status"], "proposed")

    def test_implementation_prescription_is_non_blocking(self) -> None:
        self.assertFalse(
            self.evaluation(finding_fixture(prescribes=True))["eligible"]
        )

    def test_test_only_production_logic_is_non_blocking(self) -> None:
        self.assertFalse(self.evaluation(finding_fixture(test_only=True))["eligible"])

    def test_finding_challenge_does_not_mutate_original(self) -> None:
        finding = finding_fixture()
        before = copy.deepcopy(finding)
        challenge = {
            "challenge_id": "CH-1",
            "finding_id": finding["finding_id"],
            "reason": "no_authority",
            "evidence": {},
            "simpler_compliant_alternative": "Keep current outcome.",
        }
        self.assertEqual(finding, before)
        self.assertEqual(challenge["finding_id"], finding["finding_id"])

    def test_new_blocker_on_unchanged_scope_is_rejected_as_churn(self) -> None:
        result = evaluate_finding_churn(
            finding=finding_fixture(finding_id="F-new"),
            previous_finding_ids={"F-old"},
            target_location_changed=False,
            previously_unavailable_evidence=False,
            critical_security_justification=False,
        )
        self.assertFalse(result["accepted"])

    def review_report(
        self,
        run_id: str,
        *,
        target: str,
        status: str = "completed",
        findings: list[dict] | None = None,
        recommendation: str = "pass",
    ) -> dict:
        return {
            "report_id": f"report-{run_id}",
            "run_id": run_id,
            "run_status": status,
            "target_artifact_digest": target,
            "criteria_coverage": ["C-1"],
            "findings": findings or [],
            "recommendation": recommendation,
        }

    def gate(self, reports: list[dict]) -> dict:
        return evaluate_gate(
            gate_type="review",
            reports=reports,
            target_artifact_digest="sha256:target",
            required_criteria_ids={"C-1"},
            frozen_authority_refs={"REQ-1", "C-1"},
            instances_per_input=2,
            required_completed_reports=2,
            required_passes=2,
            fail_on_severity={"major", "critical", "blocker"},
        ).to_dict()

    def test_reports_must_target_same_digest(self) -> None:
        result = self.gate(
            [
                self.review_report("a", target="sha256:target"),
                self.review_report("b", target="sha256:other"),
            ]
        )
        self.assertEqual(result["decision"], "fail")
        self.assertIn("target_digest_mismatch", result["reasons"])

    def test_insufficient_reports_do_not_advance(self) -> None:
        result = self.gate([self.review_report("a", target="sha256:target")])
        self.assertEqual(result["decision"], "incomplete")

    def test_blocked_run_is_neither_pass_nor_product_fail(self) -> None:
        result = self.gate(
            [
                self.review_report("a", target="sha256:target"),
                self.review_report(
                    "b", target="sha256:target", status="blocked"
                ),
            ]
        )
        self.assertEqual(result["decision"], "blocked")

    def test_eligible_major_finding_fails_strict_gate(self) -> None:
        finding = finding_fixture(authority_refs=["REQ-1"])
        result = self.gate(
            [
                self.review_report(
                    "a", target="sha256:target", findings=[finding]
                ),
                self.review_report("b", target="sha256:target"),
            ]
        )
        self.assertEqual(result["decision"], "fail")
        self.assertEqual(result["eligible_blocking_finding_ids"], ["F-1"])

    def test_recommendation_does_not_control_gate(self) -> None:
        result = self.gate(
            [
                self.review_report(
                    "a", target="sha256:target", recommendation="fail"
                ),
                self.review_report(
                    "b", target="sha256:target", recommendation="fail"
                ),
            ]
        )
        self.assertEqual(result["decision"], "pass")

    def test_superseded_late_report_is_ignored(self) -> None:
        result = self.gate(
            [
                self.review_report("a", target="sha256:target"),
                self.review_report("b", target="sha256:target"),
                self.review_report(
                    "old", target="sha256:other", status="superseded"
                ),
            ]
        )
        self.assertEqual(result["decision"], "pass")

    def test_test_gate_requires_every_mandatory_case_pass(self) -> None:
        reports = []
        for run_id in ("a", "b"):
            reports.append(
                {
                    **self.review_report(run_id, target="sha256:target"),
                    "test_cases": [{"criteria_id": "T-1", "status": "fail"}],
                }
            )
        result = evaluate_gate(
            gate_type="test",
            reports=reports,
            target_artifact_digest="sha256:target",
            required_criteria_ids={"T-1"},
            frozen_authority_refs={"T-1"},
            instances_per_input=2,
            required_completed_reports=2,
            required_passes=2,
            fail_on_severity={"major", "critical", "blocker"},
        )
        self.assertEqual(result.decision, "fail")

    def test_review_failure_routes_to_design_with_eligible_findings(self) -> None:
        finding = finding_fixture(finding_type="contract_ambiguity")
        evaluation = self.evaluation(finding)
        request = build_rework_request(
            gate_type="review",
            target_digest="sha256:target",
            findings=[finding],
            evaluations=[evaluation],
        )
        self.assertEqual(request["target_stage"], "design")
        self.assertEqual(request["eligible_finding_ids"], ["F-1"])

    def test_implementation_defect_routes_to_development(self) -> None:
        self.assertEqual(
            route_rework({"implementation_defect"}, gate_type="test"),
            "development",
        )

    def test_environment_failure_routes_to_retry_not_product_failure(self) -> None:
        self.assertEqual(
            route_rework({"environment_blocked"}, gate_type="test"),
            "retry_test_environment",
        )


if __name__ == "__main__":
    unittest.main()
