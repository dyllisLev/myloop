from __future__ import annotations

from pathlib import Path
from typing import Any

from myloop.canonical import content_digest, file_digest
from myloop.config import load_json_yaml
from myloop.errors import PermissionDenied, PreflightError, ValidationError


class SkillResolver:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.catalog = load_json_yaml(self.root / ".myloop/skills/catalog.yaml")
        self.bindings = load_json_yaml(self.root / ".myloop/skills/bindings.yaml")

    def _catalog_by_name(self) -> dict[str, dict[str, Any]]:
        entries = self.catalog.get("skills", [])
        if not isinstance(entries, list):
            raise ValidationError("skill catalog skills must be a list")
        return {entry["exact_name"]: entry for entry in entries}

    def _resolve_path(self, entry: dict[str, Any]) -> Path:
        source_path = Path(entry["source_path"]).expanduser()
        if not source_path.is_absolute():
            source_path = self.root / source_path
        return source_path.resolve()

    def resolve(
        self,
        *,
        run_id: str,
        role: str,
        task_domains: list[str],
        child_allowed_skills: set[str] | None = None,
    ) -> dict[str, Any]:
        role_pack = self.bindings.get("role_packs", {}).get(role)
        if not isinstance(role_pack, dict):
            raise PreflightError(f"no skill binding exists for role {role}")
        catalog = self._catalog_by_name()
        required = list(role_pack.get("required", []))
        requested = list(required)
        conditional_skills: list[str] = []
        for domain in sorted(set(task_domains)):
            rule = role_pack.get("conditional", {}).get(domain)
            if rule is None:
                continue
            if isinstance(rule, list):
                names = rule
            elif isinstance(rule, dict) and isinstance(rule.get("choose_one"), list):
                names = self._choose_one(rule["choose_one"], catalog, role)
                if not names:
                    raise PreflightError(
                        f"required task-domain capability is unresolved: {domain}"
                    )
            else:
                raise ValidationError(f"invalid skill binding for domain {domain}")
            conditional_skills.extend(names)
            requested.extend(names)

        selected: list[dict[str, Any]] = []
        unresolved: list[str] = []
        conflict_groups: dict[str, str] = {}
        for name in dict.fromkeys(requested):
            entry = catalog.get(name)
            if entry is None:
                unresolved.append(name)
                continue
            if role not in entry.get("allowed_roles", []):
                raise PermissionDenied(f"skill {name} is not allowed for role {role}")
            path = self._resolve_path(entry)
            skill_file = path / "SKILL.md" if path.is_dir() else path
            if not skill_file.is_file():
                unresolved.append(name)
                continue
            actual_digest = file_digest(skill_file)
            declared = entry.get("content_digest")
            if declared and declared != actual_digest:
                raise PreflightError(
                    f"skill digest drift: {name}",
                    details={"declared": declared, "actual": actual_digest},
                )
            conflict_group = entry.get("conflict_group")
            if conflict_group:
                previous = conflict_groups.get(conflict_group)
                if previous and previous != name:
                    raise PreflightError(
                        f"conflicting skills selected: {previous}, {name}"
                    )
                conflict_groups[conflict_group] = name
            selected.append(
                {
                    "logical_capability": entry["logical_capability"],
                    "exact_name": name,
                    "source_scope": entry["source_scope"],
                    "source_path": str(path),
                    "version": str(entry["version"]),
                    "content_digest": actual_digest,
                    "activation_reason": (
                        "required" if name in required else "task_domain"
                    ),
                }
            )
        unresolved_required = sorted(set(required) & set(unresolved))
        if unresolved_required:
            raise PreflightError(
                "required skills are unresolved; runtime installation is disabled",
                details={"unresolved_required": unresolved_required},
            )
        unresolved_conditional = sorted(set(conditional_skills) & set(unresolved))
        if unresolved_conditional:
            raise PreflightError(
                "task-domain capabilities are unresolved; runtime installation is disabled",
                details={"unresolved_capabilities": unresolved_conditional},
            )
        selected_names = {entry["exact_name"] for entry in selected}
        if child_allowed_skills is not None and not selected_names.issubset(
            child_allowed_skills
        ):
            raise PermissionDenied(
                "child resolved skills exceed Lead scope",
                details={"excess": sorted(selected_names - child_allowed_skills)},
            )
        result = {
            "run_id": run_id,
            "role": role,
            "task_domains": sorted(set(task_domains)),
            "required_skills": required,
            "conditional_skills": conditional_skills,
            "selected_skills": sorted(selected, key=lambda entry: entry["exact_name"]),
            "disabled_conflicting_skills": self._disabled_conflicts(
                catalog, selected_names
            ),
            "unresolved_capabilities": sorted(unresolved),
            "resolution_policy_version": self.bindings.get("schema_version", 1),
        }
        result["resolved_skill_set_digest"] = content_digest(
            {key: value for key, value in result.items() if key != "run_id"}
        )
        return result

    @staticmethod
    def _choose_one(
        candidates: list[str], catalog: dict[str, dict[str, Any]], role: str
    ) -> list[str]:
        available = [
            name
            for name in candidates
            if name in catalog and role in catalog[name].get("allowed_roles", [])
        ]
        return available[:1]

    @staticmethod
    def _disabled_conflicts(
        catalog: dict[str, dict[str, Any]], selected_names: set[str]
    ) -> list[str]:
        selected_groups = {
            entry.get("conflict_group")
            for name, entry in catalog.items()
            if name in selected_names and entry.get("conflict_group")
        }
        return sorted(
            name
            for name, entry in catalog.items()
            if name not in selected_names
            and entry.get("conflict_group") in selected_groups
        )
