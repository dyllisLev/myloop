from __future__ import annotations

import unittest
import tomllib

from myloop.doctor import static_checks
from tests.helpers import PROJECT_ROOT


class DoctorConfigTests(unittest.TestCase):
    def test_project_declares_verified_v2_total_cap(self) -> None:
        check = next(
            item
            for item in static_checks(PROJECT_ROOT)
            if item.check_id == "codex.project_config"
        )

        self.assertEqual(check.status, "ok")
        self.assertEqual(check.details["native_total_thread_cap"], 20)
        self.assertTrue(check.details["multi_agent_v2_enabled"])
        self.assertEqual(check.details["op_model"], "gpt-5.6-sol")
        self.assertEqual(check.details["op_reasoning_effort"], "high")

    def test_custom_agents_leave_model_selection_to_op(self) -> None:
        for path in (PROJECT_ROOT / ".codex/agents").glob("*.toml"):
            contents = path.read_text(encoding="utf-8")
            self.assertNotRegex(contents, r"(?m)^model\s*=")
            self.assertNotRegex(contents, r"(?m)^model_reasoning_effort\s*=")

    def test_developer_roles_enable_bundled_ponytail(self) -> None:
        for name in ("developer", "implementation_worker"):
            config = tomllib.loads(
                (
                    PROJECT_ROOT / ".codex/agents" / f"{name}.toml"
                ).read_text(encoding="utf-8")
            )
            enabled_paths = {
                item["path"]
                for item in config["skills"]["config"]
                if item["enabled"]
            }
            self.assertIn(
                ".agents/skills/ponytail/SKILL.md",
                enabled_paths,
                name,
            )


if __name__ == "__main__":
    unittest.main()
