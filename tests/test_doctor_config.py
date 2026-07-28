from __future__ import annotations

import unittest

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


if __name__ == "__main__":
    unittest.main()
