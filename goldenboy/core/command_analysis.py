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
# Shell syntax that can precede a command within one segment.
_SHELL_KEYWORDS = {"if", "then", "else", "elif", "do", "while", "until", "!", "{", "}"}
_TIMEOUT_VALUE_FLAGS = {"-s", "-k", "--signal", "--kill-after"}
_FIND_FILTERS = {
    "-name", "-iname", "-path", "-ipath", "-regex", "-iregex", "-newer", "-mtime", "-mmin",
    "-size", "-empty",
}
_HEREDOC = re.compile(r"(?<!<)<<(?!<)-?\s*(['\"]?)([A-Za-z_]\w*)\1")
_FEEDS_SHELL = re.compile(r"(?:^|[|;&]\s*)(?:sudo\s+)?(?:\S*/)?(?:ba|z|da|k)?sh\b")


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


def _quote_state(text: str) -> str:
    """The quote character still open at the end of `text`, or ""."""
    quote, index = "", 0
    while index < len(text):
        char = text[index]
        if char == "\\" and quote != "'":
            index += 1
        elif quote:
            quote = "" if char == quote else quote
        elif char in "'\"":
            quote = char
        index += 1
    return quote


def _strip_heredocs(command: str) -> Tuple[str, List[str]]:
    """Removes here-document bodies, which are data rather than commands.
    Bodies fed to a shell are returned separately so they still get checked."""
    lines = command.split("\n")
    kept: List[str] = []
    shell_bodies: List[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        kept.append(line)
        index += 1
        for match in _HEREDOC.finditer(line):
            if _quote_state(line[: match.start()]):
                continue
            end = next(
                (i for i in range(index, len(lines)) if lines[i].strip() == match.group(2)), None
            )
            if end is None:
                continue
            if _FEEDS_SHELL.search(line):
                shell_bodies.append("\n".join(lines[index:end]))
            index = end + 1
    return "\n".join(kept), shell_bodies


def _substitutions(command: str) -> List[str]:
    """The contents of `...` and $(...) outside single quotes, which the
    shell executes even inside double quotes."""
    found: List[str] = []
    quote, index = "", 0
    while index < len(command):
        char = command[index]
        if char == "\\" and quote != "'":
            index += 2
            continue
        if quote == "'":
            quote = "" if char == "'" else quote
        elif char == "'" and not quote:
            quote = "'"
        elif char == '"':
            quote = "" if quote else '"'
        elif char == "`":
            end = command.find("`", index + 1)
            if end > 0:
                found.append(command[index + 1 : end])
                index = end
        elif command.startswith("$(", index):
            depth, end = 1, index + 2
            while end < len(command) and depth:
                depth += {"(": 1, ")": -1}.get(command[end], 0)
                end += 1
            if not depth:
                found.append(command[index + 2 : end - 1])
                index = end - 1
        index += 1
    return found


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
        if re.match(r"^[A-Za-z_]\w*=", token) or token in _SHELL_KEYWORDS:
            index += 1
        elif os.path.basename(token) == "timeout":
            index += 1
            while index < len(tokens) and tokens[index].startswith("-"):
                index += 2 if tokens[index] in _TIMEOUT_VALUE_FLAGS else 1
            index += 1  # the duration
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
    home = os.path.expanduser("~").rstrip("/")
    if target == "*" or stripped in _HOME_TARGETS or stripped in {".", "..", home}:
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


def _check_find(args: List[str]) -> Optional[CommandFinding]:
    if "-delete" not in args:
        return None
    roots: List[str] = []
    for arg in args:
        if arg.startswith("-") or arg in {"(", "!"}:
            break
        roots.append(arg)
    filtered = any(a in _FIND_FILTERS for a in args)
    for root in roots or ["."]:
        # Cleaning matching files below the working directory is routine.
        if _is_catastrophic_target(root) and not (filtered and (root.rstrip("/") or "/") == "."):
            return CommandFinding(True, f"find -delete under {root!r}")
    return None


def _runs_stdin(program: str, args: List[str]) -> bool:
    """Whether the interpreter would execute what is piped into it, as opposed
    to passing it as data to a script, module or inline program."""
    if program in _SHELLS and "-s" in args:
        return True
    inline = {"-c"} if program in _SHELLS else {"-c", "-m", "-e"}
    for arg in args:
        if arg == "-":
            return True
        if arg in inline or not arg.startswith("-"):
            return False
    return True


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
    command, nested = _strip_heredocs(command)
    nested += _substitutions(command)
    findings: List[CommandFinding] = []
    if _depth < _MAX_NESTING:
        for inner in nested:
            inner_finding = analyze_command(inner, is_protected_path, _depth + 1)
            if inner_finding:
                findings.append(inner_finding)
    try:
        tokens = _tokenize(command)
    except ValueError:
        findings.append(CommandFinding(False, "command could not be parsed (unbalanced quoting)"))
        tokens = []

    pipeline_downloads = False
    for separator, segment in _segments(tokens):
        stripped = _strip_wrappers(segment)
        if separator not in {"|", "|&"}:
            pipeline_downloads = False
        if not stripped:
            continue
        program, args = os.path.basename(stripped[0]), stripped[1:]

        if pipeline_downloads and program in _PIPE_INTERPRETERS and _runs_stdin(program, args):
            findings.append(CommandFinding(False, "downloaded content piped into an interpreter"))
        pipeline_downloads = pipeline_downloads or program in _DOWNLOADERS

        found: Optional[CommandFinding] = None
        if program == "rm":
            found = _check_rm(args)
        elif program == "git":
            found = _check_git(args)
        elif program == "find":
            found = _check_find(args)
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
