import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / "hooks" / "goldenboy_pretool_hook.py"


def _run(tmp_path, stdin):
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_PROJECT_DIR"}
    out = subprocess.run(
        [sys.executable, str(HOOK)], input=stdin, capture_output=True, text=True, cwd=tmp_path, env=env
    )
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)["hookSpecificOutput"] if out.stdout.strip() else None


def _event(tmp_path, tool, **tool_input):
    return json.dumps({"tool_name": tool, "tool_input": tool_input, "cwd": str(tmp_path), "session_id": "s1"})


@pytest.mark.parametrize("tool,tool_input,decision", [
    ("Bash", {"command": "rm -fr /"}, "deny"),
    ("Bash", {"command": "git push origin main"}, "ask"),
    ("Read", {"file_path": "{root}/.env"}, "deny"),
    ("Write", {"file_path": "{root}/config/server.pem"}, "deny"),
    ("Bash", {"command": "ls -la"}, None),
    ("Edit", {"file_path": "{root}/src/app.py"}, None),
    ("Read", {"file_path": "{root}/.env.example"}, None),
])
def test_decisions(tmp_path, tool, tool_input, decision):
    filled = {k: v.replace("{root}", str(tmp_path)) for k, v in tool_input.items()}
    result = _run(tmp_path, _event(tmp_path, tool, **filled))
    assert (result and result["permissionDecision"]) == decision


def test_parent_directory_name_does_not_block_the_project(tmp_path):
    project = tmp_path / "secret-project"
    project.mkdir()
    assert _run(project, _event(project, "Read", file_path=str(project / "main.py"))) is None


def test_blocked_calls_are_audited(tmp_path):
    _run(tmp_path, _event(tmp_path, "Bash", command="rm -fr /"))
    log = (tmp_path / ".goldenboy" / "audit.jsonl").read_text()
    assert '"decision": "deny"' in log


def test_broken_policy_file_asks_instead_of_allowing(tmp_path):
    (tmp_path / ".goldenboy").mkdir()
    (tmp_path / ".goldenboy" / "policy.json").write_text("{not json")
    result = _run(tmp_path, _event(tmp_path, "Bash", command="ls"))
    assert result["permissionDecision"] == "ask"


def test_unreadable_event_asks(tmp_path):
    assert _run(tmp_path, "not json")["permissionDecision"] == "ask"


def test_settings_example_registers_both_hooks():
    hooks = json.loads((ROOT / "hooks" / "settings.example.json").read_text())["hooks"]
    assert set(hooks) == {"UserPromptSubmit", "PreToolUse"}
