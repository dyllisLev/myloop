from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
PLUGIN_ROOT = ROOT / "plugins" / "myloop"


class McpSession:
    def __init__(self, *, env: dict[str, str] | None = None) -> None:
        self.process = subprocess.Popen(
            [sys.executable, "mcp_server.py"],
            cwd=PLUGIN_ROOT,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )
        self._request_id = 0

    def close(self) -> None:
        assert self.process.stdin is not None
        assert self.process.stdout is not None
        assert self.process.stderr is not None
        self.process.stdin.close()
        self.process.wait(timeout=5)
        self.process.stdout.close()
        self.process.stderr.close()

    def notify(self, method: str) -> None:
        assert self.process.stdin is not None
        self.process.stdin.write(
            json.dumps({"jsonrpc": "2.0", "method": method}) + "\n"
        )
        self.process.stdin.flush()

    def request(
        self, method: str, params: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        assert self.process.stdin is not None
        assert self.process.stdout is not None
        self._request_id += 1
        message: dict[str, Any] = {
            "jsonrpc": "2.0",
            "id": self._request_id,
            "method": method,
        }
        if params is not None:
            message["params"] = params
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()
        return json.loads(self.process.stdout.readline())


class PluginMcpTests(unittest.TestCase):
    def setUp(self) -> None:
        self.session = McpSession()
        response = self.session.request(
            "initialize",
            {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "test", "version": "1"},
            },
        )
        self.assertEqual("2025-11-25", response["result"]["protocolVersion"])
        self.session.notify("notifications/initialized")

    def tearDown(self) -> None:
        self.session.close()

    def test_lists_focused_and_advanced_tools(self) -> None:
        response = self.session.request("tools/list", {})

        self.assertEqual(
            {
                "myloop_initialize",
                "myloop_upgrade",
                "myloop_validate",
                "myloop_goal",
                "myloop_command",
            },
            {tool["name"] for tool in response["result"]["tools"]},
        )

    def test_runs_bundled_runtime_without_global_cli(self) -> None:
        response = self.session.request(
            "tools/call",
            {
                "name": "myloop_command",
                "arguments": {
                    "root": str(ROOT),
                    "arguments": ["workflow", "list"],
                },
            },
        )
        result = response["result"]

        self.assertFalse(result["isError"])
        self.assertEqual(0, result["structuredContent"]["exitCode"])
        self.assertGreater(
            len(result["structuredContent"]["result"]["profiles"]),
            0,
        )

    def test_rejects_relative_workspace_root(self) -> None:
        response = self.session.request(
            "tools/call",
            {
                "name": "myloop_validate",
                "arguments": {"root": ".", "mode": "static"},
            },
        )

        self.assertTrue(response["result"]["isError"])
        self.assertIn(
            "root must be an absolute path",
            response["result"]["structuredContent"]["message"],
        )

    def test_initializes_and_validates_from_bundled_payload(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            target = root / "target"
            clean_home = root / "home"
            clean_home.mkdir()
            session = McpSession(
                env={**os.environ, "HOME": str(clean_home)}
            )
            try:
                pending_response = session.request(
                    "tools/call",
                    {
                        "name": "myloop_initialize",
                        "arguments": {"root": str(target)},
                    },
                )
                pending = pending_response["result"]["structuredContent"][
                    "result"
                ]
                completed_response = session.request(
                    "tools/call",
                    {
                        "name": "myloop_initialize",
                        "arguments": {
                            "root": str(target),
                            "session_id": pending["session_id"],
                            "answers": {
                                "purpose": "exercise the bundled harness",
                                "outcomes": "one validated workspace",
                                "constraints": "offline",
                                "commands": "python -m unittest",
                            },
                        },
                    },
                )
                validation_response = session.request(
                    "tools/call",
                    {
                        "name": "myloop_validate",
                        "arguments": {"root": str(target), "mode": "static"},
                    },
                )
                goal_response = session.request(
                    "tools/call",
                    {
                        "name": "myloop_goal",
                        "arguments": {
                            "root": str(target),
                            "action": "create",
                            "goal_id": "goal-visible",
                            "objective": "exercise the visible Goal workflow",
                            "token_budget": 1000,
                        },
                    },
                )
                goal_status_response = session.request(
                    "tools/call",
                    {
                        "name": "myloop_goal",
                        "arguments": {
                            "root": str(target),
                            "action": "status",
                            "goal_id": "goal-visible",
                        },
                    },
                )
            finally:
                session.close()

            completed = completed_response["result"]["structuredContent"]
            validation = validation_response["result"]["structuredContent"]
            goal = goal_response["result"]["structuredContent"]
            goal_status = goal_status_response["result"]["structuredContent"]
            self.assertEqual("needs_input", pending["status"])
            self.assertEqual("initialized", completed["result"]["status"])
            self.assertTrue((target / "AGENTS.md").is_file())
            self.assertTrue(
                (target / ".agents/skills/ponytail/SKILL.md").is_file()
            )
            self.assertEqual("ok", validation["result"]["overall_status"])
            self.assertEqual(0, goal["exitCode"])
            self.assertEqual("goal-visible", goal["result"]["goal_id"])
            self.assertEqual("ACTIVE", goal_status["result"]["status"])

    def test_generic_command_routes_goal_to_focused_tool(self) -> None:
        response = self.session.request(
            "tools/call",
            {
                "name": "myloop_command",
                "arguments": {
                    "root": str(ROOT),
                    "arguments": ["goal", "list"],
                },
            },
        )

        result = response["result"]
        self.assertTrue(result["isError"])
        self.assertIn(
            "myloop_goal",
            result["structuredContent"]["message"],
        )


if __name__ == "__main__":
    unittest.main()
