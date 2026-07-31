from __future__ import annotations

import argparse
import base64
import json
import mimetypes
import sys
from pathlib import Path
from typing import Any
from uuid import uuid4

from myloop.config import load_task_policy
from myloop.integrity import inspect_task
from myloop.reconcile import reconcile
from myloop.operations import OperationService
from myloop.adapters import (
    execute_codex_plan,
    prepare_native_spawn,
    prepare_strict_launch,
)
from myloop.canonical import file_digest
from myloop.criteria import CriteriaService
from myloop.doctor import report
from myloop.errors import MyLoopError, PermissionDenied, ValidationError
from myloop.gates import evaluate_finding, evaluate_gate
from myloop.goals import GoalService
from myloop.isolation import (
    SealedReportVault,
    build_context_envelope,
    prepare_private_group,
    validate_role_permission,
)
from myloop.installation import initialize_project, upgrade_project
from myloop.models import AgentRun, PermissionSet, RunStatus, parse_role
from myloop.runs import RunService
from myloop.schemas import validate_artifact_content, validate_envelope
from myloop.skills import SkillResolver
from myloop.storage import WorkspaceStore
from myloop.workflow import TaskStatus, WorkflowService, transition


def _json_file(path: str) -> dict[str, Any]:
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValidationError(f"cannot load JSON file {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ValidationError(f"JSON file root must be an object: {path}")
    return value


def _content(value: dict[str, Any]) -> dict[str, Any]:
    content = value.get("content", value)
    if not isinstance(content, dict):
        raise ValidationError("document content must be an object")
    return content


def _sealed_artifact_file(
    *,
    root: Path,
    task_id: str,
    path: str,
    expected_types: set[str],
) -> dict[str, Any]:
    document_path = Path(path).resolve()
    sealed_root = (root / ".myloop/artifacts" / task_id).resolve()
    try:
        document_path.relative_to(sealed_root)
    except ValueError as exc:
        raise ValidationError("Gate input must be a released sealed artifact") from exc
    document = _json_file(str(document_path))
    validate_envelope(document)
    artifact_type = document["artifact"]["artifact_type"]
    if artifact_type not in expected_types:
        raise ValidationError(
            f"unexpected sealed artifact type {artifact_type}; expected {sorted(expected_types)}"
        )
    return document


def _emit(value: Any, *, json_output: bool) -> None:
    if json_output:
        print(json.dumps(value, ensure_ascii=False, sort_keys=True))
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if isinstance(item, (dict, list)):
                print(f"{key}: {json.dumps(item, ensure_ascii=False, sort_keys=True)}")
            else:
                print(f"{key}: {item}")
    else:
        print(value)


def _add_json_flag(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--json", action="store_true", help="emit JSON")


def _root(args: argparse.Namespace) -> Path:
    return Path(args.root).resolve()


def _template_root(value: str | None) -> Path:
    return (
        Path(value).resolve()
        if value
        else Path(__file__).resolve().parents[2]
    )


def cmd_init(args: argparse.Namespace) -> dict[str, Any]:
    return initialize_project(
        _root(args),
        _template_root(args.template),
        resume=args.resume,
        answers=Path(args.answers) if args.answers else None,
        cancel=args.cancel,
        interactive=not args.json and sys.stdin.isatty(),
    )


def cmd_upgrade(args: argparse.Namespace) -> dict[str, Any]:
    return upgrade_project(
        _root(args),
        _template_root(args.template),
        apply=args.apply,
        force=args.force,
    )


def cmd_goal(args: argparse.Namespace) -> dict[str, Any]:
    service = GoalService(_root(args))
    if args.goal_command == "create":
        return service.create(
            args.objective,
            goal_id=args.goal_id,
            token_budget=args.token_budget,
        )
    if args.goal_command == "status":
        return service.status(args.goal_id)
    if args.goal_command == "list":
        return service.list()
    if args.goal_command == "pause":
        return service.pause(args.goal_id)
    if args.goal_command == "resume":
        return service.resume(args.goal_id)
    if args.goal_command == "block":
        return service.block(args.goal_id, reason=args.reason)
    if args.goal_command == "complete":
        return service.complete(args.goal_id)
    if args.goal_command == "record-usage":
        return service.record_usage(args.goal_id, tokens=args.tokens)
    raise AssertionError(args.goal_command)


def cmd_task(args: argparse.Namespace) -> dict[str, Any]:
    service = WorkflowService(_root(args))
    if args.task_command == "create":
        request = Path(args.request).read_text(encoding="utf-8")
        task = service.create_task(
            request,
            task_id=args.task_id,
            workflow_profile=args.workflow_profile,
            goal_id=args.goal_id,
        )
        for index, path in enumerate(args.input, start=1):
            artifact = _import_input_artifact(
                root=_root(args),
                task_id=task["task_id"],
                path=Path(path),
                artifact_id=f"input-{index}",
                media_type=None,
            )
            task = service.register_input(task["task_id"], artifact)
        return task
    if args.task_command == "status":
        return service.store.load_task(args.task_id)
    if args.task_command == "pause":
        return service.pause(args.task_id)
    if args.task_command == "resume":
        return service.resume(args.task_id)
    if args.task_command == "cancel":
        return service.cancel(args.task_id)
    if args.task_command == "retry-test-environment":
        return service.retry_test_environment(args.task_id)
    if args.task_command == "complete":
        task = service.store.load_task(args.task_id)
        task = transition(task, TaskStatus.COMPLETED)
        service.store.save_task(task)
        service.store.append_audit(
            {"event_type": "task.completed", "task_id": args.task_id}
        )
        return task
    raise AssertionError(args.task_command)


def cmd_workflow(args: argparse.Namespace) -> dict[str, Any]:
    service = WorkflowService(_root(args))
    profiles = service.profiles()
    if args.workflow_command == "list":
        return profiles
    profile = profiles["profiles"].get(args.profile)
    if profile is None:
        raise ValidationError(
            f"unknown workflow profile: {args.profile}",
            details={"available_profiles": sorted(profiles["profiles"])},
        )
    return profile


def cmd_next(args: argparse.Namespace) -> dict[str, Any]:
    service = WorkflowService(_root(args))
    return service.next_action(service.store.load_task(args.task_id))


def cmd_criteria(args: argparse.Namespace) -> dict[str, Any]:
    service = CriteriaService(_root(args))
    if args.criteria_command == "freeze-review":
        return service.freeze_review(args.task_id)
    contract = _content(
        _sealed_artifact_file(
            root=_root(args),
            task_id=args.task_id,
            path=args.verification_contract,
            expected_types={"VerificationContract"},
        )
    )
    return service.freeze_test(
        args.task_id, verification_contract=contract, groups=args.group
    )


def cmd_run(args: argparse.Namespace) -> dict[str, Any]:
    root = _root(args)
    service = RunService(root)
    if args.run_command == "register":
        task_binding = service.store.load_task(args.task_id)["config_binding"]
        if args.workflow_version is not None and args.workflow_version != task_binding["workflow"]["version"]:
            raise ValidationError("CONFIG_BINDING_MISMATCH")
        if args.policy_version is not None and args.policy_version != task_binding["policy"]["version"]:
            raise ValidationError("CONFIG_BINDING_MISMATCH")
        run = AgentRun(
            run_id=args.run_id or f"run-{uuid4().hex[:12]}",
            agent_profile_version=args.profile_version,
            role=parse_role(args.role),
            parent_run_id=args.parent_run_id,
            isolation_group_id=args.isolation_group_id,
            attempt=1,
            supersedes_run_id=None,
            context_envelope_digest=args.context_envelope_digest,
            workflow_version=task_binding["workflow"]["version"],
            policy_version=task_binding["policy"]["version"],
            resolved_skill_set_digest=args.resolved_skill_set_digest,
            target_artifact_digest=args.target_artifact_digest,
            depth=args.depth,
            model_tier=args.model_tier,
            model_escalation_reason=args.escalation_reason,
        )
        task = service.store.load_task(args.task_id)
        should_start = False
        if args.parent_run_id is None and "workflow_stages" in task:
            index = int(task["current_stage_index"])
            if index >= len(task["workflow_stages"]):
                raise ValidationError("workflow has no stage left for a Lead Run")
            stage = task["workflow_stages"][index]
            state = task["stage_states"][index]
            if stage["role"] != args.role:
                raise ValidationError(
                    f"current stage requires role {stage['role']}, not {args.role}"
                )
            if state["status"] not in {"READY", "RUNNING", "BLOCKED"}:
                raise ValidationError("current stage is not accepting Lead Runs")
            should_start = state["status"] in {"READY", "BLOCKED"}
            if should_start:
                next_action = WorkflowService.next_action(task)
                if (
                    next_action.get("role") != args.role
                    or not str(next_action.get("action", "")).startswith("start_")
                ):
                    raise ValidationError(
                        "workflow prerequisites are not satisfied",
                        details={"next_action": next_action},
                    )
        registered = service.register(run, task_id=args.task_id)
        if should_start:
            WorkflowService(root).start_current_stage(args.task_id, args.role)
        return registered.to_dict()
    if args.run_command == "status":
        return service.update_status(args.run_id, RunStatus(args.status))
    if args.run_command == "launch-config":
        return prepare_native_spawn(root=root, run_id=args.run_id).to_dict()
    raise AssertionError(args.run_command)


def cmd_context(args: argparse.Namespace) -> dict[str, Any]:
    root = _root(args)
    store = WorkspaceStore(root)
    inputs = []
    for artifact_ref in args.artifact:
        artifact_id, _, version_text = artifact_ref.partition(":")
        artifact = store.load_artifact(
            args.task_id, artifact_id, int(version_text or "1")
        )
        inputs.append(
            {
                "artifact_id": artifact["artifact"]["artifact_id"],
                "artifact_type": artifact["artifact"]["artifact_type"],
                "content_digest": artifact["artifact"]["content_digest"],
                "content": artifact["content"],
            }
        )
    permission = PermissionSet(
        allowed_tools=frozenset(args.allowed_tool),
        readable_roots=frozenset(args.readable_root),
        writable_roots=frozenset(args.writable_root),
        network_allowlist=frozenset(args.network_target),
        credential_refs=frozenset(args.credential_ref),
    )
    group_paths = prepare_private_group(root, args.task_id, args.isolation_group_id)
    validate_role_permission(
        role=args.role,
        permission=permission,
        product_root=root,
        group_private_root=Path(group_paths["private_root"]),
    )
    run = store.load_run(args.run_id)
    if run.get("parent_run_id"):
        parent = store.load_run(run["parent_run_id"])
        parent_permission = PermissionSet.from_dict(
            parent.get("effective_permission", {})
        )
        permission.assert_subset_of(parent_permission)
    envelope = build_context_envelope(
        run_id=args.run_id,
        role=args.role,
        agent_profile_version=args.profile_version,
        isolation_group_id=args.isolation_group_id,
        task_id=args.task_id,
        workflow_stage=args.stage,
        input_artifacts=inputs,
        criteria_digest=args.criteria_digest,
        permission=permission,
        expected_output_schema=args.output_schema,
        delegation_budget={
            "remaining_children": args.remaining_children,
            "remaining_depth": args.remaining_depth,
        },
        product_root=root,
    )
    path = Path(group_paths["private_root"]) / f"{args.run_id}-context.json"
    store.atomic_write_json(path, envelope)
    run["context_envelope_digest"] = envelope["envelope_digest"]
    run["context_envelope_path"] = str(path)
    run["effective_permission"] = permission.to_dict()
    store.save_run(run)
    return {**envelope, "stored_at": str(path)}


def cmd_artifact(args: argparse.Namespace) -> dict[str, Any]:
    store = WorkspaceStore(_root(args))
    if args.artifact_command == "migrate-storage":
        return {"artifacts": store.migrate_artifact_storage(args.task_id, apply=args.apply, compact=args.compact), "dry_run": not args.apply}
    if args.artifact_command == "hydrate":
        return {"hydrated": store.hydrate_artifact_storage(args.task_id)}
    if args.artifact_command == "rollback-storage":
        return {"restored": store.rollback_artifact_storage(args.operation_id)}
    if args.artifact_command == "import":
        artifact = _import_input_artifact(
            root=_root(args),
            task_id=args.task_id,
            path=Path(args.file),
            artifact_id=args.artifact_id,
            media_type=args.media_type,
        )
        task = WorkflowService(_root(args)).register_input(args.task_id, artifact)
        return {**artifact, "task": task}
    document = _json_file(args.file)
    if args.artifact_command == "validate":
        if "artifact" in document:
            validate_envelope(document)
            return {
                "valid": True,
                "artifact_type": document["artifact"]["artifact_type"],
                "content_digest": document["artifact"]["content_digest"],
            }
        if not args.artifact_type:
            raise ValidationError("--artifact-type is required for content-only files")
        validate_artifact_content(args.artifact_type, document)
        return {"valid": True, "artifact_type": args.artifact_type}
    content = _content(document)
    validate_artifact_content(args.artifact_type, content)
    if args.artifact_type in {"ReviewReport", "TestReport"}:
        if not args.isolation_group_id or not args.expected_group:
            raise ValidationError(
                "verification reports require --isolation-group-id and --expected-group"
            )
        if args.target_artifact_digest != content["target_artifact_digest"]:
            raise ValidationError(
                "report metadata and content target digests must match"
            )
        kind = "review" if args.artifact_type == "ReviewReport" else "test"
        vault = SealedReportVault(
            _root(args), args.task_id, kind, round_id=args.seal_round
        )
        record = {
            "task_id": args.task_id,
            "artifact_type": args.artifact_type,
            "artifact_id": args.artifact_id,
            "logical_artifact_id": args.logical_artifact_id or args.artifact_id,
            "version": args.version,
            "content": content,
            "producer_kind": args.producer_kind,
            "producer_role": args.producer_role,
            "producer_run_id": args.producer_run_id,
            "target_artifact_id": args.target_artifact_id,
            "target_artifact_digest": args.target_artifact_digest,
        }
        vault.seal(args.isolation_group_id, record)
        try:
            records = vault.release(set(args.expected_group))
        except PermissionDenied as exc:
            return {
                "status": "sealed",
                "visibility": "private",
                "artifact_id": args.artifact_id,
                "isolation_group_id": args.isolation_group_id,
                "seal_round": args.seal_round,
                "release_pending": exc.details,
            }
        published = [
            store.seal_artifact(
                task_id=item["task_id"],
                artifact_type=item["artifact_type"],
                artifact_id=item["artifact_id"],
                logical_artifact_id=item["logical_artifact_id"],
                version=item["version"],
                content=item["content"],
                producer_kind=item["producer_kind"],
                producer_role=item["producer_role"],
                producer_run_id=item["producer_run_id"],
                target_artifact_id=item["target_artifact_id"],
                target_artifact_digest=item["target_artifact_digest"],
            )
            for item in records
        ]
        return {
            "status": "released",
            "visibility": "harness",
            "seal_round": args.seal_round,
            "artifacts": published,
        }
    artifact = store.seal_artifact(
        task_id=args.task_id,
        artifact_type=args.artifact_type,
        artifact_id=args.artifact_id,
        logical_artifact_id=args.logical_artifact_id or args.artifact_id,
        version=args.version,
        content=content,
        producer_kind=args.producer_kind,
        producer_role=args.producer_role,
        producer_run_id=args.producer_run_id,
        target_artifact_id=args.target_artifact_id,
        target_artifact_digest=args.target_artifact_digest,
    )
    task = store.load_task(args.task_id)
    if "workflow_stages" in task:
        WorkflowService(_root(args)).record_artifact(args.task_id, artifact)
    elif args.artifact_type in {"DesignArtifact", "VerificationContract"}:
        both = all(
            (
                store.control / "artifacts" / args.task_id / artifact_id / "1.json"
            ).is_file()
            for artifact_id in ("design-artifact", "verification-contract")
        )
        if both and task["status"] == "DESIGN_RUNNING":
            task = transition(task, TaskStatus.DESIGN_READY)
            store.save_task(task)
    elif (
        args.artifact_type == "ImplementationManifest"
        and task["status"] == "DEVELOPMENT_RUNNING"
    ):
        task = transition(task, TaskStatus.IMPLEMENTATION_READY)
        store.save_task(task)
    return artifact


def _import_input_artifact(
    *,
    root: Path,
    task_id: str,
    path: Path,
    artifact_id: str,
    media_type: str | None,
) -> dict[str, Any]:
    source = path.resolve()
    if not source.is_file():
        raise ValidationError(f"input artifact is not a regular file: {path}")
    source_bytes = source.read_bytes()
    blob = WorkspaceStore(root).put_blob_if_absent(source_bytes)
    content = {
        "source_name": source.name,
        "media_type": media_type
        or mimetypes.guess_type(source.name)[0]
        or "application/octet-stream",
        "source_digest": file_digest(source),
        "encoding": "base64",
        "data": base64.b64encode(source_bytes).decode("ascii"),
        "source_bytes_digest": blob["blob_digest"],
        "source_bytes_ref": {**blob, "encoding": "raw", "media_type": media_type or mimetypes.guess_type(source.name)[0] or "application/octet-stream", "source_bytes_digest": blob["blob_digest"]},
    }
    validate_artifact_content("ImportedArtifact", content)
    return WorkspaceStore(root).seal_artifact(
        task_id=task_id,
        artifact_type="ImportedArtifact",
        artifact_id=artifact_id,
        logical_artifact_id=f"{task_id}:input:{artifact_id}",
        version=1,
        content=content,
        producer_kind="system",
        producer_role="op",
        producer_run_id=None,
    )


def _authority_refs(criteria: dict[str, Any]) -> set[str]:
    refs: set[str] = set()
    for criterion in criteria.get("criteria", []):
        refs.add(criterion["criteria_id"])
        refs.update(criterion.get("authority_refs", []))
    return refs


def cmd_finding(args: argparse.Namespace) -> dict[str, Any]:
    finding = _content(_json_file(args.finding))
    root = _root(args)
    criteria = _content(
        _sealed_artifact_file(
            root=root,
            task_id=args.task_id,
            path=args.criteria,
            expected_types={"ReviewCriteria", "TestCriteria"},
        )
    )
    policy = load_task_policy(WorkspaceStore(root).load_task(args.task_id))
    return evaluate_finding(
        finding,
        frozen_authority_refs=_authority_refs(criteria),
        fail_on_severity=set(policy["gates"][args.stage]["fail_on_severity"]),
    )


def cmd_gate(args: argparse.Namespace) -> dict[str, Any]:
    root = _root(args)
    store = WorkspaceStore(root)
    criteria_document = _sealed_artifact_file(
        root=root,
        task_id=args.task_id,
        path=args.criteria,
        expected_types={
            "ReviewCriteria" if args.stage == "review" else "TestCriteria"
        },
    )
    criteria = _content(criteria_document)
    report_type = "ReviewReport" if args.stage == "review" else "TestReport"
    reports = []
    for path in args.report:
        document = _sealed_artifact_file(
                root=root,
                task_id=args.task_id,
                path=path,
                expected_types={report_type},
            )
        report = _content(document)
        report.update({"artifact_id": document["artifact"]["artifact_id"], "metadata_producer_run_id": document["artifact"]["producer_run_id"], "producer_run_id": document["artifact"]["producer_run_id"]})
        reports.append(report)
    task = store.load_task(args.task_id)
    policy = load_task_policy(task)
    execution = policy["execution"][args.stage]
    result = evaluate_gate(
        gate_type=args.stage,
        reports=reports,
        target_artifact_digest=args.target_artifact_digest,
        required_criteria_ids={
            criterion["criteria_id"]
            for criterion in criteria["criteria"]
            if criterion.get("mandatory", True)
        },
        frozen_authority_refs=_authority_refs(criteria),
        instances_per_input=execution["instances_per_input"],
        required_completed_reports=execution["required_completed_reports"],
        required_passes=execution["required_passes"],
        fail_on_severity=set(policy["gates"][args.stage]["fail_on_severity"]),
        registered_runs={run["run_id"]: run for run in store.list_runs() if run.get("task_id") == args.task_id},
        task_config_bundle_digest=task["config_binding"]["bundle_digest"],
        non_blocking_absences=set(criteria.get("non_blocking_absences", [])),
    ).to_dict()
    artifact_id = f"{args.stage}-gate-{uuid4().hex[:8]}"
    sealed = store.seal_artifact(
        task_id=args.task_id,
        artifact_type="GateEvaluation",
        artifact_id=artifact_id,
        logical_artifact_id=f"{args.task_id}:{args.stage}-gate",
        version=1,
        content=result,
        producer_kind="system",
        producer_role="harness",
        producer_run_id=None,
        target_artifact_digest=args.target_artifact_digest,
    )
    task = store.load_task(args.task_id)
    if "workflow_stages" in task:
        WorkflowService(root).record_gate(
            args.task_id,
            gate=args.stage,
            decision=result["decision"],
            artifact=sealed,
        )
    else:
        target_status = {
            ("review", "pass"): TaskStatus.REVIEW_PASSED,
            ("review", "fail"): TaskStatus.REVIEW_FAILED,
            ("review", "blocked"): TaskStatus.REVIEW_BLOCKED,
            ("test", "pass"): TaskStatus.TEST_PASSED,
            ("test", "fail"): TaskStatus.TEST_FAILED,
            ("test", "blocked"): TaskStatus.TEST_BLOCKED,
        }.get((args.stage, result["decision"]))
        if target_status is not None:
            task = transition(task, target_status)
            store.save_task(task)
    return sealed


def cmd_retry(args: argparse.Namespace) -> dict[str, Any]:
    return RunService(_root(args)).retry(
        args.run_id,
        model_tier=args.model_tier,
        escalation_reason=args.escalation_reason,
    ).to_dict()


def cmd_audit(args: argparse.Namespace) -> dict[str, Any]:
    events = WorkspaceStore(_root(args)).audit_events(
        task_id=args.task_id, goal_id=args.goal_id
    )
    return {"events": events, "count": len(events)}


def cmd_inspect(args: argparse.Namespace) -> dict[str, Any]:
    store = WorkspaceStore(_root(args)); task = store.load_task(args.task_id)
    return {"task_id": args.task_id, "findings": inspect_task(task, store.list_runs())}


def cmd_reconcile(args: argparse.Namespace) -> dict[str, Any]:
    return reconcile(WorkspaceStore(_root(args)), args.task_id, apply=args.apply)


def cmd_op(args: argparse.Namespace) -> dict[str, Any]:
    excluded = {"root", "command", "json", "idempotency_key", "action", "task_id"}
    payload = {key: value for key, value in vars(args).items() if key not in excluded and value is not None}
    return OperationService(_root(args)).execute(task_id=args.task_id, action=args.action, idempotency_key=args.idempotency_key, payload=payload)


def cmd_skills(args: argparse.Namespace) -> dict[str, Any]:
    return SkillResolver(_root(args)).resolve(
        run_id=args.run_id, role=args.role, task_domains=args.domain
    )


def cmd_adapter(args: argparse.Namespace) -> dict[str, Any]:
    root = _root(args)
    plan = prepare_strict_launch(
        root=root,
        task_id=args.task_id,
        run_id=args.run_id,
        role=args.role,
        isolation_group_id=args.isolation_group_id,
        input_files=[Path(path) for path in args.input],
        output_schema=Path(args.output_schema),
        prompt=args.prompt,
    )
    if not args.execute:
        return {"status": "planned", "launch_plan": plan.to_dict()}
    result = execute_codex_plan(root, plan)
    return {
        "status": "completed" if result.returncode == 0 else "failed",
        "returncode": result.returncode,
        "stdout": result.stdout,
        "stderr": result.stderr,
        "launch_plan": plan.to_dict(),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="myloop")
    parser.add_argument("--root", default=".", help="target repository root")
    sub = parser.add_subparsers(dest="command", required=True)

    init = sub.add_parser(
        "init",
        description="Enter :cancel at an interactive prompt to cancel the pending init session.",
    )
    init.add_argument("--template")
    init.add_argument("--resume", help="resume a pending init session")
    init.add_argument("--answers", help="JSON answers for a resumed session")
    init.add_argument("--cancel", action="store_true", help="cancel a pending init session")
    _add_json_flag(init)

    upgrade = sub.add_parser("upgrade")
    upgrade.add_argument("--template")
    upgrade.add_argument(
        "--apply",
        action="store_true",
        help="apply the planned managed-file update",
    )
    upgrade.add_argument(
        "--force",
        action="store_true",
        help="replace conflicting managed files after backing them up",
    )
    _add_json_flag(upgrade)

    doctor = sub.add_parser("doctor")
    _add_json_flag(doctor)
    static = sub.add_parser("validate-static")
    _add_json_flag(static)

    goal = sub.add_parser("goal")
    goal_sub = goal.add_subparsers(dest="goal_command", required=True)
    goal_create = goal_sub.add_parser("create")
    goal_create.add_argument("--objective", required=True)
    goal_create.add_argument("--goal-id")
    goal_create.add_argument("--token-budget", type=int)
    _add_json_flag(goal_create)
    goal_status = goal_sub.add_parser("status")
    goal_status.add_argument("--goal-id")
    _add_json_flag(goal_status)
    goal_list = goal_sub.add_parser("list")
    _add_json_flag(goal_list)
    for command in ("pause", "resume", "complete"):
        leaf = goal_sub.add_parser(command)
        leaf.add_argument("--goal-id")
        _add_json_flag(leaf)
    goal_block = goal_sub.add_parser("block")
    goal_block.add_argument("--goal-id")
    goal_block.add_argument("--reason", required=True)
    _add_json_flag(goal_block)
    goal_usage = goal_sub.add_parser("record-usage")
    goal_usage.add_argument("--goal-id")
    goal_usage.add_argument("--tokens", type=int, required=True)
    _add_json_flag(goal_usage)

    task = sub.add_parser("task")
    task_sub = task.add_subparsers(dest="task_command", required=True)
    create = task_sub.add_parser("create")
    create.add_argument("--request", required=True)
    create.add_argument("--task-id")
    create.add_argument("--workflow-profile")
    create.add_argument("--goal-id")
    create.add_argument("--input", action="append", default=[])
    _add_json_flag(create)
    for command in (
        "status",
        "pause",
        "resume",
        "cancel",
        "retry-test-environment",
        "complete",
    ):
        leaf = task_sub.add_parser(command)
        leaf.add_argument("--task-id", required=True)
        _add_json_flag(leaf)

    next_parser = sub.add_parser("next")
    next_parser.add_argument("--task-id", required=True)
    _add_json_flag(next_parser)
    inspect = sub.add_parser("inspect"); inspect.add_argument("--task-id", required=True); _add_json_flag(inspect)
    reconcile_parser = sub.add_parser("reconcile"); reconcile_parser.add_argument("--task-id", required=True); reconcile_parser.add_argument("--apply", action="store_true"); reconcile_parser.add_argument("--idempotency-key"); _add_json_flag(reconcile_parser)
    op = sub.add_parser("op")
    op.add_argument("action", choices=["stage-launch", "peer-launch", "bind-launch", "ingest-output", "gate", "status", "reconcile"])
    op.add_argument("--task-id", required=True); op.add_argument("--idempotency-key", required=True); op.add_argument("--apply", action="store_true")
    op.add_argument("--run-id"); op.add_argument("--role"); op.add_argument("--profile-version"); op.add_argument("--isolation-group-id"); op.add_argument("--resolved-skill-set-digest"); op.add_argument("--target-artifact-digest"); op.add_argument("--context-envelope-digest")
    op.add_argument("--claim-id"); op.add_argument("--agent-id"); op.add_argument("--session-id"); op.add_argument("--turn-id")
    op.add_argument("--artifact-id"); op.add_argument("--version", type=int); op.add_argument("--gate-type", choices=["review", "test"]); op.add_argument("--decision", choices=["pass", "fail", "blocked"]); _add_json_flag(op)

    workflow = sub.add_parser("workflow")
    workflow_sub = workflow.add_subparsers(dest="workflow_command", required=True)
    workflow_list = workflow_sub.add_parser("list")
    _add_json_flag(workflow_list)
    workflow_show = workflow_sub.add_parser("show")
    workflow_show.add_argument("--profile", required=True)
    _add_json_flag(workflow_show)

    criteria = sub.add_parser("criteria")
    criteria_sub = criteria.add_subparsers(dest="criteria_command", required=True)
    freeze_review = criteria_sub.add_parser("freeze-review")
    freeze_review.add_argument("--task-id", required=True)
    _add_json_flag(freeze_review)
    freeze_test = criteria_sub.add_parser("freeze-test")
    freeze_test.add_argument("--task-id", required=True)
    freeze_test.add_argument("--verification-contract", required=True)
    freeze_test.add_argument("--group", action="append", required=True)
    _add_json_flag(freeze_test)

    run = sub.add_parser("run")
    run_sub = run.add_subparsers(dest="run_command", required=True)
    register = run_sub.add_parser("register")
    register.add_argument("--task-id", required=True)
    register.add_argument("--run-id")
    register.add_argument("--role", required=True)
    register.add_argument("--profile-version", required=True)
    register.add_argument("--isolation-group-id", required=True)
    register.add_argument("--parent-run-id")
    register.add_argument("--context-envelope-digest", default="pending")
    register.add_argument("--workflow-version", type=int)
    register.add_argument("--policy-version", type=int)
    register.add_argument("--resolved-skill-set-digest", required=True)
    register.add_argument("--target-artifact-digest")
    register.add_argument("--depth", type=int, default=1)
    register.add_argument("--model-tier", type=int, default=0)
    register.add_argument("--escalation-reason")
    _add_json_flag(register)
    run_status = run_sub.add_parser("status")
    run_status.add_argument("--run-id", required=True)
    run_status.add_argument("--status", choices=[item.value for item in RunStatus], required=True)
    _add_json_flag(run_status)
    launch_config = run_sub.add_parser("launch-config")
    launch_config.add_argument("--run-id", required=True)
    _add_json_flag(launch_config)

    context = sub.add_parser("context")
    context_sub = context.add_subparsers(dest="context_command", required=True)
    build = context_sub.add_parser("build")
    build.add_argument("--task-id", required=True)
    build.add_argument("--run-id", required=True)
    build.add_argument("--role", required=True)
    build.add_argument("--profile-version", required=True)
    build.add_argument("--isolation-group-id", required=True)
    build.add_argument("--stage", required=True)
    build.add_argument("--artifact", action="append", default=[])
    build.add_argument("--criteria-digest")
    build.add_argument("--allowed-tool", action="append", default=[])
    build.add_argument("--readable-root", action="append", default=[])
    build.add_argument("--writable-root", action="append", default=[])
    build.add_argument("--network-target", action="append", default=[])
    build.add_argument("--credential-ref", action="append", default=[])
    build.add_argument("--output-schema", required=True)
    build.add_argument("--remaining-children", type=int, default=0)
    build.add_argument("--remaining-depth", type=int, default=0)
    _add_json_flag(build)

    artifact = sub.add_parser("artifact")
    artifact_sub = artifact.add_subparsers(dest="artifact_command", required=True)
    validate = artifact_sub.add_parser("validate")
    validate.add_argument("--file", required=True)
    validate.add_argument("--artifact-type")
    _add_json_flag(validate)
    import_artifact = artifact_sub.add_parser("import")
    import_artifact.add_argument("--task-id", required=True)
    import_artifact.add_argument("--file", required=True)
    import_artifact.add_argument("--artifact-id", required=True)
    import_artifact.add_argument("--media-type")
    _add_json_flag(import_artifact)
    migrate = artifact_sub.add_parser("migrate-storage")
    migrate.add_argument("--task-id", required=True); migrate.add_argument("--apply", action="store_true"); migrate.add_argument("--compact", action="store_true"); _add_json_flag(migrate)
    hydrate = artifact_sub.add_parser("hydrate")
    hydrate.add_argument("--task-id", required=True); _add_json_flag(hydrate)
    rollback = artifact_sub.add_parser("rollback-storage")
    rollback.add_argument("--operation-id", required=True); _add_json_flag(rollback)
    seal = artifact_sub.add_parser("seal")
    seal.add_argument("--task-id", required=True)
    seal.add_argument("--file", required=True)
    seal.add_argument("--artifact-type", required=True)
    seal.add_argument("--artifact-id", required=True)
    seal.add_argument("--logical-artifact-id")
    seal.add_argument("--version", type=int, default=1)
    seal.add_argument("--producer-kind", choices=["system", "agent"], required=True)
    seal.add_argument("--producer-role", required=True)
    seal.add_argument("--producer-run-id")
    seal.add_argument("--target-artifact-id")
    seal.add_argument("--target-artifact-digest")
    seal.add_argument("--isolation-group-id")
    seal.add_argument("--expected-group", action="append", default=[])
    seal.add_argument("--seal-round", default="round-1")
    _add_json_flag(seal)

    finding = sub.add_parser("finding")
    finding_sub = finding.add_subparsers(dest="finding_command", required=True)
    evaluate = finding_sub.add_parser("evaluate")
    evaluate.add_argument("--task-id", required=True)
    evaluate.add_argument("--finding", required=True)
    evaluate.add_argument("--criteria", required=True)
    evaluate.add_argument("--stage", choices=["review", "test"], required=True)
    _add_json_flag(evaluate)

    gate = sub.add_parser("gate")
    gate_sub = gate.add_subparsers(dest="gate_command", required=True)
    gate_evaluate = gate_sub.add_parser("evaluate")
    gate_evaluate.add_argument("--task-id", required=True)
    gate_evaluate.add_argument("--stage", choices=["review", "test"], required=True)
    gate_evaluate.add_argument("--target-artifact-digest", required=True)
    gate_evaluate.add_argument("--criteria", required=True)
    gate_evaluate.add_argument("--report", action="append", required=True)
    _add_json_flag(gate_evaluate)

    retry = sub.add_parser("retry")
    retry.add_argument("--run-id", required=True)
    retry.add_argument("--model-tier", type=int)
    retry.add_argument("--escalation-reason")
    _add_json_flag(retry)

    audit = sub.add_parser("audit")
    audit_filter = audit.add_mutually_exclusive_group()
    audit_filter.add_argument("--task-id")
    audit_filter.add_argument("--goal-id")
    _add_json_flag(audit)

    skills = sub.add_parser("skills")
    skills_sub = skills.add_subparsers(dest="skills_command", required=True)
    resolve = skills_sub.add_parser("resolve")
    resolve.add_argument("--run-id", required=True)
    resolve.add_argument("--role", required=True)
    resolve.add_argument("--domain", action="append", default=[])
    _add_json_flag(resolve)

    adapter = sub.add_parser("adapter")
    adapter_sub = adapter.add_subparsers(dest="adapter_command", required=True)
    strict = adapter_sub.add_parser("prepare-strict")
    strict.add_argument("--task-id", required=True)
    strict.add_argument("--run-id", required=True)
    strict.add_argument("--role", required=True)
    strict.add_argument("--isolation-group-id", required=True)
    strict.add_argument("--input", action="append", default=[])
    strict.add_argument("--output-schema", required=True)
    strict.add_argument("--prompt", required=True)
    strict.add_argument("--execute", action="store_true")
    _add_json_flag(strict)
    return parser


def dispatch(args: argparse.Namespace) -> Any:
    if args.command == "init":
        return cmd_init(args)
    if args.command == "upgrade":
        return cmd_upgrade(args)
    if args.command == "doctor":
        return report(_root(args), include_runtime=True)
    if args.command == "validate-static":
        return report(_root(args), include_runtime=False)
    if args.command == "goal":
        return cmd_goal(args)
    if args.command == "task":
        return cmd_task(args)
    if args.command == "next":
        return cmd_next(args)
    if args.command == "inspect":
        return cmd_inspect(args)
    if args.command == "reconcile":
        return cmd_reconcile(args)
    if args.command == "op":
        return cmd_op(args)
    if args.command == "workflow":
        return cmd_workflow(args)
    if args.command == "criteria":
        return cmd_criteria(args)
    if args.command == "run":
        return cmd_run(args)
    if args.command == "context":
        return cmd_context(args)
    if args.command == "artifact":
        return cmd_artifact(args)
    if args.command == "finding":
        return cmd_finding(args)
    if args.command == "gate":
        return cmd_gate(args)
    if args.command == "retry":
        return cmd_retry(args)
    if args.command == "audit":
        return cmd_audit(args)
    if args.command == "skills":
        return cmd_skills(args)
    if args.command == "adapter":
        return cmd_adapter(args)
    raise AssertionError(args.command)


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        result = dispatch(args)
        _emit(result, json_output=args.json)
        if (
            args.command in {"doctor", "validate-static"}
            and result["overall_status"] == "blocker"
        ):
            return 2
        if args.command == "upgrade" and result["status"] in {
            "blocked",
            "conflicts",
        }:
            return 2
        if args.command == "init":
            if result["status"] == "needs_input":
                return 2
            if result["status"] == "cancelled":
                return 130
        return 0
    except MyLoopError as exc:
        payload = {"error": exc.code, "message": str(exc), "details": exc.details}
        _emit(payload, json_output=getattr(args, "json", False))
        return 1
    except (OSError, ValueError) as exc:
        payload = {
            "error": "runtime_error",
            "message": f"{type(exc).__name__}: {exc}",
        }
        _emit(payload, json_output=getattr(args, "json", False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
