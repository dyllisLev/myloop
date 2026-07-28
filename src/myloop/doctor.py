from __future__ import annotations

import json
import os
import platform
import re
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from myloop.config import load_json_yaml, load_policy
from myloop.errors import MyLoopError, ValidationError
from myloop.skills import SkillResolver


@dataclass(frozen=True)
class Check:
    check_id: str
    status: str
    summary: str
    details: Any = None
    remediation: str | None = None

    def to_dict(self) -> dict[str, Any]:
        value = {
            "id": self.check_id,
            "status": self.status,
            "summary": self.summary,
        }
        if self.details is not None:
            value["details"] = self.details
        if self.remediation is not None:
            value["remediation"] = self.remediation
        return value


REQUIRED_PROJECT_FILES = (
    "AGENTS.md",
    ".codex/config.toml",
    ".codex/hooks.json",
    ".myloop/workflows/default.yaml",
    ".myloop/policies/strict.yaml",
    ".myloop/skills/catalog.yaml",
    ".myloop/skills/bindings.yaml",
    "pyproject.toml",
    "scripts/myloop",
    "scripts/myloop-hook",
    ".myloop/schemas/artifacts.schema.json",
    ".myloop/schemas/finding.schema.json",
    ".myloop/schemas/agent-run.schema.json",
    ".myloop/schemas/policy.schema.json",
)
REQUIRED_AGENTS = (
    "designer",
    "reviewer",
    "developer",
    "tester",
    "repository_explorer",
    "documentation_researcher",
    "security_analyst",
    "implementation_worker",
    "test_worker",
)
REQUIRED_SKILLS = (
    "myloop",
    "myloop-design",
    "myloop-review",
    "myloop-implement",
    "myloop-test",
    "myloop-artifacts",
    "myloop-scope-control",
)


def _check(check_id: str, fn: Any) -> Check:
    try:
        summary, details = fn()
        return Check(check_id, "ok", summary, details)
    except MyLoopError as exc:
        return Check(
            check_id,
            "blocker",
            str(exc),
            exc.details,
        )
    except Exception as exc:  # doctor must report rather than crash.
        return Check(check_id, "blocker", f"{type(exc).__name__}: {exc}")


def static_checks(root: Path) -> list[Check]:
    root = root.resolve()
    checks: list[Check] = []

    def required_files() -> tuple[str, Any]:
        missing = [item for item in REQUIRED_PROJECT_FILES if not (root / item).is_file()]
        if missing:
            raise ValidationError("required project files are missing", details=missing)
        return "required project files exist", {"count": len(REQUIRED_PROJECT_FILES)}

    checks.append(_check("project.required_files", required_files))

    def policy() -> tuple[str, Any]:
        value = load_policy(root)
        return "strict policy is valid", {
            "id": value["id"],
            "version": value["version"],
            "hard_agent_limit": value["delegation"][
                "hard_max_active_agents_including_primary"
            ],
            "default_agent_target": value["delegation"]["default_max_active_agents"],
            "max_depth": value["delegation"]["max_depth"],
            "op_model": value["model_routing"]["op"]["model"],
            "op_reasoning_effort": value["model_routing"]["op"][
                "reasoning_effort"
            ],
            "model_routed_roles": sorted(value["model_routing"]["roles"]),
        }

    checks.append(_check("policy.strict", policy))

    def workflow() -> tuple[str, Any]:
        value = load_json_yaml(root / ".myloop/workflows/default.yaml")
        stages = value.get("workflow", {}).get("stages", [])
        names = [stage.get("id") for stage in stages]
        expected = ["baseline", "design", "review", "development", "test", "complete"]
        if names != expected:
            raise ValidationError("default workflow stage order is invalid")
        return "default workflow is valid", {"stages": names}

    checks.append(_check("workflow.default", workflow))

    def codex_config() -> tuple[str, Any]:
        with (root / ".codex/config.toml").open("rb") as handle:
            value = tomllib.load(handle)
        if value.get("model") != "gpt-5.6-sol":
            raise ValidationError("project OP model must be gpt-5.6-sol")
        if value.get("model_reasoning_effort") != "high":
            raise ValidationError("project OP reasoning effort must be high")
        features = value.get("features", {})
        if features.get("multi_agent") is not True:
            raise ValidationError("project config must enable multi_agent")
        if features.get("hooks") is not True:
            raise ValidationError("project config must enable hooks")
        v2 = features.get("multi_agent_v2")
        if not isinstance(v2, dict) or v2.get("enabled") is not True:
            raise ValidationError("project config must enable multi_agent_v2")
        total_cap = v2.get("max_concurrent_threads_per_session")
        if total_cap != 20:
            raise ValidationError(
                "project config must cap total MultiAgentV2 slots at 20",
                details={"observed": total_cap, "required": 20},
            )
        return "project Codex TOML is syntactically valid", {
            "multi_agent_v2_enabled": True,
            "native_total_thread_cap": total_cap,
            "cap_includes_primary": True,
            "op_model": value["model"],
            "op_reasoning_effort": value["model_reasoning_effort"],
        }

    checks.append(_check("codex.project_config", codex_config))

    def agents() -> tuple[str, Any]:
        names: set[str] = set()
        for expected in REQUIRED_AGENTS:
            path = root / ".codex/agents" / f"{expected}.toml"
            if not path.is_file():
                raise ValidationError(f"custom agent is missing: {expected}")
            with path.open("rb") as handle:
                value = tomllib.load(handle)
            missing = {
                "name",
                "description",
                "developer_instructions",
                "sandbox_mode",
            } - value.keys()
            if missing:
                raise ValidationError(
                    f"custom agent fields are missing: {expected}",
                    details=sorted(missing),
                )
            pinned_model_fields = sorted(
                {"model", "model_reasoning_effort"} & value.keys()
            )
            if pinned_model_fields:
                raise ValidationError(
                    f"custom agent must leave model selection to OP: {expected}",
                    details=pinned_model_fields,
                )
            if value["name"] in names:
                raise ValidationError(f"duplicate custom agent name: {value['name']}")
            names.add(value["name"])
            skill_config = value.get("skills", {}).get("config")
            if not isinstance(skill_config, list) or not skill_config:
                raise ValidationError(
                    f"custom agent must explicitly configure skills: {expected}"
                )
        return "custom agent files are valid", {"agents": sorted(names)}

    checks.append(_check("codex.custom_agents", agents))

    def hooks() -> tuple[str, Any]:
        value = json.loads((root / ".codex/hooks.json").read_text(encoding="utf-8"))
        configured = set(value.get("hooks", {}))
        required = {"SubagentStart", "PreToolUse", "SubagentStop", "Stop"}
        missing = sorted(required - configured)
        if missing:
            raise ValidationError("lifecycle hooks are missing", details=missing)
        return "required lifecycle hooks are configured", {"events": sorted(required)}

    checks.append(_check("codex.hooks", hooks))

    def skills() -> tuple[str, Any]:
        for name in REQUIRED_SKILLS:
            path = root / ".agents/skills" / name / "SKILL.md"
            if not path.is_file():
                raise ValidationError(f"project Skill is missing: {name}")
            text = path.read_text(encoding="utf-8")
            if not text.startswith("---\n") or f"name: {name}\n" not in text:
                raise ValidationError(f"project Skill frontmatter is invalid: {name}")
        resolver = SkillResolver(root)
        resolved = {
            role: resolver.resolve(
                run_id=f"preflight-{role}", role=role, task_domains=[]
            )["resolved_skill_set_digest"]
            for role in ("op", "designer", "reviewer", "developer", "tester")
        }
        return "required role Skill packs resolve without installation", resolved

    checks.append(_check("skills.preflight", skills))
    return checks


def runtime_checks(root: Path) -> list[Check]:
    root = root.resolve()
    checks: list[Check] = []
    doctor_env = {**os.environ, "NO_COLOR": "1"}
    if doctor_env.get("TERM") in {None, "", "dumb"}:
        doctor_env["TERM"] = "xterm-256color"
    checks.append(
        Check(
            "runtime.python",
            "ok" if sys.version_info >= (3, 11) else "blocker",
            platform.python_version(),
            {"required": ">=3.11"},
        )
    )

    def git() -> tuple[str, Any]:
        result = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if result.returncode != 0:
            raise ValidationError(
                "no Git repository; strict worktree validation is unavailable"
            )
        return "Git repository detected", {"top_level": result.stdout.strip()}

    checks.append(_check("runtime.git", git))

    def codex_version() -> tuple[str, Any]:
        result = subprocess.run(
            ["codex", "--version"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if result.returncode != 0:
            raise ValidationError("Codex executable is unavailable")
        return result.stdout.strip(), {"executable": "codex"}

    checks.append(_check("runtime.codex_version", codex_version))

    def codex_doctor() -> tuple[str, Any]:
        result = subprocess.run(
            ["codex", "--strict-config", "doctor", "--json"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
            env=doctor_env,
        )
        try:
            payload = json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            diagnostic = (result.stderr or result.stdout).strip()
            if result.returncode != 0:
                raise ValidationError(
                    "Codex doctor failed; no actual Agent may start",
                    details={"diagnostic": diagnostic[-4000:]},
                ) from exc
            raise ValidationError("Codex doctor did not return JSON") from exc
        if payload.get("overallStatus") == "fail":
            failed = {
                check_id: value.get("summary")
                for check_id, value in payload.get("checks", {}).items()
                if value.get("status") == "fail"
            }
            raise ValidationError(
                "Codex doctor reports failures", details={"failed_checks": failed}
            )
        if result.returncode != 0:
            raise ValidationError(
                "Codex doctor exited unsuccessfully",
                details={"returncode": result.returncode},
            )
        return "Codex doctor has no failure", {
            "overall_status": payload.get("overallStatus")
        }

    checks.append(_check("runtime.codex_doctor", codex_doctor))

    def native_agent_cap() -> tuple[str, Any]:
        result = subprocess.run(
            ["codex", "debug", "prompt-input", "probe"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
            env=doctor_env,
        )
        if result.returncode != 0:
            raise ValidationError(
                "Codex could not render the effective Agent concurrency limit",
                details={
                    "returncode": result.returncode,
                    "diagnostic": (result.stderr or result.stdout)[-4000:],
                },
            )
        match = re.search(
            r"There are (\d+) available concurrency slots.*?including you",
            result.stdout,
        )
        if match is None:
            raise ValidationError(
                "Codex prompt does not expose a verifiable total Agent limit"
            )
        total_cap = int(match.group(1))
        if total_cap != 20:
            raise ValidationError(
                "effective Codex Agent limit does not match strict policy",
                details={"observed_total": total_cap, "required_total": 20},
            )
        return "native total Agent cap is effective", {
            "policy_hard_limit_including_primary": 20,
            "observed_total_concurrency_slots": total_cap,
            "cap_includes_primary": True,
        }

    checks.append(_check("runtime.native_agent_cap", native_agent_cap))
    return checks


def report(root: Path, *, include_runtime: bool) -> dict[str, Any]:
    checks = static_checks(root)
    if include_runtime:
        checks.extend(runtime_checks(root))
    statuses = [check.status for check in checks]
    overall = "blocker" if "blocker" in statuses else "ok"
    return {
        "schema_version": 1,
        "overall_status": overall,
        "mode": "doctor" if include_runtime else "static",
        "checks": {check.check_id: check.to_dict() for check in checks},
    }
