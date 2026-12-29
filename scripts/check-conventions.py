#!/usr/bin/env python3
"""Checks a repository against the conventions in STANDARDS.md.

Usage: check-conventions.py [REPO_ROOT]

Each rule here exists because the prose version of it drifted at least once in
a real repo. Enforcing it is what keeps it true. Every finding names its rule,
and STANDARDS.md has a section per rule saying why.

A repo lists files it does not own in .github/conventions-exempt.yml. Findings
about them are printed as skipped and do not fail the check.

Runs in CI through .github/workflows/reusable-standards.yml, and locally by hand.
Exits 1 if anything fails.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import NamedTuple

import yaml

# The list of commit types, also in commitlint/config.js. Every commitlint or
# pre-commit config must match it, or extend that one.
COMMIT_TYPES = ["feat", "fix", "perf", "refactor", "test", "docs", "chore", "ci"]

# Every rule an exemption may name. conventions-exempt, which reports mistakes in
# the exemption file itself, is not one of them.
RULES = {
    "agents-md",
    "codecov",
    "commit-types",
    "concurrency",
    "dependabot",
    "dependabot-cooldown",
    "dependabot-prefix",
    "dependabot-security-group",
    "dependabot-uv",
    "gate-needs",
    "gitattributes",
    "job-timeout",
    "markdown-formatter",
    "placeholders",
    "publish-build",
    "pull-request-target",
    "release-please",
    "status-functions",
    "workflow-name",
    "workflow-permissions",
    "yaml",
}
EXEMPT_FILE = ".github/conventions-exempt.yml"

PR_ONLY_EVENTS = {"pull_request", "pull_request_target"}
# Every file commitlint looks for by itself: code, data, and a `commitlint` key.
COMMITLINT_SCRIPTS = [
    f"{name}.{extension}"
    for name in (".commitlintrc", "commitlint.config")
    for extension in ("js", "cjs", "mjs", "ts", "cts", "mts")
]
COMMITLINT_DATA = [
    ".commitlintrc",
    ".commitlintrc.json",
    ".commitlintrc.yaml",
    ".commitlintrc.yml",
]
COMMITLINT_PACKAGES = ["package.json", "package.yaml"]
COMMITLINT_SHARED = "@atdr/github-boilerplate/commitlint"


class Findings:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.errors: list[tuple[str, str, str]] = []
        # The files each error is about, which is what an exemption matches.
        self.files: list[tuple[str, ...]] = []

    def add(self, path: Path, rule: str, message: str, about: tuple[str, ...] = ()) -> None:
        """Record a finding. One reported against the repo root, such as a
        missing file, names the files it is about."""
        where = path.relative_to(self.root).as_posix()
        self.errors.append((where, rule, message))
        self.files.append(about or (where,))


def load_yaml(path: Path):
    with path.open() as f:
        return yaml.safe_load(f)


def load_mapping(path: Path, f: Findings) -> dict | None:
    """A YAML file's top level mapping, empty for an empty file. A file that
    does not parse, or holds something else, is reported and gives None, so the
    caller skips it and the other files are still checked."""
    try:
        data = load_yaml(path)
    # PyYAML raises a plain ValueError for an impossible date or a bad byte.
    except (yaml.YAMLError, ValueError, RecursionError) as error:
        f.add(path, "yaml", f"not readable as YAML: {' '.join(str(error).split())}")
        return None
    if data is not None and not isinstance(data, dict):
        f.add(path, "yaml", f"the top level must be a mapping, found a {type(data).__name__}")
        return None
    return data or {}


# What a key holds in someone else's file may be of any type. These read the
# wrong one as empty, so a rule passes over it instead of crashing.
def as_dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def as_list(value) -> list:
    return value if isinstance(value, list) else []


def dicts_in(value) -> list[dict]:
    return [entry for entry in as_list(value) if isinstance(entry, dict)]


def trigger_block(workflow: dict):
    # PyYAML follows YAML 1.1, where a bare `on` key parses as boolean True.
    return workflow.get("on", workflow.get(True))


def triggers(workflow: dict) -> set[str]:
    on = trigger_block(workflow)
    if isinstance(on, str):
        return {on}
    if isinstance(on, list):
        return {event for event in on if isinstance(event, str)}
    if isinstance(on, dict):
        return set(on)
    return set()


# GitHub's filter patterns: ** matches anything, * anything but a slash, [ab]
# one listed character, and ? and + repeat the character before them.
FILTER_TOKEN = re.compile(r"(\*\*)|(\*)|(\[[A-Za-z0-9-]+\])|([?+])|([^\[\]\\!])")


def filter_matches(pattern, name: str) -> bool | None:
    """Whether a branch filter pattern matches a name, or None for a pattern
    this cannot read, so that the caller can pick the cautious answer."""
    if not isinstance(pattern, str) or not pattern:
        return None
    regex, i = "", 0
    while i < len(pattern):
        token = FILTER_TOKEN.match(pattern, i)
        if not token:
            return None
        many, one, listed, repeat, literal = token.groups()
        if many or one:
            regex += ".*" if many else "[^/]*"
        elif repeat:
            # Only a single character can be repeated, and only once.
            if i == 0 or pattern[i - 1] in "*?+":
                return None
            regex += repeat
        else:
            regex += listed or re.escape(literal)
        i = token.end()
    try:
        matched = re.fullmatch(regex, name) is not None
    except re.error:
        return None
    # GitHub documents **/ as also matching no folder at all, but for paths only.
    if not matched and "**/" in pattern:
        return None if filter_matches(pattern.replace("**/", ""), name) else False
    return matched


def push_reaches(push, branch: str) -> bool:
    """Whether an `on: push` block can start a run on the branch. Anything
    GitHub does not document, or would reject, counts as yes, wherever in the
    block it is."""
    if not isinstance(push, dict):
        return True
    # Each filter present, as (whether the pattern is negated, whether it
    # matches the branch) pairs. Tag patterns are read only to see they can be.
    filters = {}
    for key in ("branches", "branches-ignore", "tags", "tags-ignore"):
        if key not in push:
            continue
        patterns = [push[key]] if isinstance(push[key], str) else push[key]
        if not isinstance(patterns, list) or not patterns:
            return True
        filters[key] = []
        for pattern in patterns:
            negated = isinstance(pattern, str) and pattern.startswith("!")
            matches = filter_matches(pattern[1:] if negated else pattern, branch)
            if matches is None:
                return True
            filters[key].append((negated, matches))
        negations = [negated for negated, _ in filters[key]]
        # An ignore list takes no negation, and the others need a pattern to negate.
        if all(negations) or (key.endswith("-ignore") and any(negations)):
            return True
    if {"branches", "branches-ignore"} <= set(filters) or {"tags", "tags-ignore"} <= set(filters):
        return True
    if "branches-ignore" in filters:
        return not any(matches for _, matches in filters["branches-ignore"])
    if "branches" in filters:
        # The last pattern to match decides.
        return next(
            (not negated for negated, matches in reversed(filters["branches"]) if matches), False
        )
    # With only a tag filter, a push to a branch starts nothing.
    return not filters


def runs_on_default_branch(workflow: dict) -> bool:
    """Whether any trigger but a pull request can start a run on the default
    branch. Only push takes a filter that rules it out: the branch filters of
    workflow_run and merge_group choose other runs and queues, and every other
    event may run there or act for it."""
    others = triggers(workflow) - PR_ONLY_EVENTS
    if others != {"push"}:
        return bool(others)
    on = trigger_block(workflow)
    # reusable-standards.yml passes the real name. Run by hand, the house rule holds.
    branch = os.environ.get("DEFAULT_BRANCH") or "main"
    return push_reaches(on["push"] if isinstance(on, dict) else None, branch)


# What counts is a command the shell runs, not text it prints. A step is split
# into simple commands the way the shell would: quotes, escapes, comments and
# heredoc bodies are text, while a $(...) or backtick substitution runs
# wherever it sits, in double quotes or an unquoted heredoc too. Assignments
# (`CI=true npm ci`), shell keywords (`if npm ci; then`) and wrappers such as
# sudo, env or timeout may come first, and a tool's own options may come before
# its subcommand (`npm --prefix . ci`). `npm pack`, `npm run` and `npm test` run
# the package's own scripts, and `uv run` syncs the project unless told not to.
# It knows these commands only: a build behind make, a script or an action
# gets past.
KEYWORDS = {"if", "then", "else", "elif", "do", "while", "until", "!", "{", "}"}
# Commands that run the rest of the line, with their options that take a value.
WRAPPERS = {
    "sudo": {
        "-u",
        "-g",
        "-C",
        "-D",
        "-h",
        "-p",
        "-r",
        "-t",
        "-U",
        "-T",
        "--user",
        "--group",
        "--chdir",
    },
    "env": {"-u", "--unset", "-C", "--chdir"},
    "time": {"-f", "--format", "-o", "--output"},
    "nice": {"-n", "--adjustment"},
    "timeout": {"-s", "--signal", "-k", "--kill-after"},
    "exec": {"-a"},
    "nohup": set(),
    "command": set(),
    "xargs": {"-a", "-d", "-E", "-I", "-L", "-n", "-P", "-s"},
}
NPM_RUNS = {
    "ci",
    "install",
    "i",
    "in",
    "add",
    "install-test",
    "it",
    "install-ci-test",
    "cit",
    "pack",
    "run",
    "run-script",
    "rebuild",
    "rb",
    "test",
    "t",
}
PIP_RUNS = {"install", "wheel", "download"}
UV_RUNS = {"sync", "build", "pip", "add", "lock", "tool", "run"}
# Each tool's options that take a value, so the value is not read as its
# subcommand. An option written --name=value is one word either way.
NPM_VALUES = {
    "--prefix",
    "-C",
    "--workspace",
    "-w",
    "--userconfig",
    "--globalconfig",
    "--cache",
    "--registry",
    "--loglevel",
    "--tag",
    "--otp",
    "--access",
    "--scope",
    "--before",
    "--omit",
    "--include",
    "--install-strategy",
    "--script-shell",
    "--node-options",
}
PIP_VALUES = {
    "--log",
    "--proxy",
    "--retries",
    "--timeout",
    "--exists-action",
    "--trusted-host",
    "--cert",
    "--client-cert",
    "--cache-dir",
    "--python",
    "--use-feature",
    "--use-deprecated",
    "--keyring-provider",
    "--resume-retries",
}
UV_VALUES = {
    "--project",
    "--directory",
    "--cache-dir",
    "--config-file",
    "--color",
    "--allow-insecure-host",
    "--python-preference",
}
UV_RUN_VALUES = {
    "--python",
    "-p",
    "--directory",
    "--project",
    "--package",
    "--extra",
    "--group",
    "--only-group",
    "--no-group",
    "--env-file",
    "--index",
    "--default-index",
    "--index-url",
    "-i",
    "--extra-index-url",
    "--find-links",
    "-f",
    "--config-file",
    "--cache-dir",
}
# python's options that take a value.
PYTHON_VALUES = {"-W", "-X", "-Q"}
ASSIGNMENT = re.compile(r"^\w+=")
REDIRECTION = re.compile(r"&>>|&>|<<<|<>|<&|>>|>&|>\||<|>")
PYTHON = re.compile(r"^python(?:3(?:\.\d+)?)?$")
PIP = re.compile(r"^pip(?:3(?:\.\d+)?)?$")


def _arith_end(s: str, i: int, commands: list) -> int:
    # i is just past "$((": skip to the matching "))", collecting the commands
    # any substitution inside runs.
    depth = 2
    while i < len(s) and depth:
        if s.startswith("$((", i):
            i = _arith_end(s, i + 3, commands)
        elif s.startswith("$(", i):
            inner, i = _scan(s, i + 2, nested=True)
            commands += inner
        elif s[i] == "`":
            j = _backtick_end(s, i + 1)
            commands += shell_commands(s[i + 1 : j])
            i = j + 1
        else:
            depth += {"(": 1, ")": -1}.get(s[i], 0)
            i += 1
    return i


def _backtick_end(s: str, i: int) -> int:
    while i < len(s) and s[i] != "`":
        i += 2 if s[i] == "\\" else 1
    return min(i, len(s))


def _expansions(s: str, i: int, stop: str | None, word: list[str], commands: list) -> int:
    """Read double quoted text or a heredoc line from i, collecting the
    commands its substitutions run. Returns the index after the stop quote."""
    while i < len(s):
        c = s[i]
        if stop and c == stop:
            return i + 1
        if c == "\\" and i + 1 < len(s) and s[i + 1] in '$`"\\\n':
            word.append(s[i + 1] if s[i + 1] != "\n" else "")
            i += 2
        elif s.startswith("$((", i):
            j = _arith_end(s, i + 3, commands)
            word.append(s[i:j])
            i = j
        elif s.startswith("$(", i):
            inner, j = _scan(s, i + 2, nested=True)
            commands += inner
            word.append(s[i:j])
            i = j
        elif c == "`":
            j = _backtick_end(s, i + 1)
            commands += shell_commands(s[i + 1 : j])
            word.append(s[i : j + 1])
            i = j + 1
        else:
            word.append(c)
            i += 1
    return i


def _heredoc_body(
    s: str, i: int, delimiter: str, expands: bool, strip_tabs: bool, commands: list
) -> int:
    # A heredoc body is input to a command, not commands. Only an unquoted
    # delimiter lets its substitutions run.
    body = []
    while i < len(s):
        end = s.find("\n", i)
        end = len(s) if end < 0 else end
        line = s[i:end]
        i = end + 1
        if (line.lstrip("\t") if strip_tabs else line) == delimiter:
            break
        body.append(line)
    if expands:
        _expansions("\n".join(body), 0, None, [], commands)
    return min(i, len(s))


def _scan(s: str, i: int, nested: bool) -> tuple[list[list[str]], int]:
    """Split s from i into simple commands. Nested inside $(...), stop after
    its closing parenthesis. Returns the commands and the index reached."""
    commands: list[list[str]] = []
    words: list[str] = []
    word: list[str] = []
    in_word = False  # a word has begun, even an empty quoted one
    target = False  # the next word is a redirection's file, not an argument
    heredocs: list[tuple[str, bool, bool]] = []
    depth = 0

    def end_word() -> None:
        nonlocal word, in_word, target
        if in_word:
            if target:
                target = False
            else:
                words.append("".join(word))
        word, in_word = [], False

    def end_command() -> None:
        nonlocal words, target
        end_word()
        target = False
        commands.append(words)
        words = []

    n = len(s)
    while i < n:
        c = s[i]
        if c == "\\":
            if s.startswith("\\\n", i):
                i += 2
                continue
            word.append(s[i + 1 : i + 2])
            in_word = True
            i += 2
        elif c == "'":
            j = s.find("'", i + 1)
            j = n if j < 0 else j
            word.append(s[i + 1 : j])
            in_word = True
            i = j + 1
        elif c == '"':
            i = _expansions(s, i + 1, '"', word, commands)
            in_word = True
        elif c == "`" or s.startswith("$(", i):
            if c == "`":
                j = _backtick_end(s, i + 1)
                commands += shell_commands(s[i + 1 : j])
                word.append(s[i : j + 1])
                i = j + 1
            elif s.startswith("$((", i):
                j = _arith_end(s, i + 3, commands)
                word.append(s[i:j])
                i = j
            else:
                inner, j = _scan(s, i + 2, nested=True)
                commands += inner
                word.append(s[i:j])
                i = j
            in_word = True
        elif c == "#" and not in_word:
            j = s.find("\n", i)
            i = n if j < 0 else j
        elif s.startswith("<<", i) and not s.startswith("<<<", i):
            end_word()
            i += 2
            strip_tabs = s.startswith("-", i)
            i += strip_tabs
            while i < n and s[i] in " \t":
                i += 1
            # The delimiter is one shell word: quoted parts may hold spaces.
            j = i
            while j < n and s[j] not in " \t\n;&|()<>":
                if s[j] in "'\"":
                    close = s.find(s[j], j + 1)
                    j = n if close < 0 else close + 1
                else:
                    j += 2 if s[j] == "\\" else 1
            j = min(j, n)
            raw = s[i:j]
            heredocs.append(
                (re.sub(r"[\"'\\]", "", raw), not re.search(r"[\"'\\]", raw), strip_tabs)
            )
            i = j
        elif c == "\n":
            end_command()
            i += 1
            for delimiter, expands, strip_tabs in heredocs:
                i = _heredoc_body(s, i, delimiter, expands, strip_tabs, commands)
            heredocs = []
        elif c in " \t\r":
            end_word()
            i += 1
        elif c in "<>" or s.startswith("&>", i):
            # A redirection: an fd number before it is not a word, and the
            # file after it is not an argument. <(...) is a command.
            if in_word and "".join(word).isdigit():
                word, in_word = [], False
            end_word()
            i = REDIRECTION.match(s, i).end()
            target = not s.startswith("(", i)
        elif c in ";&|":
            end_command()
            i += 1
        elif c == "(":
            end_command()
            depth += 1
            i += 1
        elif c == ")":
            end_command()
            i += 1
            if not depth and nested:
                return commands, i
            depth = max(0, depth - 1)
        else:
            word.append(c)
            in_word = True
            i += 1
    end_command()
    return commands, i


def shell_commands(script: str) -> list[list[str]]:
    """The simple commands a shell script runs, each as its words."""
    return [command for command in _scan(script, 0, nested=False)[0] if command]


def _options_end(args: list[str], values: set[str]) -> int:
    # The index of the first word that is not an option or an option's value:
    # a tool's subcommand, or a wrapper's command. "--" ends the options.
    k = 0
    while k < len(args) and args[k].startswith("-") and len(args[k]) > 1:
        if args[k] == "--":
            return k + 1
        k += 2 if args[k] in values else 1
    return k


def skip_prefix(words: list[str]) -> list[str]:
    while words:
        word = words[0]
        if word in KEYWORDS or ASSIGNMENT.match(word):
            words = words[1:]
        elif word in WRAPPERS:
            values, words = WRAPPERS[word], words[1:]
            if word == "command" and words[:1] and words[0] in {"-v", "-V"}:
                return []  # a lookup, not a run
            while words and words[0].startswith("-") and words[0] != "--":
                if word == "env" and words[0] in {"-S", "--split-string"} and len(words) > 1:
                    words = words[1].split() + words[2:]
                    break
                words = words[2:] if words[0] in values else words[1:]
            words = words[1:] if words[:1] == ["--"] else words
            if word == "timeout":
                words = words[1:]  # the duration
        else:
            break
    return words


def _runs(words: list[str]) -> str | None:
    """The install or build a simple command runs, or None."""
    words = skip_prefix(words)
    if not words:
        return None
    name, args = os.path.basename(words[0]), words[1:]
    if name == "npm":
        k = _options_end(args, NPM_VALUES)
        return " ".join(words[: k + 2]) if args[k : k + 1] and args[k] in NPM_RUNS else None
    if PIP.match(name):
        k = _options_end(args, PIP_VALUES)
        return " ".join(words[: k + 2]) if args[k : k + 1] and args[k] in PIP_RUNS else None
    if name == "uvx":
        return "uvx"
    if PYTHON.match(name):
        k = 0
        while k < len(args):
            arg = args[k]
            if arg == "-m" or arg.startswith("-m") and not arg.startswith("--"):
                module, rest = (
                    (args[k + 1 : k + 2], args[k + 2 :])
                    if arg == "-m"
                    else ([arg[2:]], args[k + 1 :])
                )
                if module == ["build"]:
                    return f"{words[0]} -m build"
                if module and PIP.match(module[0]):
                    found = _runs([module[0], *rest])
                    return found and f"{words[0]} -m {found}"
                return None
            if arg == "-c" or not arg.startswith("-"):
                return f"{words[0]} {arg}" if arg.endswith("setup.py") else None
            k += 2 if arg in PYTHON_VALUES else 1
        return None
    if name == "uv":
        k = _options_end(args, UV_VALUES)
        if not (args[k : k + 1] and args[k] in UV_RUNS):
            return None
        if args[k] != "run":
            return " ".join(words[: k + 2])
        # uv run's own options end at the child command, or at "--".
        rest = args[k + 1 :]
        end = _options_end(rest, UV_RUN_VALUES)
        options, child = rest[:end], rest[end:]
        if any(word.startswith("--with") for word in options) or "--no-sync" not in options:
            return " ".join(words[: k + 2])
        # Synced already: read what it runs.
        return _runs(["python", "-m", *child] if {"-m", "--module"} & set(options) else child)
    return None


def install_or_build(script: str) -> str | None:
    """The first dependency install or build a step runs, or None."""
    for command in shell_commands(script):
        found = _runs(command)
        if found:
            return found
    return None


# What a job can publish with: a registry credential (id-token), or GitHub's own
# token, which can push a commit or replace a release's files (contents), push a
# package, deploy, or sign an artifact as built here (attestations).
PUBLISHING = ("id-token", "contents", "packages", "deployments", "pages", "attestations")


def publishing_permissions(permissions) -> list[str]:
    """The permissions a job could publish with, as its file writes them. A job
    without its own block inherits the workflow's."""
    if permissions == "write-all":
        return [permissions]
    granted = as_dict(permissions)
    return [f"{name}: write" for name in PUBLISHING if granted.get(name) == "write"]


# The one expression configure.sh reads in a gate's name (STANDARDS.md, Gates).
NAME_BY_EVENT = re.compile(
    r"\$\{\{\s*github\.event_name\s*==\s*'pull_request'\s*"
    r"&&\s*'([^']+)'\s*\|\|\s*'[^']+'\s*\}\}"
)


def job_name(job: dict) -> str:
    """The name a job reports on a pull request."""
    name = str(job.get("name", ""))
    by_event = NAME_BY_EVENT.fullmatch(name.strip())
    return by_event[1] if by_event else name


def job_needs(job: dict) -> set[str]:
    needs = job.get("needs")
    return {needs} if isinstance(needs, str) else set(map(str, as_list(needs)))


def gate_exemptions(path: Path, gate: str) -> list[tuple[str, str]]:
    """The (job id, reason) of each `# gate-exempt:` line in the comment
    directly above the gate's `needs:`. Parsing drops comments, so the YAML node
    says which line that is and the text says what is above it."""
    text = path.read_text()
    node = yaml.compose(text, Loader=yaml.SafeLoader)
    line = 0
    for wanted in ("jobs", gate, "needs"):
        pairs = node.value if isinstance(node, yaml.MappingNode) else []
        found = [pair for pair in pairs if pair[0].value == wanted]
        if not found:
            return []
        key, node = found[0]
        line = key.start_mark.line
    lines = text.splitlines()
    exemptions = []
    while line and lines[line - 1].lstrip().startswith("#"):
        line -= 1
        comment = lines[line].strip().lstrip("#").strip()
        if comment.startswith("gate-exempt:"):
            job_id, _, reason = comment.removeprefix("gate-exempt:").partition(":")
            exemptions.append((job_id.strip(), reason.strip()))
    return exemptions[::-1]


def check_gate(path: Path, jobs: dict[str, dict], f: Findings) -> None:
    for gate, job in jobs.items():
        if job_name(job) != f"{path.stem} gate":
            continue
        needs = job_needs(job)
        exemptions = gate_exemptions(path, gate)
        missing = jobs.keys() - {gate} - needs - {job_id for job_id, _ in exemptions}
        if missing:
            f.add(
                path,
                "gate-needs",
                f"job {gate!r} must list {', '.join(sorted(missing))} in needs, or it can fail "
                "without blocking a merge; a job that only reports may instead be recorded as "
                "'# gate-exempt: <job id>: <reason>' directly above needs",
            )
        for job_id, reason in exemptions:
            needed_by = sorted(n for n in needs & jobs.keys() if job_id in job_needs(jobs[n]))
            if job_id not in jobs or job_id == gate:
                problem = "names no other job in this workflow"
            elif job_id in needs:
                problem = "is for a job that needs already lists; remove one of the two"
            elif needed_by:
                problem = (
                    f"is for a job that {', '.join(needed_by)} needs: when it fails that job is "
                    "skipped, which the gate accepts, so list it in needs"
                )
            elif not reason:
                problem = "gives no reason; write '# gate-exempt: <job id>: <reason>'"
            else:
                continue
            f.add(path, "gate-needs", f"gate-exempt {job_id!r} {problem}")


# A whole ${{ }} expression. A quote opens a string, which may hold a }}.
EXPRESSION = re.compile(r"\$\{\{((?:'[^']*'|[^'}]|\}(?!\}))*)\}\}")
# What names a pull request's own code: its head, its merge commit, or either
# through refs/pull/N, which git also takes as pull/N/head.
PR_CODE = re.compile(
    r"\bgithub\.head_ref\b"
    r"|\bgithub\.event\.pull_request\.(?:head|merge_commit_sha)\b"
    r"|refs/pull/"
    r"|(?:^|[/:+'])pull/(?:\d|[^/]+/(?:head|merge)\b)",
    re.IGNORECASE,
)
PR_MARKER = "refs/pull/0/head"
# What an expression only tests, which is not what it gives.
PR_TEST = re.compile(
    r"\b(?:startsWith|endsWith|contains)\([^()]*\)|\bgithub\.[\w.]+\s*[=!]=\s*'[^']*'",
    re.IGNORECASE,
)
# $X, ${X} and ${X:-fallback}, where the fallback may hold up to two more
# levels of ${}, and PowerShell's $env:X and ${env:X}.
SHELL_VARIABLE = re.compile(
    r"\$(?:\{(?:env:)?(\w+)((?:\$\{(?:\$\{[^}]*\}|[^}])*\}|[^}])*)\}|(?:env:)?(\w+))"
)
SHELL_FALLBACK = re.compile(r":?[-=+](.*)", re.DOTALL)
# git's subcommands that put another commit's files in place, or fetch them.
GIT_CHECKOUTS = {
    "checkout",
    "cherry-pick",
    "clone",
    "fetch",
    "merge",
    "pull",
    "read-tree",
    "rebase",
    "reset",
    "restore",
    "switch",
    "worktree",
}
# Those that take files after a "--", which may be named like a ref.
GIT_PATHS = {"checkout", "reset", "restore"}
GIT_VALUES = {"-C", "-c", "--git-dir", "--work-tree", "--namespace"}
GH_VALUES = {"-R", "--repo"}


def fill_expressions(text: str, env: dict[str, str]) -> str:
    """Text with each ${{ }} replaced by one word: PR_MARKER where it gives the
    pull request's code, itself or through env, and 0 where it does not."""

    def fill(match: re.Match) -> str:
        code = re.sub(r"\[\s*'([^']*)'\s*\]", r".\1", match[1])
        code = re.sub(r"\benv\.([\w-]+)", lambda name: env.get(name[1], ""), code)
        return PR_MARKER if PR_CODE.search(PR_TEST.sub("", code)) else "0"

    return EXPRESSION.sub(fill, text)


def with_env(outer: dict[str, str], block: dict) -> dict[str, str]:
    """The environment inside a workflow, job or step: the outer one and its own."""
    own = as_dict(block.get("env"))
    return outer | {str(key): fill_expressions(str(value), outer) for key, value in own.items()}


def fill_variables(word: str, env: dict[str, str]) -> str:
    """A shell word with the variables whose value is known filled in. One that
    is empty or not known gives its fallback, where it has one."""

    def fill(match: re.Match) -> str:
        name = match[1] or match[3]
        fallback = SHELL_FALLBACK.fullmatch(match[2] or "")
        if fallback and not env.get(name):
            return fill_variables(fallback[1], env)
        return env.get(name, f"${name}")

    return SHELL_VARIABLE.sub(fill, word)


def pr_checkout_command(script: str, env: dict[str, str]) -> str | None:
    """The first command in a script that fetches or checks out a pull request."""
    for command in shell_commands(fill_expressions(script, env)):
        words = skip_prefix([fill_variables(word, env) for word in command])
        if not words:
            continue
        name, args = os.path.basename(words[0]), words[1:]
        if name == "gh":
            args = args[_options_end(args, GH_VALUES) :]
            if args[:1] == ["pr"]:
                args = args[1 + _options_end(args[1:], GH_VALUES) :]
                if args[:1] == ["checkout"]:
                    return "gh pr checkout"
            elif args[:1] == ["co"]:  # an alias gh ships with
                return "gh co"
            elif args[:2] == ["repo", "clone"] and any(map(PR_CODE.search, args[2:])):
                return "gh repo clone"
        elif name == "git":
            args = args[_options_end(args, GIT_VALUES) :]
            if args and args[0] in GIT_PATHS and "--" in args:
                args = args[: args.index("--")]
            if args and args[0] in GIT_CHECKOUTS and any(map(PR_CODE.search, args[1:])):
                return f"git {args[0]}"
    return None


def check_pull_request_target(path: Path, workflow: dict, jobs: dict, f: Findings) -> None:
    if "pull_request_target" not in triggers(workflow):
        return
    # The runner sets this one itself.
    workflow_env = with_env({"GITHUB_HEAD_REF": PR_MARKER}, workflow)
    for job_id, job in jobs.items():
        job_env = with_env(workflow_env, job)
        for step in dicts_in(job.get("steps")):
            env = with_env(job_env, step)
            found = pr_checkout_command(str(step.get("run", "")), env)
            if str(step.get("uses", "")).lower().startswith("actions/checkout@"):
                for key, value in as_dict(step.get("with")).items():
                    if str(key).lower() in ("ref", "repository") and PR_CODE.search(
                        fill_expressions(str(value), env)
                    ):
                        found = f"actions/checkout with {key}: {value}"
            if found:
                f.add(
                    path,
                    "pull-request-target",
                    f"job {job_id!r} gets the pull request's code ({found}), but "
                    "pull_request_target runs with this repo's secrets and write token; "
                    "do that part in a pull_request workflow",
                )


STATUS_FUNCTION = re.compile(r"(?<![\w.-])(always|cancelled|success|failure)\s*\(", re.I)


def status_functions(node, where: tuple = (), seen: set | None = None):
    """Each (place, function) where an expression calls a status function that
    GitHub does not allow there. Only jobs.<id>.if and jobs.<id>.steps[].if
    allow one: an env variable or an input called `if` is not such a place."""
    seen = set() if seen is None else seen
    if isinstance(node, str):
        for expression in EXPRESSION.finditer(node):
            call = STATUS_FUNCTION.search(re.sub(r"'[^']*'", "''", expression[1]))
            if call:
                yield ".".join(map(str, where)), call[1]
        return
    is_job = len(where) == 2 and where[0] == "jobs"
    is_step = len(where) == 4 and where[0] == "jobs" and where[2] == "steps"
    # An anchor may be used many times over, or hold itself. Whether it is right
    # depends on where it is used: one step's mapping may be another's env.
    on_the_way = where in ((), ("jobs",)) or (len(where) == 3 and where[::2] == ("jobs", "steps"))
    visit = (id(node), is_job, is_step, on_the_way and len(where))
    if not isinstance(node, (dict, list)) or visit in seen:
        return
    seen.add(visit)
    for key, value in node.items() if isinstance(node, dict) else enumerate(node):
        if not (key == "if" and (is_job or is_step)):
            yield from status_functions(value, (*where, key), seen)


def check_workflows(root: Path, f: Findings) -> None:
    workflows = root / ".github" / "workflows"
    if not workflows.is_dir():
        return
    for path in sorted([*workflows.glob("*.yml"), *workflows.glob("*.yaml")]):
        workflow = load_mapping(path, f)
        if workflow is None:
            continue
        jobs = {
            job_id: job
            for job_id, job in as_dict(workflow.get("jobs")).items()
            if isinstance(job, dict)
        }

        # GitHub labels a check `<workflow name> / <job name>` and never shows
        # the filename, so the name is what maps a check back to its file.
        if workflow.get("name") != path.stem:
            f.add(
                path,
                "workflow-name",
                f"top-level name must be {path.stem!r} (the filename stem), "
                f"found {workflow.get('name')!r}; describe the job instead",
            )

        # Every job without its own block gets these, one added later included.
        permissions = workflow.get("permissions")
        if not isinstance(permissions, dict) or any(
            access not in ("read", "none") for access in permissions.values()
        ):
            f.add(
                path,
                "workflow-permissions",
                "set top-level permissions to {} or to named scopes at read, and grant a write "
                "on the job that needs it, "
                + (f"found {permissions!r}" if "permissions" in workflow else "found none"),
            )

        for job_id, job in jobs.items():
            # A job that calls a reusable workflow takes no timeout of its own;
            # the called workflow's jobs carry it.
            if "uses" in job:
                continue
            if "timeout-minutes" not in job:
                f.add(
                    path,
                    "job-timeout",
                    f"job {job_id!r} needs timeout-minutes; GitHub's default "
                    "is six hours, and a stalled fetch never fails on its own",
                )

        # Superseded runs may be cancelled on pull requests only. On main every
        # commit keeps its own result, and a release, publish or deploy
        # cancelled halfway can leave a tag with no package.
        if runs_on_default_branch(workflow):
            blocks = [("workflow", workflow.get("concurrency"))] + [
                (f"job {job_id!r}", job.get("concurrency")) for job_id, job in jobs.items()
            ]
            for where, concurrency in blocks:
                if not isinstance(concurrency, dict):
                    continue
                cancel = concurrency.get("cancel-in-progress")
                if cancel is True:
                    f.add(
                        path,
                        "concurrency",
                        f"{where}: cancel-in-progress: true on a workflow with "
                        "non-PR triggers; use ${{ github.event_name == "
                        "'pull_request' }} for CI, or false to queue releases "
                        "and deploys",
                    )
                # CI that cancels on PRs only must also give every other run
                # its own group: GitHub keeps one pending run per group, so a
                # shared group on main drops a commit's run before it starts.
                elif "pull_request" in str(cancel) and "run_id" not in str(
                    concurrency.get("group", "")
                ):
                    f.add(
                        path,
                        "concurrency",
                        f"{where}: a group shared outside pull requests drops "
                        "pending runs on main; key it by github.run_id there, "
                        "e.g. ${{ github.workflow }}-${{ github.event_name == "
                        "'pull_request' && github.ref || github.run_id }}",
                    )

        # A job that can publish runs no dependency's install scripts and no
        # build backend: a build job packs, and the publish job only publishes
        # what it downloaded.
        for job_id, job in jobs.items():
            held = publishing_permissions(job.get("permissions", workflow.get("permissions")))
            if not held:
                continue
            for step in dicts_in(job.get("steps")):
                command = install_or_build(str(step.get("run", "")))
                if command:
                    f.add(
                        path,
                        "publish-build",
                        f"job {job_id!r} holds {', '.join(held)} and runs {command!r}; install "
                        "and build in a job that can only read, upload the result, and only "
                        "publish here",
                    )

        check_gate(path, {str(job_id): job for job_id, job in jobs.items()}, f)

        check_pull_request_target(path, workflow, jobs, f)

        for where, function in status_functions(workflow):
            f.add(
                path,
                "status-functions",
                f"{where} calls {function}(), which GitHub allows only in a job's or step's if: "
                "it rejects the whole file, so no job starts and no check reports",
            )


# The updates auto-merge.yml merges by itself. Majors wait for a review anyway.
AUTO_MERGED_DAYS = ("default-days", "semver-minor-days", "semver-patch-days")


def cools_down(cooldown) -> bool:
    """Whether a cooldown delays anything. One with only an `exclude` does:
    Dependabot falls back to a default of its own."""
    if not isinstance(cooldown, dict) or not cooldown:
        return False
    days = [cooldown[key] for key in AUTO_MERGED_DAYS if key in cooldown]
    return all(isinstance(count, int) and count > 0 for count in days)


def check_dependabot(root: Path, f: Findings) -> None:
    # GitHub reads either extension. With both present, .yml is the one checked.
    path = root / ".github" / "dependabot.yml"
    if not path.is_file():
        path = path.with_suffix(".yaml")
    if not path.is_file():
        f.add(
            root,
            "dependabot",
            "missing .github/dependabot.yml",
            about=(".github/dependabot.yml", ".github/dependabot.yaml"),
        )
        return
    config = load_mapping(path, f)
    if config is None:
        return
    updates = dicts_in(config.get("updates"))
    shared = as_dict(config.get("multi-ecosystem-groups"))

    ecosystems = [u.get("package-ecosystem") for u in updates]
    if "github-actions" not in ecosystems:
        f.add(
            path,
            "dependabot",
            "add a github-actions entry: major-tag pins never cross a major version on their own",
        )

    # A uv project's dependencies live in uv.lock, which only the uv ecosystem
    # updates; pip would leave the lock, and so CI and the release, unchanged.
    # The entry has to cover the root, where the lock is, not some other folder.
    def covers_root(update: dict) -> bool:
        folders = as_list(update.get("directories")) or [update.get("directory")]
        return any(str(folder).rstrip("/") == "" for folder in folders if folder)

    uv_at_root = any(u.get("package-ecosystem") == "uv" and covers_root(u) for u in updates)
    if (root / "uv.lock").is_file() and not uv_at_root:
        f.add(
            path,
            "dependabot-uv",
            "this repo has a uv.lock, so add a package-ecosystem: uv entry "
            "for directory /; pip does not update the lock",
        )

    for update in updates:
        ecosystem = update.get("package-ecosystem")
        if not cools_down(update.get("cooldown")):
            f.add(
                path,
                "dependabot-cooldown",
                f"{ecosystem}: set a cooldown (default-days: 3), and no days of 0, so a "
                "compromised release can be pulled before it merges itself",
            )
        # Dependabot rejects commit-message on an entry that joins a
        # multi-ecosystem group; the group sets it for all of its entries.
        joined = update.get("multi-ecosystem-group")
        owner = as_dict(shared.get(str(joined))) if joined else update
        message = as_dict(owner.get("commit-message"))
        if "prefix" not in message:
            f.add(
                path,
                "dependabot-prefix",
                f"{ecosystem}: set commit-message.prefix so release-please "
                "treats the bump deliberately",
            )
        if ecosystem in ("npm", "pip", "uv"):
            dev = str(message.get("prefix-development", ""))
            if not dev.startswith("chore"):
                f.add(
                    path,
                    "dependabot-prefix",
                    f"{ecosystem}: prefix-development must be chore: dev "
                    "dependencies reach nobody and should not cut a release",
                )
        # A security-updates group once filtered a high advisory out of its own
        # job and still reported success. Advisories stay ungrouped.
        for name, group in as_dict(update.get("groups")).items():
            if as_dict(group).get("applies-to") == "security-updates":
                f.add(
                    path,
                    "dependabot-security-group",
                    f"{ecosystem}: group {name!r} batches security updates; "
                    "leave advisories ungrouped",
                )


def check_instructions(root: Path, f: Findings) -> None:
    agents = root / "AGENTS.md"
    claude = root / "CLAUDE.md"
    if not agents.is_file():
        f.add(root, "agents-md", "missing AGENTS.md", about=("AGENTS.md",))
    if claude.is_symlink():
        reads_agents = os.readlink(claude) == "AGENTS.md"
    else:
        # A repo that cannot hold symlinks imports the file instead.
        reads_agents = claude.is_file() and (
            claude.read_text(errors="replace").strip() == "@AGENTS.md"
        )
    if not reads_agents:
        f.add(
            root,
            "agents-md",
            "CLAUDE.md must be a symlink to AGENTS.md, so every tool reads one file",
            about=("CLAUDE.md",),
        )


ATTRIBUTE = re.compile(r"[-!]?([A-Za-z0-9_.][-A-Za-z0-9_.]*)(=\S*)?")


def text_attribute(attributes: list[str], macros: dict[str, list[str]], seen=frozenset()):
    """The last word on `text` in a list of attributes, or None. A macro stands
    for its own attributes, but only where it is set, not as -name or name=value."""
    text = None
    for attribute in attributes:
        if ATTRIBUTE.fullmatch(attribute)[1] == "text":
            text = attribute
        elif attribute in macros and attribute not in seen:
            text = text_attribute(macros[attribute], macros, seen | {attribute}) or text
    return text


def normalises_text(lines: list[str]) -> bool:
    """Whether a .gitattributes line gives every file text=auto."""
    macros = {"binary": ["-diff", "-merge", "-text"]}
    for_every_file = []
    for line in lines:
        pattern, *attributes = line.split() or [""]
        # One invalid name (a trailing comment, say) voids the whole line.
        if not all(ATTRIBUTE.fullmatch(attribute) for attribute in attributes):
            continue
        if pattern.startswith("[attr]"):
            macros[pattern.removeprefix("[attr]")] = attributes
        elif pattern == "*":
            for_every_file.append(attributes)
    return any(text_attribute(attributes, macros) == "text=auto" for attributes in for_every_file)


def check_gitattributes(root: Path, f: Findings) -> None:
    path = root / ".gitattributes"
    lines = path.read_text().splitlines() if path.is_file() else []
    if not normalises_text(lines):
        f.add(
            root,
            "gitattributes",
            ".gitattributes must contain '* text=auto'",
            about=(".gitattributes",),
        )


def type_list(text: str) -> list[str] | None:
    """The types a commitlint script allows, read as type_enum reads data."""
    match = re.search(r"['\"]type-enum['\"]\s*:\s*\[([^\[]*)\[([^\]]*)\]", text)
    if not match or re.search(r"^\s*[01]\b|\b(?:Disabled|Warning|never)\b", match[1]):
        return None
    return re.findall(r"['\"]([a-z]+)['\"]", match[2])


def type_enum(config: dict) -> list[str] | None:
    """The types a parsed commitlint config allows, or None where it leaves the
    rule out, does not make it an error (level 2) or lists types to forbid. One
    whose last `extends` is the shared config has its types unless it sets its
    own; anything extended after that could bring back other types."""
    rules = as_dict(config.get("rules"))
    extends = config.get("extends")
    if "type-enum" not in rules and (as_list(extends) or [extends])[-1] == COMMITLINT_SHARED:
        return COMMIT_TYPES
    rule = as_list(rules.get("type-enum"))
    if len(rule) < 3 or rule[0] != 2 or rule[1] != "always":
        return None
    return [str(commit_type) for commit_type in as_list(rule[2])]


def read_json(path: Path) -> dict | None:
    try:
        return as_dict(json.loads(path.read_text()))
    except (ValueError, RecursionError):
        return None


def commitlint_types(root: Path, f: Findings) -> list[tuple[Path, list[str] | None]]:
    """Each commitlint config in the repo, with the types it allows."""
    found = []
    for name in COMMITLINT_SCRIPTS:
        path = root / name
        if path.is_file():
            found.append((path, type_list(path.read_text(errors="replace"))))
    for name in COMMITLINT_DATA:
        path = root / name
        if not path.is_file():
            continue
        # A file with no extension may hold either. JSON goes first, since
        # PyYAML rejects the tabs JSON may be indented with.
        config = read_json(path) if path.suffix not in (".yaml", ".yml") else None
        if config is None and path.suffix == ".json":
            f.add(path, "commit-types", "not readable as JSON, so its type-enum is unknown")
            continue
        if config is None:
            config = load_mapping(path, f)
        if config is not None:
            found.append((path, type_enum(config)))
    for name in COMMITLINT_PACKAGES:
        path = root / name
        if not path.is_file():
            continue
        # npm says enough about a package.json that does not parse.
        package = read_json(path) if path.suffix == ".json" else load_mapping(path, f)
        if package and "commitlint" in package:
            found.append((path, type_enum(as_dict(package["commitlint"]))))
    return found


def check_commit_types(root: Path, f: Findings) -> None:
    for path, types in commitlint_types(root, f):
        if types is None:
            f.add(
                path,
                "commit-types",
                f"extend {COMMITLINT_SHARED} last in .commitlintrc.yaml, or set a type-enum rule "
                "at level 2, always; config-conventional's own list allows build, style and "
                "revert, which the standard does not",
            )
        elif sorted(types) != sorted(COMMIT_TYPES):
            f.add(
                path,
                "commit-types",
                f"type-enum must be {COMMIT_TYPES}, found {types}",
            )

    path = root / ".pre-commit-config.yaml"
    if path.is_file():
        config = load_mapping(path, f) or {}
        for repo in dicts_in(config.get("repos")):
            for hook in dicts_in(repo.get("hooks")):
                if hook.get("id") != "conventional-pre-commit":
                    continue
                args = [a for a in map(str, as_list(hook.get("args"))) if not a.startswith("-")]
                if sorted(args) != sorted(COMMIT_TYPES):
                    f.add(
                        path,
                        "commit-types",
                        f"conventional-pre-commit args must be {COMMIT_TYPES}, found {args}",
                    )


def check_release_please(root: Path, f: Findings) -> None:
    config = root / "release-please-config.json"
    manifest = root / ".release-please-manifest.json"
    if config.is_file() != manifest.is_file():
        f.add(
            root,
            "release-please",
            "release-please-config.json and .release-please-manifest.json come as a pair",
            about=(config.name, manifest.name),
        )


def check_codecov(root: Path, f: Findings) -> None:
    path = root / "codecov.yml"
    if not path.is_file():
        return
    # Both statuses report their real result. An informational status always
    # passes, so a PR adding untested lines shows green and only Codecov's
    # comment says otherwise. They still cannot block a merge, because the
    # ruleset requires the gates and nothing else.
    config = load_mapping(path, f)
    if config is None:
        return
    status = as_dict(as_dict(config.get("coverage")).get("status"))
    for kind in ("project", "patch"):
        default = as_dict(status.get(kind)).get("default")
        if not isinstance(default, dict):
            f.add(path, "codecov", f"coverage.status.{kind}.default must be set")
            continue
        if default.get("informational") is True:
            f.add(
                path,
                "codecov",
                f"coverage.status.{kind}.default.informational must not be true: "
                "the status has to be able to fail to say anything",
            )
    project = as_dict(as_dict(status.get("project")).get("default"))
    if project.get("threshold") in (None, ""):
        f.add(
            path,
            "codecov",
            "coverage.status.project.default.threshold must be set (for example 0.1%), "
            "so one untested line at high coverage does not turn the project status red",
        )


def uses_prettier(root: Path) -> bool:
    # Any config file Prettier reads (.prettierrc, .prettierrc.json5, .toml,
    # prettier.config.ts and the rest), matched by pattern so a new format
    # still counts. Then package.json, parsed rather than searched, for a
    # `prettier` config key or dependency.
    if any(root.glob(".prettierrc*")) or any(root.glob("prettier.config.*")):
        return True
    package = root / "package.json"
    if not package.is_file():
        return False
    data = read_json(package) or {}
    if "prettier" in data:
        return True
    return any(
        "prettier" in as_dict(data.get(field))
        for field in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies")
    )


def check_markdown_formatter(root: Path, f: Findings) -> None:
    # mdformat and Prettier format Markdown differently, so a repo running
    # both would have each undo the other. mdformat owns it.
    if not (root / ".mdformat.toml").is_file():
        return
    if not uses_prettier(root):
        return
    ignore = root / ".prettierignore"
    lines = ignore.read_text().splitlines() if ignore.is_file() else []
    if not {"*.md", "**/*.md"} & {line.strip() for line in lines}:
        f.add(
            root,
            "markdown-formatter",
            "add *.md to .prettierignore: mdformat formats Markdown, and Prettier would undo it",
            about=(".prettierignore",),
        )


PLACEHOLDERS = re.compile(r"__(OWNER|REPO)__")


def check_placeholders(root: Path, f: Findings) -> None:
    # apply.sh fills these in; one left behind means a file was copied from
    # template/ by hand. Only the paths the template writes placeholders into.
    paths = [root / "README.md", root / "SECURITY.md"]
    github = root / ".github"
    if github.is_dir():
        paths += [p for p in github.rglob("*") if p.is_file()]
    for path in paths:
        if path.is_file() and PLACEHOLDERS.search(path.read_text(errors="ignore")):
            f.add(
                path,
                "placeholders",
                "unfilled __OWNER__ or __REPO__; copy template files with "
                "apply.sh, which fills them in",
            )


CHECKS = [
    check_workflows,
    check_dependabot,
    check_instructions,
    check_gitattributes,
    check_commit_types,
    check_release_please,
    check_codecov,
    check_markdown_formatter,
    check_placeholders,
]


def glob_matches(pattern: str, path: str) -> bool:
    """Match a whole path from the repo root: * and ? stop at a slash, **
    crosses it, **/ also matches no folder, and a final / means everything
    under that folder. Any other character is itself."""
    if pattern.endswith("/"):
        pattern += "**"
    special = {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*", "?": "[^/]"}
    tokens = re.findall(r"(?<![^/])\*\*/|\*\*|.", pattern, re.DOTALL)
    regex = "".join(special.get(token) or re.escape(token) for token in tokens)
    return re.fullmatch(regex, path, re.DOTALL) is not None


class Exemption(NamedTuple):
    path: str
    reason: str
    rules: frozenset[str]


def exemption_problems(entry) -> list[str]:
    if not isinstance(entry, dict):
        return ["must be a mapping with path and reason"]
    problems = [
        f"set {key} to some text"
        for key in ("path", "reason")
        if not isinstance(entry.get(key), str) or not entry[key].strip()
    ]
    # A misspelt `rules` would otherwise exempt the path from every rule.
    problems += [
        f"unknown key {key!r}; use path, reason and rules"
        for key in entry
        if key not in ("path", "reason", "rules")
    ]
    if "rules" in entry:
        rules = entry["rules"]
        if not isinstance(rules, list) or not rules:
            problems.append("rules must be a list of rule ids; leave it out to exempt from all")
        else:
            problems += [
                f"unknown rule {rule!r}; the ids are {', '.join(sorted(RULES))}"
                for rule in rules
                if not isinstance(rule, str) or rule not in RULES
            ]
    return problems


def load_exemptions(root: Path, f: Findings) -> list[Exemption]:
    """The repo's exemptions. A faulty entry is reported and exempts nothing."""
    path = root / EXEMPT_FILE
    if not path.is_file():
        return []
    try:
        entries = load_yaml(path)
    except (yaml.YAMLError, ValueError) as error:
        reason = " ".join(str(error).split())
        f.add(path, "conventions-exempt", f"not readable as YAML: {reason}")
        return []
    if entries is None:
        return []
    if not isinstance(entries, list):
        f.add(path, "conventions-exempt", "must be a list of entries with path and reason")
        return []
    exemptions = []
    for number, entry in enumerate(entries, 1):
        problems = exemption_problems(entry)
        for problem in problems:
            f.add(path, "conventions-exempt", f"entry {number}: {problem}")
        if not problems:
            reason = " ".join(entry["reason"].split())
            rules = frozenset(entry.get("rules") or RULES)
            exemptions.append(Exemption(entry["path"], reason, rules))
    return exemptions


class Result(NamedTuple):
    errors: list[tuple[str, str, str]]
    # Each exemption with the findings it covers. Two may cover the same one.
    skipped: list[tuple[Exemption, list[tuple[str, str, str]]]]


def check_repo(root: Path) -> Result:
    f = Findings(root.resolve())
    for check in CHECKS:
        check(f.root, f)
    exemptions = load_exemptions(f.root, f)
    errors = []
    skipped = [(exemption, []) for exemption in exemptions]
    for error, files in zip(f.errors, f.files, strict=True):
        covering = [
            found
            for exemption, found in skipped
            # The exemption file cannot excuse itself.
            if error[0] != EXEMPT_FILE
            and error[1] in exemption.rules
            and any(glob_matches(exemption.path, file) for file in files)
        ]
        for found in covering:
            found.append(error)
        if not covering:
            errors.append(error)
    return Result(errors, skipped)


def run(root: Path) -> list[tuple[str, str, str]]:
    return check_repo(root).errors


def main(argv: list[str]) -> int:
    root = Path(argv[1] if len(argv) > 1 else ".")
    errors, skipped = check_repo(root)
    annotate = os.environ.get("GITHUB_ACTIONS") == "true"
    for exemption, found in skipped:
        count = f"{len(found)} finding(s) skipped" if found else "nothing to skip, so remove it?"
        print(f"Exempt {exemption.path!r} ({exemption.reason}): {count}")
        for path, rule, message in found:
            print(f"  {path}: [{rule}] {message}")
    if skipped:
        print()
    for path, rule, message in errors:
        if annotate:
            print(f"::error file={path},title={rule}::{message}")
        else:
            print(f"{path}: [{rule}] {message}")
    if errors:
        print(f"\n{len(errors)} convention(s) not met. See STANDARDS.md.")
        return 1
    if any(found for _, found in skipped):
        print("All conventions met, apart from the exempt findings above.")
    else:
        print("All conventions met.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
