"""Token-level analysis of shell commands for the Policy Engine.

Regex rules over raw command text miss trivial rewrites (`rm -fr /` vs
`rm -rf /`, `git -C . push -f`). This module tokenizes the command with
`shlex`, splits it into simple commands, and inspects program names, flags
and targets.

This is a guard against mistakes, NOT a security boundary: variables,
aliases, generated scripts, other interpreters and encodings can all get
past static analysis. Run untrusted agents in a sandbox.
"""
import os
import posixpath
import re
import shlex
from dataclasses import dataclass
from typing import Callable, List, Optional, Tuple

_SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "fish"}
_DOWNLOADERS = {"curl", "wget"}
_PIPE_INTERPRETERS = _SHELLS | {"python", "python3", "perl", "ruby", "node"}
_WRAPPERS = {"sudo", "doas", "env", "command", "nohup", "time", "nice", "exec", "xargs", "stdbuf"}
# Wrapper options that consume the following token.
_WRAPPER_VALUE_FLAGS = {"-u", "-g", "-n", "-I", "-C"}
_FILE_READERS = {
    "cat", "less", "more", "head", "tail", "cp", "mv", "scp", "rsync", "base64", "xxd", "od",
    "strings", "source", ".", "grep", "awk", "sed",
}
# Readers whose first positional argument is a pattern/script, not a file.
_PATTERN_FIRST = {"grep", "awk", "sed"}
_HOME_TARGETS = {"~", "$HOME", "${HOME}"}
_SYSTEM_DIRS = {
    "/", "/bin", "/boot", "/dev", "/etc", "/home", "/lib", "/opt", "/root", "/sbin", "/usr",
    "/var", "/System", "/Library", "/Users", "/Applications",
}
_PROTECTED_BRANCHES = {"main", "master"}
_GIT_GLOBAL_VALUE_FLAGS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace"}
_SEPARATORS = re.compile(r"^[;&|()]+$")
_MAX_NESTING = 3


@dataclass(frozen=True)
class CommandFinding:
    deny: bool  # False means "requires approval"
    reason: str


def _tokenize(command: str) -> List[str]:
    lexer = shlex.shlex(
        command.replace("\\\n", " ").replace("\n", " ; "), posix=True, punctuation_chars=True
    )
    lexer.whitespace_split = True
    lexer.commenters = ""
    return list(lexer)


def _segments(tokens: List[str]) -> List[Tuple[str, List[str]]]:
    """`(separator preceding the segment, tokens)` for each simple command."""
    result: List[Tuple[str, List[str]]] = []
    separator, current = "", []  # type: str, List[str]
    for token in tokens:
        if _SEPARATORS.match(token):
            if current:
                result.append((separator, current))
                current = []
            separator = token
        else:
            current.append(token)
    if current:
        result.append((separator, current))
    return result


def _strip_wrappers(tokens: List[str]) -> List[str]:
    index, wrapped = 0, False
    while index < len(tokens):
        token = tokens[index]
        if re.match(r"^[A-Za-z_]\w*=", token):
            index += 1
        elif os.path.basename(token) in _WRAPPERS:
            wrapped = True
            index += 1
        elif wrapped and token.startswith("-"):
            index += 2 if token in _WRAPPER_VALUE_FLAGS else 1
        else:
            break
    return tokens[index:]


def _short_flags(args: List[str]) -> str:
    return "".join(a[1:] for a in args if a.startswith("-") and not a.startswith("--"))


def _is_catastrophic_target(target: str) -> bool:
    stripped = target[:-2] if target.endswith("/*") else target
    stripped = stripped.rstrip("/") or "/"
    if target == "*" or stripped in _HOME_TARGETS or stripped in {".", ".."}:
        return True
    if stripped.startswith("/"):
        return posixpath.normpath("/" + stripped.lstrip("/")) in _SYSTEM_DIRS
    return False


def _check_rm(args: List[str]) -> Optional[CommandFinding]:
    flags = _short_flags(args)
    if not ("r" in flags or "R" in flags or "--recursive" in args):
        return None
    for target in (a for a in args if not a.startswith("-")):
        if _is_catastrophic_target(target):
            return CommandFinding(True, f"recursive delete of {target!r}")
    return None


def _check_git(args: List[str]) -> Optional[CommandFinding]:
    index = 0
    while index < len(args) and args[index].startswith("-"):
        index += 2 if args[index] in _GIT_GLOBAL_VALUE_FLAGS else 1
    if index >= len(args):
        return None
    sub, rest = args[index], args[index + 1:]
    flags = _short_flags(rest)
    positionals = [a for a in rest if not a.startswith("-")]

    if sub == "push":
        refspecs = positionals[1:]
        destinations = {r.lstrip("+").split(":")[-1].replace("refs/heads/", "") for r in refspecs}
        forced = "f" in flags or "--force" in rest or "--mirror" in rest or any(
            r.startswith("+") for r in refspecs
        )
        deleting = "d" in flags or "--delete" in rest or any(r.startswith(":") for r in refspecs)
        if (forced or deleting) and destinations & _PROTECTED_BRANCHES:
            return CommandFinding(True, "force-push to or deletion of a protected branch")
        return CommandFinding(False, "git push")
    if sub == "branch" and ("D" in flags) and set(positionals) & _PROTECTED_BRANCHES:
        return CommandFinding(True, "deletion of a protected branch")
    if sub == "reset" and "--hard" in rest:
        return CommandFinding(False, "git reset --hard")
    if sub == "clean" and ("f" in flags or "--force" in rest):
        return CommandFinding(False, "git clean --force")
    if sub in {"checkout", "restore"} and "." in positionals:
        return CommandFinding(False, f"git {sub} discards working-tree changes")
    return None


def _file_arguments(program: str, args: List[str]) -> List[str]:
    files: List[str] = []
    if program in _FILE_READERS:
        positionals = [a for a in args if not a.startswith("-")]
        files.extend(positionals[1:] if program in _PATTERN_FIRST else positionals)
    if program in _DOWNLOADERS:
        files.extend(a.split("@", 1)[1] for a in args if a.startswith("@") or "=@" in a)
    files.extend(args[i + 1] for i, a in enumerate(args[:-1]) if a == "<")
    return files


def analyze_command(
    command: str, is_protected_path: Callable[[str], bool], _depth: int = 0
) -> Optional[CommandFinding]:
    """The most severe finding for `command`, or None. A deny finding wins
    over an approval finding."""
    try:
        tokens = _tokenize(command)
    except ValueError:
        return CommandFinding(False, "command could not be parsed (unbalanced quoting)")

    findings: List[CommandFinding] = []
    pipeline_downloads = False
    for separator, segment in _segments(tokens):
        stripped = _strip_wrappers(segment)
        if separator not in {"|", "|&"}:
            pipeline_downloads = False
        if not stripped:
            continue
        program, args = os.path.basename(stripped[0]), stripped[1:]

        if pipeline_downloads and program in _PIPE_INTERPRETERS:
            findings.append(CommandFinding(False, "downloaded content piped into an interpreter"))
        pipeline_downloads = pipeline_downloads or program in _DOWNLOADERS

        found: Optional[CommandFinding] = None
        if program == "rm":
            found = _check_rm(args)
        elif program == "git":
            found = _check_git(args)
        elif program == "find" and "-delete" in args and args and _is_catastrophic_target(args[0]):
            found = CommandFinding(True, f"find -delete under {args[0]!r}")
        elif _depth < _MAX_NESTING and program in _SHELLS:
            for i, arg in enumerate(args[:-1]):
                if arg.startswith("-") and arg.endswith("c"):
                    found = analyze_command(args[i + 1], is_protected_path, _depth + 1)
                    break
        elif _depth < _MAX_NESTING and program == "eval":
            found = analyze_command(" ".join(args), is_protected_path, _depth + 1)
        if found:
            findings.append(found)

        for path in _file_arguments(program, args):
            if is_protected_path(path):
                findings.append(CommandFinding(False, f"command reads protected path {path!r}"))

    return next((f for f in findings if f.deny), findings[0] if findings else None)
