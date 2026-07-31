#!/usr/bin/env python3
"""Dependency-free MCP bridge for the bundled MyLoop runtime."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any


PLUGIN_ROOT = Path(__file__).resolve().parent
LAUNCHER = PLUGIN_ROOT / "payload" / "scripts" / "myloop"
PLUGIN_VERSION = json.loads(
    (PLUGIN_ROOT / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8")
)["version"]
SUPPORTED_PROTOCOL_VERSIONS = {
    "2024-11-05",
    "2025-03-26",
    "2025-06-18",
    "2025-11-25",
}
LATEST_PROTOCOL_VERSION = "2025-11-25"

ROOT_SCHEMA = {
    "type": "string",
    "description": "Absolute path to the target Git workspace.",
}

TOOLS = [
    {
        "name": "myloop_initialize",
        "title": "Initialize MyLoop workspace",
        "description": (
            "Initialize a target workspace from the runtime bundled with this "
            "plugin. If more project facts are needed, returns a resumable "
            "session instead of prompting."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "root": ROOT_SCHEMA,
                "session_id": {
                    "type": "string",
                    "description": "Pending init session to resume or cancel.",
                },
                "answers": {
                    "type": "object",
                    "description": (
                        "Answers for a resumed session: purpose, outcomes, "
                        "constraints, and commands."
                    ),
                    "additionalProperties": {"type": "string"},
                },
                "cancel": {
                    "type": "boolean",
                    "default": False,
                    "description": "Cancel the pending init session.",
                },
            },
            "required": ["root"],
            "additionalProperties": False,
        },
        "annotations": {
            "title": "Initialize MyLoop workspace",
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "myloop_upgrade",
        "title": "Upgrade MyLoop workspace",
        "description": (
            "Plan or apply a managed-file upgrade from this plugin's bundled "
            "runtime. Local conflicts are reported and force requires an "
            "explicit true value."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "root": ROOT_SCHEMA,
                "apply": {
                    "type": "boolean",
                    "default": False,
                    "description": "Apply a conflict-free upgrade plan.",
                },
                "force": {
                    "type": "boolean",
                    "default": False,
                    "description": "Back up and replace conflicting managed files.",
                },
            },
            "required": ["root"],
            "additionalProperties": False,
        },
        "annotations": {
            "title": "Upgrade MyLoop workspace",
            "readOnlyHint": False,
            "destructiveHint": True,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "myloop_validate",
        "title": "Validate MyLoop workspace",
        "description": (
            "Run static validation or the full runtime doctor for an initialized "
            "workspace."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "root": ROOT_SCHEMA,
                "mode": {
                    "type": "string",
                    "enum": ["static", "doctor"],
                    "default": "static",
                },
            },
            "required": ["root"],
            "additionalProperties": False,
        },
        "annotations": {
            "title": "Validate MyLoop workspace",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "myloop_goal",
        "title": "Manage MyLoop Goal",
        "description": (
            "Create, inspect, list, pause, resume, block, complete, or record "
            "usage for an explicit persistent MyLoop Goal."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "root": ROOT_SCHEMA,
                "action": {
                    "type": "string",
                    "enum": [
                        "create",
                        "status",
                        "list",
                        "pause",
                        "resume",
                        "block",
                        "complete",
                        "record_usage",
                    ],
                },
                "objective": {
                    "type": "string",
                    "description": "Exact objective for create.",
                },
                "goal_id": {
                    "type": "string",
                    "description": "Explicit Goal identifier when needed.",
                },
                "token_budget": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "Optional user-specified token budget.",
                },
                "reason": {
                    "type": "string",
                    "description": "Required reason for block.",
                },
                "tokens": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "Newly observed token delta for record_usage.",
                },
            },
            "required": ["root", "action"],
            "additionalProperties": False,
        },
        "annotations": {
            "title": "Manage MyLoop Goal",
            "readOnlyHint": False,
            "destructiveHint": True,
            "idempotentHint": False,
            "openWorldHint": False,
        },
    },
    {
        "name": "myloop_command",
        "title": "Run MyLoop command",
        "description": (
            "Run an advanced MyLoop CLI command through the bundled runtime. "
            "Pass only arguments after the global --root option. Use the focused "
            "initialize, upgrade, validate, and Goal tools for those "
            "operations."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "root": ROOT_SCHEMA,
                "arguments": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                    "description": (
                        "CLI arguments such as "
                        "['workflow', 'list'] or "
                        "['task', 'status', '--task-id', 'task-1']."
                    ),
                },
            },
            "required": ["root", "arguments"],
            "additionalProperties": False,
        },
        "annotations": {
            "title": "Run advanced MyLoop command",
            "readOnlyHint": False,
            "destructiveHint": True,
            "idempotentHint": False,
            "openWorldHint": True,
        },
    },
]


def _jsonrpc_result(request_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _jsonrpc_error(
    request_id: Any, code: int, message: str, data: Any | None = None
) -> dict[str, Any]:
    error: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return {"jsonrpc": "2.0", "id": request_id, "error": error}


def _require_root(arguments: dict[str, Any]) -> Path:
    value = arguments.get("root")
    if not isinstance(value, str) or not value.strip():
        raise ValueError("root must be a non-empty absolute path")
    root = Path(value).expanduser()
    if not root.is_absolute():
        raise ValueError("root must be an absolute path")
    return root.resolve()


def _run_cli(root: Path, arguments: list[str]) -> dict[str, Any]:
    if not LAUNCHER.is_file():
        raise RuntimeError(f"bundled MyLoop launcher is missing: {LAUNCHER}")
    execution_root = root if root.is_dir() else root.parent
    if not execution_root.is_dir():
        raise ValueError(f"workspace parent does not exist: {root.parent}")
    completed = subprocess.run(
        [
            sys.executable,
            str(LAUNCHER),
            "--root",
            str(root),
            *arguments,
            "--json",
        ],
        cwd=execution_root,
        check=False,
        capture_output=True,
        text=True,
    )
    stdout = completed.stdout.strip()
    stderr = completed.stderr.strip()
    try:
        payload = json.loads(stdout) if stdout else None
    except json.JSONDecodeError:
        payload = None
    result: dict[str, Any] = {
        "exitCode": completed.returncode,
        "result": payload,
    }
    if stderr:
        result["stderr"] = stderr
    if payload is None and stdout:
        result["stdout"] = stdout
    return result


def _tool_result(payload: dict[str, Any], *, is_error: bool = False) -> dict[str, Any]:
    return {
        "content": [
            {
                "type": "text",
                "text": json.dumps(
                    payload,
                    ensure_ascii=False,
                    indent=2,
                    sort_keys=True,
                ),
            }
        ],
        "structuredContent": payload,
        "isError": is_error,
    }


def _call_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    root = _require_root(arguments)
    if name == "myloop_initialize":
        cli_arguments = ["init"]
        session_id = arguments.get("session_id")
        answers = arguments.get("answers")
        cancel = arguments.get("cancel", False)
        if answers is not None and cancel:
            raise ValueError("answers and cancel are mutually exclusive")
        if session_id is not None:
            if not isinstance(session_id, str) or not session_id:
                raise ValueError("session_id must be a non-empty string")
            cli_arguments.extend(["--resume", session_id])
        if answers is not None:
            if session_id is None:
                raise ValueError("answers require session_id")
            if not isinstance(answers, dict) or not all(
                isinstance(key, str) and isinstance(value, str)
                for key, value in answers.items()
            ):
                raise ValueError("answers must be an object of string values")
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                suffix=".json",
                delete=False,
            ) as answer_file:
                json.dump(
                    answers,
                    answer_file,
                    ensure_ascii=False,
                    sort_keys=True,
                )
                answer_path = Path(answer_file.name)
            try:
                return _run_cli(
                    root,
                    [
                        *cli_arguments,
                        "--answers",
                        str(answer_path),
                    ],
                )
            finally:
                answer_path.unlink(missing_ok=True)
        if cancel:
            if session_id is None:
                raise ValueError("cancel requires session_id")
            cli_arguments.append("--cancel")
        return _run_cli(root, cli_arguments)

    if name == "myloop_upgrade":
        cli_arguments = ["upgrade"]
        if arguments.get("apply", False):
            cli_arguments.append("--apply")
        if arguments.get("force", False):
            if not arguments.get("apply", False):
                raise ValueError("force requires apply=true")
            cli_arguments.append("--force")
        return _run_cli(root, cli_arguments)

    if name == "myloop_validate":
        mode = arguments.get("mode", "static")
        if mode not in {"static", "doctor"}:
            raise ValueError("mode must be 'static' or 'doctor'")
        return _run_cli(
            root,
            ["validate-static" if mode == "static" else "doctor"],
        )

    if name == "myloop_goal":
        action = arguments.get("action")
        action_commands = {
            "create": "create",
            "status": "status",
            "list": "list",
            "pause": "pause",
            "resume": "resume",
            "block": "block",
            "complete": "complete",
            "record_usage": "record-usage",
        }
        if action not in action_commands:
            raise ValueError(f"unsupported Goal action: {action}")
        cli_arguments = ["goal", action_commands[action]]

        goal_id = arguments.get("goal_id")
        if goal_id is not None:
            if not isinstance(goal_id, str) or not goal_id:
                raise ValueError("goal_id must be a non-empty string")
            cli_arguments.extend(["--goal-id", goal_id])

        if action == "create":
            objective = arguments.get("objective")
            if not isinstance(objective, str) or not objective.strip():
                raise ValueError("create requires a non-empty objective")
            cli_arguments.extend(["--objective", objective])
            token_budget = arguments.get("token_budget")
            if token_budget is not None:
                if not isinstance(token_budget, int) or token_budget < 1:
                    raise ValueError("token_budget must be a positive integer")
                cli_arguments.extend(["--token-budget", str(token_budget)])
        elif action == "block":
            reason = arguments.get("reason")
            if not isinstance(reason, str) or not reason.strip():
                raise ValueError("block requires a non-empty reason")
            cli_arguments.extend(["--reason", reason])
        elif action == "record_usage":
            tokens = arguments.get("tokens")
            if not isinstance(tokens, int) or tokens < 1:
                raise ValueError(
                    "record_usage requires a positive integer token delta"
                )
            cli_arguments.extend(["--tokens", str(tokens)])

        return _run_cli(root, cli_arguments)

    if name == "myloop_command":
        cli_arguments = arguments.get("arguments")
        if not isinstance(cli_arguments, list) or not cli_arguments:
            raise ValueError("arguments must be a non-empty string array")
        if not all(isinstance(value, str) for value in cli_arguments):
            raise ValueError("arguments must contain only strings")
        if cli_arguments[0] in {
            "init",
            "upgrade",
            "doctor",
            "validate-static",
            "goal",
        }:
            raise ValueError(
                "use myloop_initialize, myloop_upgrade, myloop_validate, "
                "or myloop_goal "
                f"for {cli_arguments[0]}"
            )
        if "--root" in cli_arguments:
            raise ValueError("arguments must not override the root parameter")
        return _run_cli(root, list(cli_arguments))

    raise ValueError(f"unknown tool: {name}")


def _handle_request(message: dict[str, Any]) -> dict[str, Any] | None:
    request_id = message.get("id")
    method = message.get("method")

    if request_id is None:
        return None

    if method == "initialize":
        params = message.get("params")
        requested = (
            params.get("protocolVersion")
            if isinstance(params, dict)
            else None
        )
        protocol_version = (
            requested
            if requested in SUPPORTED_PROTOCOL_VERSIONS
            else LATEST_PROTOCOL_VERSION
        )
        return _jsonrpc_result(
            request_id,
            {
                "protocolVersion": protocol_version,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {
                    "name": "myloop",
                    "title": "MyLoop Harness",
                    "version": PLUGIN_VERSION,
                },
                "instructions": (
                    "Use focused MyLoop tools for workspace initialization, "
                    "upgrade, validation, and harness commands."
                ),
            },
        )

    if method == "ping":
        return _jsonrpc_result(request_id, {})

    if method == "tools/list":
        return _jsonrpc_result(request_id, {"tools": TOOLS})

    if method == "tools/call":
        params = message.get("params")
        if not isinstance(params, dict):
            return _jsonrpc_error(request_id, -32602, "invalid tools/call params")
        name = params.get("name")
        arguments = params.get("arguments", {})
        if not isinstance(name, str) or not isinstance(arguments, dict):
            return _jsonrpc_error(request_id, -32602, "invalid tools/call params")
        try:
            payload = _call_tool(name, arguments)
            is_error = (
                payload["result"] is None
                or payload["exitCode"] not in {0, 2}
            )
            return _jsonrpc_result(
                request_id,
                _tool_result(payload, is_error=is_error),
            )
        except (OSError, RuntimeError, ValueError) as exc:
            return _jsonrpc_result(
                request_id,
                _tool_result(
                    {
                        "error": "tool_error",
                        "message": f"{type(exc).__name__}: {exc}",
                    },
                    is_error=True,
                ),
            )

    return _jsonrpc_error(request_id, -32601, f"method not found: {method}")


def main() -> int:
    for raw_line in sys.stdin:
        try:
            message = json.loads(raw_line)
            if not isinstance(message, dict):
                raise ValueError("message must be a JSON object")
            response = _handle_request(message)
        except (json.JSONDecodeError, ValueError) as exc:
            response = _jsonrpc_error(None, -32700, f"parse error: {exc}")
        if response is not None:
            sys.stdout.write(
                json.dumps(response, ensure_ascii=False, separators=(",", ":"))
                + "\n"
            )
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
