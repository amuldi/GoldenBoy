#!/usr/bin/env python3
"""Claude Code `PreToolUse` hook: runs each tool call through Golden Boy's
`PolicyEngine` before it executes.

DENY blocks the call, REQUIRE_APPROVAL makes Claude Code ask the user, and
ALLOW prints nothing, so Claude Code's normal permission flow still applies
(this hook never auto-approves anything).

Unlike the advisory prompt hook, failures here are not silently ignored: if
the policy cannot be evaluated (broken policy file, goldenboy not
importable), the user is asked. Command analysis is a guard against
mistakes, not a sandbox -- see `goldenboy.core.command_analysis`.

Policy and audit files are read from `$CLAUDE_PROJECT_DIR/.goldenboy/`
(falling back to the event's `cwd`).
"""
import json
import os
import sys
from typing import Optional, Tuple

# Allow running straight from a clone, without `pip install`.
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# tool name -> keys in `tool_input` that name a file the tool reads or writes.
_PATH_KEYS = {
    "Read": ("file_path",),
    "Write": ("file_path",),
    "Edit": ("file_path",),
    "MultiEdit": ("file_path",),
    "NotebookEdit": ("notebook_path",),
    "Grep": ("path",),
}


def _relative(path: str, root: str) -> str:
    """Paths inside the project are judged relative to it, so a parent
    directory that happens to match a pattern does not block everything."""
    if root and os.path.isabs(path):
        relative = os.path.relpath(path, root)
        if not relative.startswith(".."):
            return relative
    return path


def decide(event: dict) -> Optional[Tuple[str, str]]:
    """`(permissionDecision, reason)`, or None to stay out of the way."""
    from goldenboy.core.audit import AuditStore
    from goldenboy.core.governance import ActionRequest, PolicyConfig, PolicyEngine, PolicyVerdict

    tool = str(event.get("tool_name") or "")
    tool_input = event.get("tool_input") or {}
    root = os.environ.get("CLAUDE_PROJECT_DIR") or str(event.get("cwd") or "")
    state_dir = os.path.join(root, ".goldenboy") if root else ".goldenboy"

    command = tool_input.get("command") if tool == "Bash" else None
    paths = [
        _relative(str(tool_input[key]), root)
        for key in _PATH_KEYS.get(tool, ())
        if tool_input.get(key)
    ]
    config = PolicyConfig.load(os.path.join(state_dir, "policy.json"))
    request = ActionRequest(tool=tool, command=command, file_paths=paths)
    result = PolicyEngine(config=config).evaluate(request)
    if result.verdict is PolicyVerdict.ALLOW:
        return None
    try:  # the audit trail must never change the decision
        PolicyEngine(config=config, audit_store=AuditStore(history_dir=state_dir)).evaluate(
            request, task_id=event.get("session_id")
        )
    except Exception:
        pass
    decision = "deny" if result.verdict is PolicyVerdict.DENY else "ask"
    return decision, f"[Golden Boy] {result.reason} ({result.reason_code})"


def main() -> int:
    try:
        outcome = decide(json.load(sys.stdin))
    except Exception as e:
        outcome = ("ask", f"[Golden Boy] policy could not be evaluated: {e}")
    if outcome:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": outcome[0],
            "permissionDecisionReason": outcome[1],
        }}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
