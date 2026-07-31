from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Any

from myloop.errors import MyLoopError
from myloop.schemas import ARTIFACT_REQUIRED
from myloop.storage import WorkspaceStore
from myloop.workflow import TERMINAL_TASK_STATUSES, TaskStatus


WRITE_ROLES = {"developer", "implementation_worker"}
WRITE_TOOL_NAMES = {"apply_patch", "Edit", "Write"}
SHELL_WRITE_PATTERN = re.compile(
    r"(^|[;&|]\s*)(rm|mv|cp|mkdir|touch|chmod|chown)\b|"
    r"\bsed\s+-i\b|\btee\b|(^|[^<])>(?!>)|>>"
)


def _root(payload: dict[str, Any]) -> Path:
    return Path(payload.get("cwd") or os.getcwd()).resolve()


def _find_run(
    store: WorkspaceStore, payload: dict[str, Any]
) -> dict[str, Any] | None:
    run_id = payload.get("myloop_run_id") or os.environ.get("MYLOOP_RUN_ID")
    if run_id:
        try:
            return store.load_run(run_id)
        except MyLoopError:
            return None
    turn_id = payload.get("turn_id")
    agent_id = payload.get("agent_id")
    for run in store.list_runs():
        if turn_id and run.get("turn_id") == turn_id:
            return run
        if agent_id and run.get("codex_agent_id") == agent_id:
            return run
    return None


def _deny(reason: str) -> dict[str, Any]:
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }


def on_subagent_start(
    store: WorkspaceStore, payload: dict[str, Any]
) -> dict[str, Any]:
    claim_id = payload.get("claim_id")
    queued = [run for run in store.list_runs() if run.get("launch_claim", {}).get("claim_id") == claim_id]
    if len(queued) != 1 or queued[0].get("launch_claim", {}).get("status") != "PREPARED":
        return {
            "systemMessage": "MyLoop requires an explicit prepared launch claim; tool access is denied."
        }
    run = queued[0]
    run.update(
        {
            "status": "RUNNING",
            "turn_id": payload.get("turn_id"),
            "codex_agent_id": payload.get("agent_id"),
            "session_id": payload.get("session_id"),
        }
    )
    run["launch_claim"].update({"status": "BOUND", "codex_agent_id": payload.get("agent_id"), "session_id": payload.get("session_id"), "turn_id": payload.get("turn_id")})
    store.save_run(run)
    context = "MyLoop Run " + run["run_id"]
    envelope_path = run.get("context_envelope_path")
    if envelope_path:
        try:
            envelope = store.read_json(Path(envelope_path))
            context += "\nContextEnvelope: " + json.dumps(
                envelope, ensure_ascii=False, sort_keys=True
            )
        except MyLoopError:
            context += "\nContextEnvelope is unavailable; stop with blocked status."
    return {
        "hookSpecificOutput": {
            "hookEventName": "SubagentStart",
            "additionalContext": context,
        }
    }


def on_pre_tool_use(
    store: WorkspaceStore, payload: dict[str, Any]
) -> dict[str, Any]:
    run = _find_run(store, payload)
    if run is None:
        return _deny("No registered MyLoop Run mapping exists for this tool call.")
    role = run["role"]
    tool_name = payload.get("tool_name", "")
    tool_input = payload.get("tool_input") or {}
    allowed_tools = set(run.get("effective_permission", {}).get("allowed_tools", []))
    if allowed_tools and tool_name not in allowed_tools:
        return _deny(f"Tool {tool_name} is outside the Context Envelope allowlist.")
    if tool_name in WRITE_TOOL_NAMES and role not in WRITE_ROLES:
        return _deny(f"Role {role} may not edit product files.")
    if tool_name == "Bash":
        command = str(tool_input.get("command", ""))
        if SHELL_WRITE_PATTERN.search(command) and role not in WRITE_ROLES:
            return _deny(f"Role {role} may not run a shell write command.")
    return {}


def on_subagent_stop(
    store: WorkspaceStore, payload: dict[str, Any]
) -> dict[str, Any]:
    run = _find_run(store, payload)
    if run is None:
        return {"systemMessage": "Unmapped subagent stopped; output was not accepted."}
    message = payload.get("last_assistant_message")
    valid = False
    if isinstance(message, str):
        try:
            outcome = json.loads(message)
            required = ARTIFACT_REQUIRED["RunOutcome"]
            valid = isinstance(outcome, dict) and required.issubset(outcome)
        except json.JSONDecodeError:
            valid = False
    if not valid and not payload.get("stop_hook_active"):
        return {
            "decision": "block",
            "reason": "Return one valid structured RunOutcome JSON object.",
        }
    return {"continue": True}


def on_stop(store: WorkspaceStore, payload: dict[str, Any]) -> dict[str, Any]:
    tasks_dir = store.control / "state/tasks"
    if not tasks_dir.exists():
        return {"continue": True}
    non_terminal = []
    for path in tasks_dir.glob("*.json"):
        task = store.read_json(path)
        if TaskStatus(task["status"]) not in TERMINAL_TASK_STATUSES:
            non_terminal.append(task["task_id"])
    if non_terminal and not payload.get("stop_hook_active"):
        return {
            "decision": "block",
            "reason": "MyLoop task is non-terminal: " + ", ".join(sorted(non_terminal)),
        }
    return {"continue": True}


def handle(payload: dict[str, Any]) -> dict[str, Any]:
    store = WorkspaceStore(_root(payload))
    event = payload.get("hook_event_name")
    if event == "SubagentStart":
        return on_subagent_start(store, payload)
    if event == "PreToolUse":
        return on_pre_tool_use(store, payload)
    if event == "SubagentStop":
        return on_subagent_stop(store, payload)
    if event == "Stop":
        return on_stop(store, payload)
    return {}


def main() -> int:
    try:
        payload = json.load(sys.stdin)
        response = handle(payload)
        if response:
            json.dump(response, sys.stdout, ensure_ascii=False)
            sys.stdout.write("\n")
        return 0
    except Exception as exc:
        json.dump(
            {"systemMessage": f"MyLoop hook error: {type(exc).__name__}: {exc}"},
            sys.stdout,
            ensure_ascii=False,
        )
        sys.stdout.write("\n")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
