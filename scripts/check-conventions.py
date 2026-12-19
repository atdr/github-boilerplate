#!/usr/bin/env python3
"""Checks a repository against the conventions in STANDARDS.md.

Usage: check-conventions.py [REPO_ROOT]

Each rule here exists because the prose version of it drifted at least once in
a real repo. Enforcing it is what keeps it true. Every finding names its rule,
and STANDARDS.md has a section per rule saying why.

Runs in CI through .github/workflows/conventions.yml, and locally by hand.
Exits 1 if anything fails.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

import yaml

# The single list of commit types. conventional.yml's `types` default must
# match it, and so must every commitlint or pre-commit config.
COMMIT_TYPES = ["feat", "fix", "perf", "refactor", "test", "docs", "chore", "ci"]

PR_ONLY_EVENTS = {"pull_request", "pull_request_target"}
COMMITLINT_CONFIGS = [
    "commitlint.config.js",
    "commitlint.config.cjs",
    "commitlint.config.mjs",
    "commitlint.config.ts",
]


class Findings:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.errors: list[tuple[str, str, str]] = []

    def add(self, path: Path, rule: str, message: str) -> None:
        self.errors.append((str(path.relative_to(self.root)), rule, message))


def load_yaml(path: Path):
    with path.open() as f:
        return yaml.safe_load(f)


def triggers(workflow: dict) -> set[str]:
    # PyYAML follows YAML 1.1, where a bare `on` key parses as boolean True.
    on = workflow.get("on", workflow.get(True))
    if isinstance(on, str):
        return {on}
    if isinstance(on, list):
        return set(on)
    if isinstance(on, dict):
        return set(on)
    return set()


# A command, not a mention: at the start of a line or after a shell operator,
# so `echo "npm ci runs in the build job"` passes. `npm pack` and `npm run`
# run the package's own scripts. Variable assignments may come first
# (`CI=true npm ci`), and so may a shell keyword (`if npm ci; then`). It knows
# these commands only: a build behind make, a script or an action gets past.
INSTALL_OR_BUILD = re.compile(
    r"(?:^|[;&|(])\s*(?:(?:if|then|else|elif|do|while|until|!|time|exec|command|env)\s+|\w+=\S*\s+)*"
    r"(?P<command>npm (?:ci|install|i|pack|run)\b|(?:python3? -m )?pip3? install|python3? -m build|uv (?:sync|build|pip)\b)",
    re.MULTILINE,
)


def mints_credentials(permissions) -> bool:
    # A job without its own block inherits the workflow's; write-all grants
    # id-token too.
    if permissions == "write-all":
        return True
    return isinstance(permissions, dict) and permissions.get("id-token") == "write"


def check_workflows(root: Path, f: Findings) -> None:
    workflows = root / ".github" / "workflows"
    if not workflows.is_dir():
        return
    for path in sorted([*workflows.glob("*.yml"), *workflows.glob("*.yaml")]):
        workflow = load_yaml(path) or {}

        # GitHub labels a check `<workflow name> / <job name>` and never shows
        # the filename, so the name is what maps a check back to its file.
        if workflow.get("name") != path.stem:
            f.add(
                path,
                "workflow-name",
                f"top-level name must be {path.stem!r} (the filename stem), "
                f"found {workflow.get('name')!r}; describe the job instead",
            )

        if "permissions" not in workflow:
            f.add(
                path,
                "workflow-permissions",
                "set top-level permissions (contents: read, or {}) and widen "
                "them per job",
            )

        for job_id, job in (workflow.get("jobs") or {}).items():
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
        if not triggers(workflow) <= PR_ONLY_EVENTS:
            blocks = [("workflow", workflow.get("concurrency"))] + [
                (f"job {job_id!r}", job.get("concurrency"))
                for job_id, job in (workflow.get("jobs") or {}).items()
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
                elif "pull_request" in str(cancel) and "run_id" not in str(concurrency.get("group", "")):
                    f.add(
                        path,
                        "concurrency",
                        f"{where}: a group shared outside pull requests drops "
                        "pending runs on main; key it by github.run_id there, "
                        "e.g. ${{ github.workflow }}-${{ github.event_name == "
                        "'pull_request' && github.ref || github.run_id }}",
                    )

        # A job that can mint a registry credential runs no dependency's
        # install scripts and no build backend: a build job packs, and the
        # publish job only publishes what it downloaded.
        for job_id, job in (workflow.get("jobs") or {}).items():
            if not mints_credentials(job.get("permissions", workflow.get("permissions"))):
                continue
            for step in job.get("steps") or []:
                match = INSTALL_OR_BUILD.search(str(step.get("run", "")))
                if match:
                    f.add(
                        path,
                        "publish-build",
                        f"job {job_id!r} holds id-token: write and runs "
                        f"{match.group('command')!r}; build in a job without "
                        "it, upload the result, and only publish here",
                    )

        # A types override would split the one commit type list in two.
        for job_id, job in (workflow.get("jobs") or {}).items():
            uses = str(job.get("uses", ""))
            if uses.endswith("/conventional.yml") or "/conventional.yml@" in uses:
                if "types" in (job.get("with") or {}):
                    f.add(
                        path,
                        "commit-types",
                        f"job {job_id!r} overrides conventional.yml's types; "
                        "change the list in github-boilerplate instead",
                    )


def check_dependabot(root: Path, f: Findings) -> None:
    path = root / ".github" / "dependabot.yml"
    if not path.is_file():
        f.add(root, "dependabot", "missing .github/dependabot.yml")
        return
    config = load_yaml(path) or {}
    updates = config.get("updates") or []

    ecosystems = [u.get("package-ecosystem") for u in updates]
    if "github-actions" not in ecosystems:
        f.add(
            path,
            "dependabot",
            "add a github-actions entry: major-tag pins never cross a major "
            "version on their own",
        )

    # A uv project's dependencies live in uv.lock, which only the uv ecosystem
    # updates; pip would leave the lock, and so CI and the release, unchanged.
    # The entry has to cover the root, where the lock is, not some other folder.
    def covers_root(update: dict) -> bool:
        folders = update.get("directories") or [update.get("directory")]
        return any(str(folder).rstrip("/") == "" for folder in folders if folder)

    uv_at_root = any(
        u.get("package-ecosystem") == "uv" and covers_root(u) for u in updates
    )
    if (root / "uv.lock").is_file() and not uv_at_root:
        f.add(
            path,
            "dependabot-uv",
            "this repo has a uv.lock, so add a package-ecosystem: uv entry "
            "for directory /; pip does not update the lock",
        )

    for update in updates:
        ecosystem = update.get("package-ecosystem")
        message = update.get("commit-message") or {}
        if "prefix" not in message:
            f.add(
                path,
                "dependabot-prefix",
                f"{ecosystem}: set commit-message.prefix so release-please "
                "treats the bump deliberately",
            )
        if ecosystem in {"npm", "pip", "uv"}:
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
        for name, group in (update.get("groups") or {}).items():
            if (group or {}).get("applies-to") == "security-updates":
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
        f.add(root, "agents-md", "missing AGENTS.md")
    if not claude.is_symlink() or os.readlink(claude) != "AGENTS.md":
        f.add(
            root,
            "agents-md",
            "CLAUDE.md must be a symlink to AGENTS.md, so every tool reads "
            "one file",
        )


def check_gitattributes(root: Path, f: Findings) -> None:
    path = root / ".gitattributes"
    lines = path.read_text().splitlines() if path.is_file() else []
    if not any(line.split() == ["*", "text=auto"] for line in lines):
        f.add(root, "gitattributes", ".gitattributes must contain '* text=auto'")


def type_list(text: str) -> list[str] | None:
    match = re.search(r"['\"]type-enum['\"]\s*:\s*\[[^\[]*\[([^\]]*)\]", text)
    if not match:
        return None
    return re.findall(r"['\"]([a-z]+)['\"]", match.group(1))


def check_commit_types(root: Path, f: Findings) -> None:
    for name in COMMITLINT_CONFIGS:
        path = root / name
        if not path.is_file():
            continue
        types = type_list(path.read_text())
        if types is None:
            f.add(
                path,
                "commit-types",
                "set a type-enum rule; config-conventional's own list allows "
                "build, style and revert, which the standard does not",
            )
        elif sorted(types) != sorted(COMMIT_TYPES):
            f.add(
                path,
                "commit-types",
                f"type-enum must be {COMMIT_TYPES}, found {types}",
            )

    path = root / ".pre-commit-config.yaml"
    if path.is_file():
        config = load_yaml(path) or {}
        for repo in config.get("repos") or []:
            for hook in repo.get("hooks") or []:
                if hook.get("id") != "conventional-pre-commit":
                    continue
                args = [a for a in hook.get("args") or [] if not a.startswith("-")]
                if sorted(args) != sorted(COMMIT_TYPES):
                    f.add(
                        path,
                        "commit-types",
                        f"conventional-pre-commit args must be {COMMIT_TYPES}, "
                        f"found {args}",
                    )


def check_release_please(root: Path, f: Findings) -> None:
    config = root / "release-please-config.json"
    manifest = root / ".release-please-manifest.json"
    if config.is_file() != manifest.is_file():
        f.add(
            root,
            "release-please",
            "release-please-config.json and .release-please-manifest.json "
            "come as a pair",
        )


def check_codecov(root: Path, f: Findings) -> None:
    path = root / "codecov.yml"
    if not path.is_file():
        return
    # Both statuses report their real result. An informational status always
    # passes, so a PR adding untested lines shows green and only Codecov's
    # comment says otherwise. They still cannot block a merge, because the
    # ruleset requires the gates and nothing else.
    status = ((load_yaml(path) or {}).get("coverage") or {}).get("status") or {}
    for kind in ("project", "patch"):
        default = (status.get(kind) or {}).get("default")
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
    project = (status.get("project") or {}).get("default") or {}
    if isinstance(project, dict) and project.get("threshold") in (None, ""):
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
    try:
        data = json.loads(package.read_text())
    except ValueError:
        return False
    if "prettier" in data:
        return True
    return any(
        "prettier" in (data.get(field) or {})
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
            "add *.md to .prettierignore: mdformat formats Markdown, and "
            "Prettier would undo it",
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


def run(root: Path) -> list[tuple[str, str, str]]:
    findings = Findings(root.resolve())
    for check in CHECKS:
        check(findings.root, findings)
    return findings.errors


def main(argv: list[str]) -> int:
    root = Path(argv[1] if len(argv) > 1 else ".")
    errors = run(root)
    annotate = os.environ.get("GITHUB_ACTIONS") == "true"
    for path, rule, message in errors:
        if annotate:
            print(f"::error file={path},title={rule}::{message}")
        else:
            print(f"{path}: [{rule}] {message}")
    if errors:
        print(f"\n{len(errors)} convention(s) not met. See STANDARDS.md.")
        return 1
    print("All conventions met.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
