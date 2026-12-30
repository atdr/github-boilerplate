"""The boilerplate's own guards: each overlay applies cleanly and passes its
own conventions, the checker catches what it claims to, and the places that
must agree with each other do."""

from __future__ import annotations

import ast
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
OVERLAYS = ["core", "node", "python", "tex"]
PIN = re.compile(r"uses: atdr/github-boilerplate/\S+@\S+")
HOOK_REPO = "repo: https://github.com/atdr/github-boilerplate"

spec = importlib.util.spec_from_file_location(
    "check_conventions", ROOT / "scripts" / "check-conventions.py"
)
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)


def apply_command(*args: str, root: Path = ROOT) -> list[str]:
    """apply.sh with its arguments, run by $APPLY_BASH when set. CI sets it
    to macOS's /bin/bash, the 3.2 the script is written for, since the
    shebang finds whatever newer bash is first on PATH."""
    command = [str(root / "scripts" / "apply.sh"), *args]
    shell = os.environ.get("APPLY_BASH")
    return [shell, *command] if shell else command


def apply(overlay: str, target: Path) -> Path:
    target.mkdir(parents=True, exist_ok=True)
    subprocess.run(apply_command(overlay, str(target)), check=True, capture_output=True)
    return target


def diff(overlay: str, target: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        apply_command(overlay, str(target), "--diff"),
        capture_output=True,
        text=True,
    )


@pytest.mark.parametrize("overlay", OVERLAYS)
def test_diff_finds_a_fresh_copy_unchanged(overlay, tmp_path):
    result = diff(overlay, apply(overlay, tmp_path / "repo"))
    assert result.returncode == 0, result.stdout
    assert "every copied file matches" in result.stdout


def test_diff_shows_an_edited_copy_and_a_missing_one(tmp_path):
    repo = apply("node", tmp_path / "repo")
    ci = repo / ".github/workflows/ci.yml"
    ci.write_text(ci.read_text().replace("scripts: lint format:check test", "scripts: lint test"))
    (repo / "SECURITY.md").unlink()
    result = diff("node", repo)
    assert result.returncode == 1
    assert "-      scripts: lint format:check test" in result.stdout
    assert "+      scripts: lint test" in result.stdout
    assert "missing from the repo:\n    SECURITY.md" in result.stdout


def test_apply_rejects_more_than_one_option(tmp_path):
    repo = apply("core", tmp_path / "repo")
    (repo / "SECURITY.md").write_text("edited\n")
    result = subprocess.run(
        apply_command("core", str(repo), "--force", "--diff"),
        capture_output=True,
        text=True,
    )
    assert result.returncode == 2
    assert (repo / "SECURITY.md").read_text() == "edited\n"


def test_diff_leaves_the_skeletons_alone(tmp_path):
    repo = apply("core", tmp_path / "repo")
    (repo / "README.md").write_text("# Something else entirely\n")
    result = diff("core", repo)
    assert result.returncode == 0, result.stdout
    assert "README.md" in result.stdout.splitlines()[-1]


def rules(root: Path) -> set[str]:
    return {rule for _, rule, _ in checker.run(root)}


@pytest.mark.parametrize("overlay", OVERLAYS)
def test_overlay_meets_its_own_conventions(overlay, tmp_path):
    assert checker.run(apply(overlay, tmp_path / overlay)) == []


@pytest.mark.parametrize("overlay", OVERLAYS)
def test_applied_markdown_is_formatted(overlay, tmp_path):
    # Checked here rather than in template/ itself, where the placeholders
    # (__REPO__) read as bold.
    root = apply(overlay, tmp_path / overlay)
    result = subprocess.run(
        [sys.executable, "-m", "mdformat", "--check", "."],
        cwd=root,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def test_this_repo_meets_its_own_conventions():
    assert checker.run(ROOT) == []


@pytest.mark.parametrize("overlay", OVERLAYS)
def test_apply_reruns_cleanly(overlay, tmp_path):
    # A rerun copies nothing, which bash 3.2 once failed on (an empty array
    # is unbound there under set -u).
    apply(overlay, tmp_path)
    result = subprocess.run(apply_command(overlay, str(tmp_path)), capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert "copied: 0 file(s)" in result.stdout


def test_apply_leaves_existing_files_alone(tmp_path):
    (tmp_path / "README.md").write_text("mine\n")
    apply("core", tmp_path)
    assert (tmp_path / "README.md").read_text() == "mine\n"


def test_overlay_file_replaces_core_file(tmp_path):
    apply("node", tmp_path)
    applied = (tmp_path / ".github" / "dependabot.yml").read_text()
    assert applied == (ROOT / "template/node/.github/dependabot.yml").read_text()


def test_apply_fills_every_placeholder(tmp_path):
    apply("node", tmp_path)
    for path in tmp_path.rglob("*"):
        if path.is_file() and not path.is_symlink():
            text = path.read_text()
            assert "__OWNER__" not in text and "__REPO__" not in text, path
            assert "x-release-please-version" not in text, path


# --- the checker catches what it claims to -------------------------------


@pytest.fixture
def repo(tmp_path):
    return apply("node", tmp_path / "repo")


def edit_yaml(path: Path, change) -> None:
    data = yaml.safe_load(path.read_text())
    change(data)
    path.write_text(yaml.safe_dump(data, sort_keys=False))


def test_catches_a_workflow_named_for_what_it_does(repo):
    edit_yaml(repo / ".github/workflows/ci.yml", lambda w: w.update(name="CI"))
    assert "workflow-name" in rules(repo)


def test_catches_a_job_without_a_timeout(repo):
    def drop(w):
        del w["jobs"]["gate"]["timeout-minutes"]

    edit_yaml(repo / ".github/workflows/ci.yml", drop)
    assert "job-timeout" in rules(repo)


def test_catches_cancelling_runs_on_main(repo):
    def cancel(w):
        w["concurrency"]["cancel-in-progress"] = True

    edit_yaml(repo / ".github/workflows/ci.yml", cancel)
    assert "concurrency" in rules(repo)


def test_catches_a_ci_group_shared_on_main(repo):
    def share(w):
        w["concurrency"]["group"] = "${{ github.workflow }}-${{ github.ref }}"

    edit_yaml(repo / ".github/workflows/ci.yml", share)
    assert "concurrency" in rules(repo)


def test_allows_cancelling_a_pr_only_workflow(repo):
    text = (repo / ".github/workflows/pull-request.yml").read_text()
    assert "cancel-in-progress: true" in text
    assert "concurrency" not in rules(repo)


def concurrency_findings(root: Path, on) -> bool:
    """Whether a workflow with these triggers is reported for cancelling."""
    workflows = root / ".github/workflows"
    workflows.mkdir(parents=True, exist_ok=True)
    workflow = {
        "name": "x",
        "on": on,
        "permissions": {},
        "concurrency": {"group": "x", "cancel-in-progress": True},
        "jobs": {},
    }
    (workflows / "x.yml").write_text(yaml.safe_dump(workflow, sort_keys=False))
    return "concurrency" in rules(root)


@pytest.mark.parametrize(
    "push",
    [
        {"branches-ignore": ["main"]},
        {"branches-ignore": "main"},
        {"branches-ignore": ["dependabot/**", "ma*"]},
        {"branches-ignore": ["**"]},
        {"branches": ["develop"]},
        {"branches": "develop"},
        {"branches": ["Main", "mai", "main2"]},
        {"branches": ["feature/**", "*/main", "**/develop"]},
        {"branches": ["**", "!main"]},
        {"branches": ["main", "!ma[a-j]n"]},
        {"branches": ["develop"], "tags": ["v*"]},
        {"branches": ["develop"], "paths": ["src/**"]},
        {"tags": ["v*"]},
        {"tags-ignore": ["v0*"]},
    ],
)
def test_allows_cancelling_a_push_workflow_that_cannot_run_on_main(tmp_path, monkeypatch, push):
    monkeypatch.delenv("DEFAULT_BRANCH", raising=False)
    assert not concurrency_findings(tmp_path, {"push": push})
    assert not concurrency_findings(tmp_path, {"push": push, "pull_request": None})
    assert concurrency_findings(tmp_path, {"push": push, "workflow_dispatch": None})


@pytest.mark.parametrize(
    "push",
    [
        None,
        {},
        {"paths": ["src/**"]},
        {"branches": ["main"]},
        {"branches": "main"},
        {"branches": ["*"]},
        {"branches": ["**"]},
        {"branches": ["m?ain"]},
        {"branches": ["mai+n"]},
        {"branches": ["[k-n]ain"]},
        {"branches": ["main"], "tags": ["v*"]},
        # Order decides: a later pattern takes main back in.
        {"branches": ["**", "!main", "ma*"]},
        {"branches": ["!main", "**"]},
        {"branches": ["**", "!main/**"]},
        {"branches-ignore": ["develop"]},
        {"branches-ignore": ["Main", "main/**", "*/main"]},
        {"tags": []},
        # Rejected or not documented by GitHub, so still reported.
        {"branches": None},
        {"branches": []},
        {"branches": ["!develop"]},
        {"branches": ["mai[n"]},
        {"branches": ["release\\*"]},
        {"branches": [1.0]},
        {"branches": ["**/main"]},
        {"branches-ignore": ["**/main"]},
        {"branches": ["**", "!mai[n"]},
        {"branches-ignore": ["mai[n"]},
        {"branches-ignore": ["main", "!main"]},
        {"branches": ["develop"], "branches-ignore": ["main"]},
        {"tags": ["v*"], "tags-ignore": ["v0*"]},
        # One part that cannot be read is enough, beside others that can.
        {"branches": ["mai[n", "!main"]},
        {"branches-ignore": ["main", "mai[n"]},
        {"tags": {"unexpected": "value"}},
        {"tags": [1.0]},
        {"tags": ["mai[n"]},
        {"branches": ["develop"], "tags": ["mai[n"]},
    ],
)
def test_catches_cancelling_a_push_workflow_that_may_run_on_main(tmp_path, monkeypatch, push):
    monkeypatch.delenv("DEFAULT_BRANCH", raising=False)
    assert concurrency_findings(tmp_path, {"push": push})


@pytest.mark.parametrize(
    "on",
    [
        "push",
        ["push", "pull_request"],
        {"schedule": [{"cron": "0 0 * * 1"}]},
        {"workflow_dispatch": None},
        {"workflow_call": None},
        {"repository_dispatch": None},
        {"release": {"types": ["published"]}},
        {"create": None},
        # These filters pick the run or queue to follow, not where this runs.
        {"workflow_run": {"workflows": ["ci"], "branches-ignore": ["main"]}},
        {"merge_group": {"branches-ignore": ["main"]}},
    ],
)
def test_catches_cancelling_under_every_other_event(tmp_path, on):
    assert concurrency_findings(tmp_path, on)


def test_concurrency_uses_the_default_branch_ci_passes(tmp_path, monkeypatch):
    monkeypatch.setenv("DEFAULT_BRANCH", "trunk")
    assert concurrency_findings(tmp_path, {"push": {"branches": ["trunk"]}})
    assert not concurrency_findings(tmp_path, {"push": {"branches": ["main"]}})
    # An event without a repository in its payload passes an empty string.
    monkeypatch.setenv("DEFAULT_BRANCH", "")
    assert concurrency_findings(tmp_path, {"push": {"branches": ["main"]}})


def test_conventions_workflow_passes_the_default_branch():
    workflow = yaml.safe_load((ROOT / ".github/workflows/reusable-standards.yml").read_text())
    step = workflow["jobs"]["standards"]["steps"][-1]
    assert "check-conventions.py" in step["run"]
    assert step["env"] == {"DEFAULT_BRANCH": "${{ github.event.repository.default_branch }}"}


def test_catches_a_security_updates_group(repo):
    def group(d):
        d["updates"][0]["groups"]["security"] = {"applies-to": "security-updates"}

    edit_yaml(repo / ".github/dependabot.yml", group)
    assert "dependabot-security-group" in rules(repo)


def test_catches_a_releasing_dev_dependency_prefix(repo):
    def prefix(d):
        d["updates"][0]["commit-message"]["prefix-development"] = "fix"

    edit_yaml(repo / ".github/dependabot.yml", prefix)
    assert "dependabot-prefix" in rules(repo)


@pytest.mark.parametrize(
    "group, message, passes",
    [
        ("pins", {"prefix": "fix(deps)", "prefix-development": "chore(deps)"}, True),
        ("pins", {"prefix-development": "chore(deps)"}, False),
        ("pins", {"prefix": "fix(deps)", "prefix-development": "fix(deps)"}, False),
        ("pins", None, False),
        # The entry names a group that is not defined.
        ("other", {"prefix": "fix(deps)", "prefix-development": "chore(deps)"}, False),
    ],
)
def test_a_grouped_entry_takes_its_prefixes_from_the_group(repo, group, message, passes):
    def join(d):
        shared = {"schedule": {"interval": "weekly"}}
        if message is not None:
            shared["commit-message"] = message
        d["multi-ecosystem-groups"] = {"pins": shared}
        entry = {"package-ecosystem": "pip", "directory": "/", "patterns": ["*"]}
        d["updates"].append({**entry, "multi-ecosystem-group": group})

    edit_yaml(repo / ".github/dependabot.yml", join)
    assert ("dependabot-prefix" not in rules(repo)) == passes


def test_catches_claude_md_as_a_real_file(repo):
    (repo / "CLAUDE.md").unlink()
    (repo / "CLAUDE.md").write_text("split instructions\n")
    assert "agents-md" in rules(repo)


def test_allows_a_claude_md_that_only_imports_agents_md(repo):
    (repo / "CLAUDE.md").unlink()
    (repo / "CLAUDE.md").write_text("@AGENTS.md\n")
    assert "agents-md" not in rules(repo)


@pytest.mark.parametrize(
    "text",
    ["", "AGENTS.md\n", "@README.md\n", "@AGENTS.md\nAlso run the tests.\n", "See @AGENTS.md\n"],
)
def test_catches_a_claude_md_that_is_more_or_less_than_the_import(repo, text):
    (repo / "CLAUDE.md").unlink()
    (repo / "CLAUDE.md").write_text(text)
    assert "agents-md" in rules(repo)


def test_catches_a_claude_md_linked_to_another_file(repo):
    (repo / "CLAUDE.md").unlink()
    (repo / "other.md").write_text("@AGENTS.md\n")
    (repo / "CLAUDE.md").symlink_to("other.md")
    assert "agents-md" in rules(repo)


@pytest.mark.parametrize(
    "line, normalises",
    [
        ("* text=auto", True),
        ("* text=auto eol=lf", True),
        ("*  eol=lf\ttext=auto", True),
        ("* text=auto diff -merge", True),
        ("* -text text=auto", True),
        ("* binary text=auto", True),
        ("* text=auto -text", False),
        ("* text=auto !text", False),
        ("* text=auto -text=auto", False),
        ("* text=auto binary", False),
        ("* text=auto # everything", False),
        ("# * text=auto", False),
        ("#* text=auto", False),
        ("* eol=lf", False),
        ("*.md text=auto", False),
        # A macro stands for its own attributes.
        ("[attr]raw -text\n* text=auto raw", False),
        ("[attr]raw -text\n* raw text=auto", True),
        ("[attr]raw -text\n* text=auto -raw", True),
        ("[attr]raw -diff\n* text=auto raw", True),
        ("[attr]inner -text\n[attr]outer inner\n* text=auto outer", False),
        ("[attr]normal text=auto\n* normal", True),
    ],
)
def test_gitattributes_line_is_read_as_git_reads_it(tmp_path, line, normalises):
    (tmp_path / ".gitattributes").write_text(line + "\n")
    assert ("gitattributes" not in rules(tmp_path)) is normalises
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    git = subprocess.run(
        ["git", "check-attr", "text", "any.file"], cwd=tmp_path, capture_output=True, text=True
    )
    assert (git.stdout.strip() == "any.file: text: auto") is normalises


def test_allows_dependabot_yaml(repo):
    github = repo / ".github"
    (github / "dependabot.yml").rename(github / "dependabot.yaml")
    assert checker.run(repo) == []


def test_checks_inside_dependabot_yaml(repo):
    github = repo / ".github"
    (github / "dependabot.yml").unlink()
    (github / "dependabot.yaml").write_text("version: 2\nupdates: []\n")
    assert [(path, rule) for path, rule, _ in checker.run(repo)] == [
        (".github/dependabot.yaml", "dependabot")
    ]


def test_dependabot_yml_is_the_one_checked_when_both_exist(repo):
    github = repo / ".github"
    good = (github / "dependabot.yml").read_text()
    (github / "dependabot.yaml").write_text("updates: []\n")
    assert checker.run(repo) == []
    (github / "dependabot.yaml").write_text(good)
    (github / "dependabot.yml").write_text("updates: []\n")
    assert "dependabot" in rules(repo)


def test_catches_a_missing_dependabot_config(repo):
    (repo / ".github/dependabot.yml").unlink()
    assert "dependabot" in rules(repo)


def test_catches_a_drifted_commit_type_list(repo):
    path = repo / ".commitlintrc.yaml"
    path.write_text(path.read_text() + "rules: {type-enum: [2, always, [feat, fix]]}\n")
    assert "commit-types" in rules(repo)


def test_catches_a_drifted_pre_commit_type_list(tmp_path):
    root = apply("python", tmp_path)
    # The hook repos used up to 2.x, and may still have.
    path = root / ".pre-commit-config.yaml"
    old = "repos: [{hooks: [{id: conventional-pre-commit, args: [--strict, feat, fix]}]}]\n"
    path.write_text(old)
    assert "commit-types" in rules(root)


@pytest.mark.parametrize("kind", ["project", "patch"])
def test_catches_a_coverage_status_that_cannot_fail(repo, kind):
    def always_green(c):
        c["coverage"]["status"][kind]["default"]["informational"] = True

    edit_yaml(repo / "codecov.yml", always_green)
    assert "codecov" in rules(repo)


def test_catches_a_project_status_with_no_threshold(repo):
    def no_threshold(c):
        del c["coverage"]["status"]["project"]["default"]["threshold"]

    edit_yaml(repo / "codecov.yml", no_threshold)
    assert "codecov" in rules(repo)


# --- things that must agree --------------------------------------------------


def exempt(root: Path, *entries) -> None:
    (root / ".github").mkdir(exist_ok=True)
    (root / checker.EXEMPT_FILE).write_text(yaml.safe_dump(list(entries)))


def add_generated_workflow(root: Path, name: str = "platform-sync") -> str:
    """A workflow that breaks workflow-name, workflow-permissions and job-timeout."""
    path = root / f".github/workflows/{name}.yml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("name: Sync\non: push\njobs:\n  sync:\n    steps: []\n")
    return path.relative_to(root).as_posix()


def test_exempts_a_path_from_every_rule_and_prints_what_it_skipped(repo, capsys):
    path = add_generated_workflow(repo)
    assert checker.main(["", str(repo)]) == 1
    capsys.readouterr()
    exempt(repo, {"path": ".github/workflows/platform-*.yml", "reason": "generated\nupstream"})
    assert checker.main(["", str(repo)]) == 0
    out = capsys.readouterr().out
    assert "Exempt '.github/workflows/platform-*.yml' (generated upstream): 3 finding(s)" in out
    for rule in ("workflow-name", "workflow-permissions", "job-timeout"):
        assert f"  {path}: [{rule}] " in out
    assert "All conventions met, apart from the exempt findings above." in out


def test_an_exemption_annotates_nothing_in_ci(repo, capsys, monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    exempt(repo, {"path": add_generated_workflow(repo), "reason": "generated"})
    assert checker.main(["", str(repo)]) == 0
    assert "::" not in capsys.readouterr().out


def test_an_exemption_covers_only_its_rules_and_paths(repo):
    path = add_generated_workflow(repo)
    other = add_generated_workflow(repo, "ours")
    exempt(repo, {"path": path, "reason": "generated", "rules": ["job-timeout", "workflow-name"]})
    assert sorted((where, rule) for where, rule, _ in checker.run(repo)) == [
        (other, "job-timeout"),
        (other, "workflow-name"),
        (other, "workflow-permissions"),
        (path, "workflow-permissions"),
    ]


def test_an_exemption_that_matches_nothing_is_mentioned_without_failing(repo, capsys):
    exempt(repo, {"path": "gone.yml", "reason": "generated"})
    assert checker.main(["", str(repo)]) == 0
    out = capsys.readouterr().out
    assert "Exempt 'gone.yml' (generated): nothing to skip" in out
    assert out.endswith("\nAll conventions met.\n")


def test_output_without_an_exemption_file_is_the_findings_alone(tmp_path, capsys, monkeypatch):
    # CI sets it, and the checker then prints annotations.
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    apply("core", tmp_path)
    assert checker.main(["", str(tmp_path)]) == 0
    assert capsys.readouterr().out == "All conventions met.\n"
    (tmp_path / "AGENTS.md").unlink()
    assert checker.main(["", str(tmp_path)]) == 1
    assert capsys.readouterr().out == (
        ".: [agents-md] missing AGENTS.md\n\n1 convention(s) not met. See STANDARDS.md.\n"
    )


@pytest.mark.parametrize(
    "pattern, path, matches",
    [
        ("a/b.yml", "a/b.yml", True),
        ("b.yml", "a/b.yml", False),
        ("a/b", "a/b.yml", False),
        ("A/b.yml", "a/b.yml", False),
        ("a.yml", "axyml", False),
        ("*", "b.yml", True),
        ("*", "a/b.yml", False),
        ("a/*", "a/b/c.yml", False),
        ("a/*.yml", "a/.b.yml", True),
        ("a/?.yml", "a/b.yml", True),
        ("a?b.yml", "a/b.yml", False),
        ("**", ".github/a/b.yml", True),
        ("a/**", "a/b/c.yml", True),
        ("a/**", "ab/c.yml", False),
        ("**/b.yml", "b.yml", True),
        ("**/b.yml", "a/c/b.yml", True),
        ("**/b.yml", "a/ab.yml", False),
        ("a/**/b.yml", "a/b.yml", True),
        ("a**/b.yml", "ab.yml", False),
        ("a/", "a/b/c.yml", True),
        ("a/", "ab/c.yml", False),
        ("a", "a/b.yml", False),
        (".", "a.yml", False),
        ("[ab].yml", "a.yml", False),
        ("[ab].yml", "[ab].yml", True),
    ],
)
def test_exemption_globs(pattern, path, matches):
    assert checker.glob_matches(pattern, path) is matches


ROOT_FINDINGS = {
    "AGENTS.md": "agents-md",
    "CLAUDE.md": "agents-md",
    ".gitattributes": "gitattributes",
    ".github/dependabot.yml": "dependabot",
    ".github/dependabot.yaml": "dependabot",
    "release-please-config.json": "release-please",
    ".release-please-manifest.json": "release-please",
    ".prettierignore": "markdown-formatter",
}


@pytest.mark.parametrize("path, rule", ROOT_FINDINGS.items())
def test_a_finding_on_the_repo_root_is_exempt_by_the_file_it_is_about(tmp_path, path, rule):
    (tmp_path / ".mdformat.toml").write_text("")
    (tmp_path / ".prettierrc").write_text("{}")
    (tmp_path / "release-please-config.json").write_text("{}")
    before = checker.run(tmp_path)
    assert {where for where, _, _ in before} == {"."}
    assert {found for _, found, _ in before} == set(ROOT_FINDINGS.values())
    exempt(tmp_path, {"path": path, "reason": "generated"})
    hidden = [error for error in before if error not in checker.run(tmp_path)]
    assert [found for _, found, _ in hidden] == [rule]
    exempt(tmp_path, {"path": ".", "reason": "generated"})
    assert checker.run(tmp_path) == before


@pytest.mark.parametrize(
    "text, problem",
    [
        ("path: a.yml\nreason: x\n", "must be a list"),
        ("- a.yml\n", "entry 1: must be a mapping"),
        ("- path: '**'\n", "entry 1: set reason"),
        ("- {path: '**', reason: ' '}\n", "entry 1: set reason"),
        ("- {path: '**', reason: 2024}\n", "entry 1: set reason"),
        ("- reason: x\n", "entry 1: set path"),
        ("- {path: '**', reason: x, rules: [job-timeouts]}\n", "unknown rule 'job-timeouts'"),
        ("- {path: '**', reason: x, rules: [conventions-exempt]}\n", "unknown rule"),
        ("- {path: '**', reason: x, rules: [[job-timeout]]}\n", "unknown rule"),
        ("- {path: '**', reason: x, rules: job-timeout}\n", "rules must be a list"),
        ("- {path: '**', reason: x, rules: []}\n", "rules must be a list"),
        ("- {path: '**', reason: x, rules: }\n", "rules must be a list"),
        ("- {path: '**', reason: x, rule: [job-timeout]}\n", "unknown key 'rule'"),
        ("- path: *.yml\n  reason: x\n", "not readable as YAML"),
        ("- path: a\n  reason: 2024-99-99\n", "not readable as YAML"),
    ],
)
def test_a_faulty_exemption_is_reported_and_exempts_nothing(repo, text, problem):
    path = add_generated_workflow(repo)
    before = checker.run(repo)
    assert {where for where, _, _ in before} == {path}
    (repo / checker.EXEMPT_FILE).write_text(text)
    after = checker.run(repo)
    assert after[: len(before)] == before
    assert [(where, rule) for where, rule, _ in after[len(before) :]] == [
        (checker.EXEMPT_FILE, "conventions-exempt")
    ]
    assert problem in after[-1][2]
    assert "\n" not in after[-1][2]


def test_a_faulty_exemption_leaves_the_others_working(repo):
    exempt(repo, {"path": "a"}, {"path": add_generated_workflow(repo), "reason": "generated"})
    assert rules(repo) == {"conventions-exempt"}


def test_the_exemption_file_cannot_exempt_itself(repo):
    everything = {"path": "**", "reason": "__OWNER__ said so"}
    exempt(repo, everything, {"path": checker.EXEMPT_FILE})
    assert {(path, rule) for path, rule, _ in checker.run(repo)} == {
        (checker.EXEMPT_FILE, "placeholders"),
        (checker.EXEMPT_FILE, "conventions-exempt"),
    }


@pytest.mark.parametrize("text", ["", "# none yet\n", "[]\n"])
def test_an_empty_exemption_file_is_fine(repo, text):
    (repo / checker.EXEMPT_FILE).write_text(text)
    assert checker.run(repo) == []


def test_every_rule_can_be_exempted_and_is_documented():
    source = (ROOT / "scripts/check-conventions.py").read_text()
    reported = {
        call.args[1].value
        for call in ast.walk(ast.parse(source))
        if isinstance(call, ast.Call) and ast.unparse(call.func) == "f.add"
    }
    assert reported == checker.RULES | {"conventions-exempt"}
    documented = set(re.findall(r"\[([a-z-]+)\]", (ROOT / "STANDARDS.md").read_text()))
    assert reported <= documented


def test_the_documented_exemptions_are_valid(repo):
    section = (ROOT / "STANDARDS.md").read_text().split("[conventions-exempt]\n")[1]
    (repo / checker.EXEMPT_FILE).write_text(section.split("```yaml\n")[1].split("```")[0])
    assert checker.run(repo) == []


def test_commitlint_types_match_the_checker():
    config = (ROOT / "commitlint/config.js").read_text()
    assert checker.type_list(config) == checker.COMMIT_TYPES


def test_every_template_pin_is_rewritten_on_release():
    config = json.loads((ROOT / "release-please-config.json").read_text())
    entries = config["packages"]["."]["extra-files"]
    # package.json has a version of its own, which npm needs to install it.
    versions = {(e["path"], e["jsonpath"]) for e in entries if e.get("type") == "json"}
    assert versions == {
        ("package.json", "$.version"),
        ("package-lock.json", "$.version"),
        ("package-lock.json", "$.packages[''].version"),
    }
    entries = [e for e in entries if not isinstance(e, dict) or e.get("type") != "json"]
    # A bare path to a .yml file gets release-please's YAML updater, which
    # looks for a `version` key and ignores the x-release-please-version
    # markers. Only the generic updater reads them.
    assert all(isinstance(e, dict) and e.get("type") == "generic" for e in entries)
    extra_files = {e["path"] for e in entries}
    pinned = set()
    # README's example pin too, so it never shows a stale version.
    template = [p for p in (ROOT / "template").rglob("*") if p.suffix in (".yml", ".yaml")]
    for path in [*template, ROOT / "README.md"]:
        previous = ""
        for line in path.read_text().splitlines():
            hook, previous = HOOK_REPO in previous, line
            if hook or PIN.search(line):
                assert line.endswith("# x-release-please-version"), (path, line)
                pinned.add(str(path.relative_to(ROOT)))
    assert pinned == extra_files


def gate_names(path: Path) -> set[str]:
    workflow = yaml.safe_load(path.read_text())
    return {
        job["name"]
        for job in workflow["jobs"].values()
        if str(job.get("name", "")).endswith(" gate")
    }


def test_ruleset_requires_exactly_the_core_gates():
    ruleset = json.loads((ROOT / "settings/ruleset-main.json").read_text())
    (checks,) = [r for r in ruleset["rules"] if r["type"] == "required_status_checks"]
    required = {c["context"] for c in checks["parameters"]["required_status_checks"]}
    workflows = ROOT / "template/core/.github/workflows"
    assert required == set().union(*(gate_names(p) for p in workflows.glob("*.yml")))


@pytest.mark.parametrize("overlay", ["node", "python"])
def test_language_overlays_have_the_ci_gate_configure_requires(overlay):
    assert gate_names(ROOT / f"template/{overlay}/.github/workflows/ci.yml") == {"ci gate"}
    assert '"ci gate"' in (ROOT / "scripts/ruleset.jq").read_text()


def test_codecov_ships_only_with_the_overlays_that_report_coverage():
    # Only node and python report coverage; a core or TeX repo has none, so
    # the file lives in each language overlay, not core.
    shipped = sorted(p.parent.name for p in (ROOT / "template").glob("*/codecov.yml"))
    assert shipped == ["node", "python"]
    node, python = (ROOT / f"template/{o}/codecov.yml" for o in shipped)
    assert node.read_text() == python.read_text()


def ruleset(*gates: str, admin_bypass: bool = False, copilot_review: bool = False) -> dict:
    result = subprocess.run(
        [
            "jq",
            "--arg",
            "gates",
            "".join(f"{g}\n" for g in gates),
            "--arg",
            "admin_bypass",
            str(admin_bypass).lower(),
            "--arg",
            "copilot_review",
            str(copilot_review).lower(),
            "-f",
            str(ROOT / "scripts/ruleset.jq"),
            str(ROOT / "settings/ruleset-main.json"),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(result.stdout)


def required_checks(rules: dict) -> list[str] | None:
    found = [r for r in rules["rules"] if r["type"] == "required_status_checks"]
    if not found:
        return None
    return [c["context"] for c in found[0]["parameters"]["required_status_checks"]]


@pytest.mark.parametrize(
    "gates, expected",
    [
        (
            ("pull-request gate", "checks gate", "ci gate"),
            ["pull-request gate", "checks gate", "ci gate"],
        ),
        (("pull-request gate", "checks gate"), ["pull-request gate", "checks gate"]),
        (("checks gate",), ["checks gate"]),
        ((), None),
    ],
)
def test_ruleset_requires_only_the_gates_present(gates, expected):
    rules = ruleset(*gates)
    assert required_checks(rules) == expected
    # Everything else in the ruleset applies whatever the repo's workflows.
    assert {"deletion", "non_fast_forward", "pull_request"} <= {r["type"] for r in rules["rules"]}


def test_ruleset_binds_admins_unless_the_repo_opts_out():
    assert ruleset("checks gate")["bypass_actors"] == []
    assert ruleset("checks gate", admin_bypass=True)["bypass_actors"] == [
        {"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"}
    ]
    # The bypass is for the admin alone: everything else still applies.
    assert required_checks(ruleset("checks gate", admin_bypass=True)) == ["checks gate"]


@pytest.mark.parametrize("gates", [("checks gate",), ()])
def test_ruleset_requests_a_copilot_review_on_every_push(gates):
    # A fresh review per push: copilot-auto-merge.yml acts only on an approval
    # of the PR's current head.
    rules = ruleset(*gates, copilot_review=True)["rules"]
    (rule,) = [r for r in rules if r["type"] == "copilot_code_review"]
    assert rule["parameters"] == {"review_on_push": True, "review_draft_pull_requests": False}


@pytest.mark.parametrize("gates", [("checks gate",), ()])
def test_ruleset_has_no_copilot_review_without_the_pilot(gates):
    # Elsewhere the rule would spend Copilot credits on reviews nothing uses.
    assert not [r for r in ruleset(*gates)["rules"] if r["type"] == "copilot_code_review"]


def test_template_claude_md_is_a_symlink():
    assert os.readlink(ROOT / "template/core/CLAUDE.md") == "AGENTS.md"


def test_apply_pins_and_strips_markers_after_a_release(tmp_path):
    # After the first release, release-please has rewritten the template pins
    # from v0.0.0 to the released version. apply.sh must still strip the marker.
    copy = tmp_path / "boilerplate"
    shutil.copytree(
        ROOT, copy, symlinks=True, ignore=shutil.ignore_patterns(".git", "node_modules")
    )
    (copy / ".release-please-manifest.json").write_text('{".": "0.3.1"}\n')
    for path in (copy / "template").rglob("*.yml"):
        path.write_text(path.read_text().replace("@v0.0.0 #", "@v0.3.1 #"))
    target = tmp_path / "repo"
    target.mkdir()
    subprocess.run(
        apply_command("node", str(target), root=copy),
        check=True,
        capture_output=True,
    )
    ci = (target / ".github/workflows/ci.yml").read_text()
    assert "reusable-node-ci.yml@v0.3.1\n" in ci
    assert "x-release-please-version" not in ci


def test_this_repos_workflow_copies_match_the_template(tmp_path):
    copy = tmp_path / "boilerplate"
    for part in ("scripts", "template/core/.github/workflows"):
        shutil.copytree(ROOT / part, copy / part)
    generated = copy / ".github/workflows"
    generated.mkdir(parents=True)
    subprocess.run(apply_command("--self", root=copy), check=True, capture_output=True)
    names = {p.name for p in (ROOT / "template/core/.github/workflows").iterdir()}
    assert {p.name for p in generated.iterdir()} == names
    for name in names:
        committed = (ROOT / ".github/workflows" / name).read_text()
        assert committed == (generated / name).read_text(), f"{name}: run scripts/apply.sh --self"


def test_apply_ignores_a_non_github_remote(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(
        ["git", "-C", str(tmp_path), "remote", "add", "origin", "https://gitlab.com/me/proj.git"],
        check=True,
    )
    apply("core", tmp_path)
    assert "/atdr/" + tmp_path.name + "/" in (tmp_path / "SECURITY.md").read_text()


@pytest.mark.parametrize("overlay", ["core", "tex"])
def test_readme_has_no_ci_badges_without_a_ci_workflow(overlay, tmp_path):
    readme = (apply(overlay, tmp_path) / "README.md").read_text()
    assert "[![CI]" not in readme and "[![Coverage]" not in readme


@pytest.mark.parametrize("overlay", OVERLAYS)
def test_every_overlay_ignores_secrets(overlay, tmp_path):
    ignored = (apply(overlay, tmp_path) / ".gitignore").read_text().splitlines()
    assert {".env", ".env.*", "*.pem", "*.key"} <= set(ignored)


def test_catches_a_cancelling_job_on_main(repo):
    def cancel(w):
        w["jobs"]["gate"]["concurrency"] = {"group": "x", "cancel-in-progress": True}

    edit_yaml(repo / ".github/workflows/ci.yml", cancel)
    assert "concurrency" in rules(repo)


def test_dependabot_covers_every_template_workflow_directory():
    config = yaml.safe_load((ROOT / ".github/dependabot.yml").read_text())
    (actions,) = [u for u in config["updates"] if u["package-ecosystem"] == "github-actions"]
    expected = {"/"} | {
        "/" + str(p.relative_to(ROOT)) for p in (ROOT / "template").glob("*/.github/workflows")
    }
    assert set(actions["directories"]) == expected


def test_dependabot_bumps_each_action_once_across_directories():
    config = yaml.safe_load((ROOT / ".github/dependabot.yml").read_text())
    (actions,) = [u for u in config["updates"] if u["package-ecosystem"] == "github-actions"]
    assert [g.get("group-by") for g in actions["groups"].values()] == ["dependency-name"]


@pytest.mark.parametrize("overlay", ["node", "python"])
def test_language_overlays_group_development_updates(overlay):
    config = yaml.safe_load((ROOT / f"template/{overlay}/.github/dependabot.yml").read_text())
    others = {"github-actions", "pre-commit"}
    (packages,) = [u for u in config["updates"] if u["package-ecosystem"] not in others]
    groups = list((packages.get("groups") or {}).values())
    assert {"dependency-type": "development", "update-types": ["minor", "patch"]} in groups


def test_every_template_release_pr_workflow_says_to_approve_its_runs():
    for path in (ROOT / "template").glob("*/.github/workflows/*.yml"):
        text = path.read_text()
        if "googleapis/release-please-action" in text:
            assert "Approve and run" in text, path


def all_workflows():
    return sorted(
        [
            *(ROOT / ".github/workflows").glob("*.yml"),
            *(ROOT / "template").glob("*/.github/workflows/*.yml"),
        ]
    )


def test_every_gate_is_the_same_gate():
    # The gate is copied into each caller rather than shared, because a
    # required check is named by its own job. This keeps the copies identical.
    gates = []
    for path in all_workflows():
        for job in yaml.safe_load(path.read_text())["jobs"].values():
            if str(job.get("name", "")).endswith(" gate"):
                body = {k: v for k, v in job.items() if k not in ("name", "needs")}
                gates.append((path.relative_to(ROOT), body))
    assert len(gates) > 1
    first = gates[0][1]
    assert first["if"] == "${{ !cancelled() }}"
    for path, body in gates:
        assert body == first, path


def test_every_gate_is_one_the_checker_reads():
    # gate-needs holds each gate's needs to the other jobs, here and in every
    # overlay (the two tests that run the checker over them), but only for a
    # gate named after its file.
    gates = {path: gate_names(path) for path in all_workflows() if gate_names(path)}
    assert len(gates) > 1
    for path, names in gates.items():
        assert names == {f"{path.stem} gate"}, path.relative_to(ROOT)


@pytest.mark.parametrize(
    "results, passes",
    [
        ("success", True),
        ("success skipped", True),
        ("success failure", False),
        ("cancelled success", False),
        # Not in GitHub's docs: a job that never got a runner.
        ("success abandoned success", False),
    ],
)
def test_the_gate_passes_only_on_success_and_skipped(results, passes):
    jobs = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())["jobs"]
    # GitHub's own shell for a run: step with no shell: set.
    command = ["bash", "-e", "-c", jobs["gate"]["steps"][0]["run"]]
    done = subprocess.run(command, env={**os.environ, "RESULTS": results}, capture_output=True)
    assert (done.returncode == 0) is passes


def test_settings_allow_squash_merges_only():
    repository = json.loads((ROOT / "settings/repository.json").read_text())
    assert repository["allow_squash_merge"] is True
    assert repository["allow_merge_commit"] is False
    assert repository["allow_rebase_merge"] is False
    assert repository["squash_merge_commit_title"] == "PR_TITLE"


def test_only_release_please_repos_let_actions_open_prs():
    base = json.loads((ROOT / "settings/actions-workflow.json").read_text())
    assert base == {
        "default_workflow_permissions": "read",
        "can_approve_pull_request_reviews": False,
    }
    extra = json.loads((ROOT / "settings/actions-workflow-release-please.json").read_text())
    assert extra == {"can_approve_pull_request_reviews": True}


def test_configure_sends_every_settings_file():
    script = (ROOT / "scripts/configure.sh").read_text()
    for path in (ROOT / "settings").glob("*.json"):
        assert f"$settings/{path.name}" in script, path.name


def environments(workflow: str) -> list[str]:
    result = subprocess.run(
        ["awk", "-f", str(ROOT / "scripts/workflow-environments.awk")],
        input=workflow,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.splitlines()


@pytest.mark.parametrize(
    "declaration",
    [
        "environment: pypi",
        "environment: 'pypi'",
        'environment: "pypi"',
        "environment: pypi  # trusted publisher",
        "environment: { name: pypi, url: https://pypi.org }",
        "environment: {name: 'pypi'}",
        "environment:\n      name: pypi\n      url: https://pypi.org",
        'environment:\n      url: https://pypi.org\n      name: "pypi"',
    ],
)
def test_configure_reads_each_environment_form(declaration):
    workflow = f"jobs:\n  publish:\n    {declaration}\n    runs-on: ubuntu-latest\n"
    assert environments(workflow) == ["pypi"]


def test_configure_ignores_commented_and_unrelated_names():
    workflow = (
        "jobs:\n"
        "  a:\n"
        "    # environment: pypi\n"
        "    environment:\n"
        "      name: npm-prerelease\n"
        "    steps:\n"
        "      - name: Publish\n"
    )
    assert environments(workflow) == ["npm-prerelease"]


@pytest.mark.parametrize("overlay", ["node", "python"])
def test_configure_finds_the_template_environments(overlay):
    workflows = ROOT / f"template/{overlay}/.github/workflows"
    text = "".join(path.read_text() for path in sorted(workflows.glob("*.yml")))
    expected = {"node": {"npm-release", "npm-prerelease"}, "python": {"pypi-release"}}[overlay]
    assert set(environments(text)) == expected


BADGE = re.compile(r"^\[!\[[^\]]+\]\((?P<image>[^)]+)\)\]\([^)]+\)$")


@pytest.mark.parametrize("readme", ["README.md", "template/core/README.md"])
def test_badges_are_flat_square_shields(readme):
    badges = [m for line in (ROOT / readme).read_text().splitlines() if (m := BADGE.match(line))]
    assert badges
    for badge in badges:
        image = badge["image"]
        assert image.startswith("https://img.shields.io/"), image
        assert "style=flat-square" in image, image
        if "/actions/workflow/status/" in image:
            assert "branch=main" in image, image


def test_breaking_changes_bump_the_major():
    # Pre-1.0 the config made a breaking change bump the minor. Left in, the
    # options would do nothing now, but would read as if they still applied.
    package = json.loads((ROOT / "release-please-config.json").read_text())["packages"]["."]
    assert not {"bump-minor-pre-major", "bump-patch-for-minor-pre-major", "initial-version"} & set(
        package
    )


def test_catches_prettier_and_mdformat_both_owning_markdown(repo):
    (repo / ".prettierignore").write_text("node_modules/\n")
    assert "markdown-formatter" in rules(repo)


def test_prettier_without_mdformat_is_left_alone(repo):
    (repo / ".prettierignore").write_text("node_modules/\n")
    (repo / ".mdformat.toml").unlink()
    assert "markdown-formatter" not in rules(repo)


@pytest.mark.parametrize("overlay", ["core", "node", "python", "tex"])
def test_boilerplate_pins_move_together(overlay):
    # One PR per boilerplate release, not one per pinned workflow file.
    config = yaml.safe_load((ROOT / f"template/{overlay}/.github/dependabot.yml").read_text())
    (actions,) = [u for u in config["updates"] if u["package-ecosystem"] == "github-actions"]
    assert actions["groups"]["github-boilerplate"]["patterns"] == ["atdr/github-boilerplate*"]


def test_catches_a_placeholder_copied_by_hand(repo):
    shutil.copy(ROOT / "template/core/.github/FUNDING.yml", repo / ".github/FUNDING.yml")
    assert "placeholders" in rules(repo)


PUBLISHERS = {
    "template/node/.github/workflows/publish-release.yml": "publish",
    "template/node/.github/workflows/publish-prerelease.yml": "publish-prerelease",
    "template/python/.github/workflows/publish-release.yml": "publish",
}


@pytest.mark.parametrize("path, job", PUBLISHERS.items())
def test_publishing_jobs_are_checked(path, job):
    # The publish-build rule skips any job that cannot publish, so the job that
    # actually publishes must be one that holds id-token: write.
    jobs = yaml.safe_load((ROOT / path).read_text())["jobs"]
    assert jobs[job]["permissions"] == {"id-token": "write"}


@pytest.mark.parametrize(
    "run, flagged",
    [
        ("npm ci", True),
        ("echo start\nnpm ci", True),
        ("cd pkg && npm install", True),
        ("npm pack", True),
        ("npm run build", True),
        ("python -m build", True),
        ("pip install build", True),
        ("uv sync --frozen", True),
        ("CI=true npm ci", True),
        ("python -m pip install build", True),
        ("python3 -m build", True),
        ("if npm ci; then echo ok; fi", True),
        ("while ! pip install build; do sleep 1; done", True),
        ("env CI=1 npm ci", True),
        ("pip3 install build", True),
        ("NODE_ENV=production HUSKY=0 npm install", True),
        ("sudo pip install -r requirements.txt", True),
        ("sudo -u runner -E npm ci", True),
        ("uv run python -m build", True),
        ("uv run --no-sync python -m build", True),
        ("uv run --no-sync twine check dist/*", False),
        ("npm  ci", True),
        ("npm\tci", True),
        ("python3.13 -m build", True),
        ("pip3.13 install build", True),
        ("npm \\\n  ci", True),
        ('echo "$(npm ci)"', True),
        ("echo `pip install build`", True),
        ("{ npm ci; }", True),
        # Second review round: shell context.
        ("cat <<EOF\n$(npm ci)\nEOF", True),
        ("cat <<'EOF'\n$(npm ci)\nEOF", False),
        ("echo '<<EOF'\nnpm ci", True),
        ("echo x # <<EOF\nnpm ci", True),
        ("echo ready # note\nnpm ci", True),
        ("echo ';' npm ci", False),
        ('echo "" npm ci', False),
        ("# $(npm ci)", False),
        ('echo "\\$(npm ci)"', False),
        ("echo \"'$(npm ci)'\"", True),
        ("cat <<-EOF\n\tpip install build\n\tEOF\nnpm publish x.tgz", False),
        ("npm ci 2>&1 | tee log", True),
        ('out=$(echo "$(npm ci)")', True),
        # Third round: options before the command.
        ("env -u CI npm ci", True),
        ("env -C pkg npm ci", True),
        ("env -S 'npm ci'", True),
        ("timeout 10m npm ci", True),
        ("npm --prefix . ci", True),
        ("npm --silent publish x.tgz", False),
        ("pip --disable-pip-version-check install build", True),
        ("python -I -m build", True),
        ("python -mbuild", True),
        ("python setup.py sdist", True),
        ("uv --project . sync", True),
        ("uv run --no-sync --with build python -m build", True),
        ("uv run --no-sync --directory pkg python -m build", True),
        ("uv run --no-sync --directory pkg twine check dist/*", False),
        ("uvx twine check dist/*", True),
        ("command -v npm", False),
        # Fourth round.
        ('echo "$(( $(npm ci >/dev/null; echo 1) ))"', True),
        ("echo $(( $(npm ci >/dev/null; echo 1) ))", True),
        ("cat <<EOF\n$(\nnpm ci\n)\nEOF", True),
        ('cat <<< "ready"\nnpm ci', True),
        ("npm ci>build.log", True),
        (">build.log npm ci", True),
        ("2>&1 npm ci", True),
        ("echo hi > npm ci", False),
        ("diff <(npm ci) x", True),
        ("uv run -- python release.py --no-sync", True),
        ("uv run --no-sync -- echo --with", False),
        ("npm --prefix install publish ./package.tgz", False),
        ("npm --silent publish --tag test ./package.tgz", False),
        # Fifth round.
        ('cat <<"END TEXT"\nnotes\nEND TEXT\nnpm ci', True),
        ('cat <<"END TEXT"\nnpm ci\nEND TEXT', False),
        ("cat <<END\\ TEXT\nnpm ci\nEND TEXT\nnpm publish x.tgz", False),
        ('echo "npm ci runs in the build job"', False),
        ('echo "Built artifact; npm ci ran earlier"', False),
        ("echo 'done && npm ci'", False),
        ("# npm ci runs in the build job", False),
        ("cat <<'EOF'\nnpm ci\nEOF", False),
        ("cat <<EOF > notes.txt\npip install build\nEOF\necho done", False),
        ('npm publish "$1" --tag "$tag"', False),
        ("npm publish ./package.tgz", False),
    ],
)
def test_install_or_build_matches_commands_not_mentions(run, flagged):
    assert bool(checker.install_or_build(run)) is flagged


def test_catches_a_build_where_a_credential_can_be_minted(repo):
    # The single job layout from before the build/publish split.
    def build_in_publish(w):
        w["jobs"]["publish"]["steps"].insert(0, {"run": "npm ci"})

    edit_yaml(repo / ".github/workflows/publish-release.yml", build_in_publish)
    assert "publish-build" in rules(repo)


@pytest.mark.parametrize(
    "permissions, flagged",
    [
        # Written out, not read from the checker, so that dropping one there fails.
        ({"id-token": "write"}, True),
        ({"contents": "write"}, True),
        ({"packages": "write"}, True),
        ({"deployments": "write"}, True),
        ({"pages": "write"}, True),
        ({"attestations": "write"}, True),
        ("write-all", True),
        ({"contents": "read", "pages": "write"}, True),
        ({"contents": "read", "id-token": "none"}, False),
        ({"issues": "write", "pull-requests": "write"}, False),
        ("read-all", False),
        ({}, False),
    ],
)
@pytest.mark.parametrize("level", ["workflow", "job"])
def test_a_job_that_can_publish_does_not_build(repo, level, permissions, flagged):
    def set_permissions(w):
        if level == "job":
            w["jobs"]["build"]["permissions"] = permissions
        else:
            w["permissions"] = permissions
            del w["jobs"]["build"]["permissions"]

    edit_yaml(repo / ".github/workflows/publish-release.yml", set_permissions)
    assert ("publish-build" in rules(repo)) is flagged


def test_prerelease_runs_queue_per_version():
    workflow = yaml.safe_load(
        (ROOT / "template/node/.github/workflows/publish-prerelease.yml").read_text()
    )
    assert workflow["concurrency"]["group"] == "${{ github.workflow }}-${{ inputs.version }}"
    assert workflow["concurrency"]["cancel-in-progress"] is False


@pytest.mark.parametrize("config", [".prettierrc.json5", ".prettierrc.toml", "prettier.config.ts"])
def test_finds_prettier_from_any_config_file(tmp_path, config):
    root = apply("core", tmp_path)
    (root / config).write_text("")
    assert "markdown-formatter" in rules(root)


def test_finds_prettier_as_a_dependency_however_package_json_is_spaced(tmp_path):
    root = apply("core", tmp_path)
    (root / "package.json").write_text('{"devDependencies": {"prettier" : "^3.0.0"}}')
    assert "markdown-formatter" in rules(root)


def test_core_repo_without_prettier_is_left_alone(tmp_path):
    root = apply("core", tmp_path)
    (root / "package.json").write_text('{"devDependencies": {"eslint": "^9.0.0"}}')
    assert "markdown-formatter" not in rules(root)


def test_catches_a_uv_project_on_the_pip_ecosystem(tmp_path):
    root = apply("python", tmp_path)
    (root / "uv.lock").write_text("version = 1\n")
    assert "dependabot-uv" in rules(root)


def test_uv_project_on_the_uv_ecosystem_passes(tmp_path):
    root = apply("python", tmp_path)
    (root / "uv.lock").write_text("version = 1\n")
    path = root / ".github/dependabot.yml"
    path.write_text(path.read_text().replace("package-ecosystem: pip", "package-ecosystem: uv"))
    assert "dependabot-uv" not in rules(root)


def test_python_ci_runs_every_tool_through_the_chosen_installer():
    # Each job detects uv.lock, installs uv only then, and runs ruff and pytest
    # behind $RUN, which is `uv run --locked` with a lock and empty without.
    workflow = yaml.safe_load((ROOT / ".github/workflows/reusable-python-ci.yml").read_text())
    for job_id, job in workflow["jobs"].items():
        # Neither runs a tool of the project: one looks for uv.lock, the other
        # only runs where there is none.
        if job_id in ("audit-plan", "runtime-audit"):
            continue
        steps = job["steps"]
        names = [s.get("name") for s in steps]
        assert "Use uv if the repo has a lockfile" in names, job_id
        uv = [s for s in steps if str(s.get("uses", "")).startswith("astral-sh/setup-uv@")]
        assert len(uv) == 1 and uv[0]["if"] == "steps.tool.outputs.uv == 'true'", job_id
        for step in steps:
            command = str(step.get("run", ""))
            if command.split()[:1] in (["ruff"], ["pytest"]):
                raise AssertionError(f"{job_id}: {command!r} bypasses $RUN")
        # The audit reads the lock with `uv export` rather than installing it.
        if job_id == "audit":
            continue
        install = next(st for st in steps if st.get("name") == "Install")
        assert "uv sync --locked $UV_SYNC_ARGS" in install["run"], job_id


def python_ci_audit_step(name: str, job_id: str = "audit") -> str:
    job = yaml.safe_load((ROOT / ".github/workflows/reusable-python-ci.yml").read_text())["jobs"][
        job_id
    ]
    return next(s["run"] for s in job["steps"] if s.get("name") == name)


def test_python_ci_audits_in_its_own_job_like_node_ci():
    # Same input name and default as reusable-node-ci, so a caller opts out of either
    # the same way, and a job of its own outside the version matrix.
    python = yaml.safe_load((ROOT / ".github/workflows/reusable-python-ci.yml").read_text())
    node = yaml.safe_load((ROOT / ".github/workflows/reusable-node-ci.yml").read_text())
    for workflow in (python, node):
        audit = workflow[True]["workflow_call"]["inputs"]["audit"]
        assert audit["type"] == "boolean" and audit["default"] is True
        job = workflow["jobs"]["audit"]
        assert job["if"] == "inputs.audit"
        assert job["name"] == "dependency audit"
        assert "strategy" not in job
        assert "matrix" not in json.dumps(job)


def test_python_ci_blocks_on_runtime_and_reports_development_advisories():
    # Each tree is one pip-audit run per line of its args file; any failed run
    # fails the runtime step, and only annotates the development one.
    runtime = python_ci_audit_step("audit runtime dependencies")
    assert 'done 3< "$RUNNER_TEMP/audit/runtime.args"' in runtime
    assert "pip-audit --progress-spinner off $args || status=1" in runtime
    assert runtime.rstrip().endswith('exit "$status"')
    assert "|| true" not in runtime
    development = python_ci_audit_step("audit development tree (advisory)")
    assert 'done 3< "$RUNNER_TEMP/audit/development.args"' in development
    assert "pip-audit --progress-spinner off $args || status=1" in development
    assert "exit" not in development.split("done 3<")[1]
    assert "::error title=Development dependency advisory::" in development
    job = yaml.safe_load((ROOT / ".github/workflows/reusable-python-ci.yml").read_text())["jobs"][
        "audit"
    ]
    assert not any(s.get("continue-on-error") for s in job["steps"])


def test_python_ci_audit_resolves_runtime_without_extras_or_groups():
    resolve = python_ci_audit_step("Resolve runtime and development dependencies")
    export_args = re.search(r'export_args="([^"]*)"', resolve).group(1)
    assert "--no-default-groups" in export_args and "--frozen" in export_args
    # --frozen trusts the lock, so it is checked first: a stale lock fails.
    assert resolve.index("uv lock --check") < resolve.index("uv export")
    assert 'uv export $export_args -o "$out/export-runtime.txt"' in resolve
    # Never one selection of every extra and group: uv refuses it when the
    # project declares any of them conflicting.
    assert "--all-extras" not in resolve and "--all-groups" not in resolve
    assert "--selections pyproject.toml" in resolve
    # Each selections line is a list of arguments, workspace members included.
    assert "while read -r -a selection <&3; do" in resolve
    assert 'uv export $export_args "${selection[@]}"' in resolve
    assert '"$out/runtime" "$out/export-runtime.txt"' in resolve
    assert '"$out/development" "$out"/export-*.txt' in resolve
    # Without a lock this job installs only the development tree.
    assert "pip install" not in resolve and "--index-options" not in resolve
    # Fails rather than passing with nothing audited.
    assert "exit 1" in resolve


def test_python_ci_audit_runtime_install_takes_only_the_index_options():
    # Without a uv.lock the runtime tree resolves from the caller's indexes,
    # picked out of `install` by the script (tests/test_audit_requirements.py),
    # never by running it.
    resolve = python_ci_audit_step("Resolve runtime dependencies", "runtime-audit")
    assert '--index-options "$INSTALL"' in resolve
    assert "while IFS= read -r -d '' option; do" in resolve
    assert (
        '"$PYTHON" -m pip --python "$out/runtime/bin/python" install --quiet "${index[@]}" -e .'
        in resolve
    )
    assert "eval" not in resolve


def test_python_ci_audit_runs_the_no_lock_runtime_tree_per_matrix_python():
    # Without a lock a marker can make each Python's runtime tree different,
    # so each python-versions entry gets a job of its own. setup-python
    # resolves the entry (3.x, a range, pypy3.10) and python-path names the
    # interpreter it chose; nothing here matches versions itself.
    workflow = yaml.safe_load((ROOT / ".github/workflows/reusable-python-ci.yml").read_text())
    plan = workflow["jobs"]["audit-plan"]
    assert plan["if"] == "inputs.audit"
    assert plan["outputs"]["lock"] == "${{ steps.tool.outputs.uv }}"
    job = workflow["jobs"]["runtime-audit"]
    assert job["needs"] == "audit-plan"
    assert job["if"] == "inputs.audit && needs.audit-plan.outputs.lock != 'true'"
    assert job["strategy"]["matrix"]["python-version"] == "${{ fromJSON(inputs.python-versions) }}"
    assert job["strategy"]["fail-fast"] is False
    assert "${{ matrix.python-version }}" in job["name"]
    setup, tool = [
        s for s in job["steps"] if str(s.get("uses", "")).startswith("actions/setup-python@")
    ]
    assert setup["with"]["python-version"] == "${{ matrix.python-version }}"
    # pip-audit and the script run on the audit's Python, set up last so it is
    # the default: the matrix may hold a Python older than pip-audit supports.
    assert tool["with"]["python-version"] == "${{ inputs.python-version }}"
    assert job["steps"].index(tool) > job["steps"].index(setup)
    resolve = next(s for s in job["steps"] if s.get("name") == "Resolve runtime dependencies")
    assert resolve["env"]["PYTHON"] == f"${{{{ steps.{setup['id']}.outputs.python-path }}}}"
    assert '"$PYTHON" -m venv --without-pip "$out/runtime"' in resolve["run"]
    assert 'python -I "$RUNNER_TEMP/audit-requirements.py"' in resolve["run"]
    assert '"$PYTHON" -I' not in resolve["run"]


def test_python_ci_audit_fails_closed_on_the_runtime_tree():
    # Blocking, and never green with nothing checked: a no-lock leg fails
    # without a project or a site-packages to read, and the audit job's own
    # runtime step, the only one that may report nothing to audit, runs only
    # on a uv export.
    audit = yaml.safe_load((ROOT / ".github/workflows/reusable-python-ci.yml").read_text())["jobs"][
        "audit"
    ]
    runtime = next(s for s in audit["steps"] if s.get("name") == "audit runtime dependencies")
    assert runtime["if"] == "steps.tool.outputs.uv == 'true'"
    resolve = python_ci_audit_step("Resolve runtime dependencies", "runtime-audit")
    assert "::error title=Nothing to audit::" in resolve and "exit 1" in resolve
    leg = python_ci_audit_step("audit runtime dependencies", "runtime-audit")
    assert '[ ! -d "$SITE" ]' in leg and "exit 1" in leg
    assert 'pip-audit --progress-spinner off --skip-editable --path "$SITE"' in leg
    assert "|| true" not in leg and "|| status" not in leg and "No runtime dependencies" not in leg


def test_python_ci_audit_prepares_uv_exports_with_the_fetched_script():
    # Hashed, so pip-audit resolves nothing, after the script has dropped what
    # it cannot audit; one run per file the script wrote.
    resolve = python_ci_audit_step("Resolve runtime and development dependencies")
    assert 'python -I "$RUNNER_TEMP/audit-requirements.py"' in resolve
    assert 'echo "--disable-pip -r $file"' in resolve
    assert "--no-deps" not in resolve and "--no-hashes" not in resolve
    fetch = python_ci_audit_step("Fetch the pinned pip-audit requirements and script")
    assert "audit-requirements.py" in fetch and "$REF/scripts/$file" in fetch
    assert (ROOT / "scripts/audit-requirements.py").is_file()


def test_python_ci_audit_installs_the_pinned_pip_audit():
    pins = (ROOT / "scripts/requirements-audit.txt").read_text()
    assert re.search(r"^pip-audit==\S+$", pins, re.M)
    fetch = python_ci_audit_step("Fetch the pinned pip-audit requirements and script")
    assert "for file in requirements-audit.txt " in fetch and "$REF/scripts/$file" in fetch
    text = (ROOT / ".github/workflows/reusable-python-ci.yml").read_text()
    assert "REF: ${{ job.workflow_sha }}" in text
    # Dependabot's /scripts entry is what keeps the pin current.
    config = yaml.safe_load((ROOT / ".github/dependabot.yml").read_text())
    assert any(
        u["package-ecosystem"] == "pip" and u.get("directory") == "/scripts"
        for u in config["updates"]
    )


def test_template_ci_gate_needs_the_python_ci_job():
    # A failed job inside a reusable workflow fails the calling job, so the
    # audit fails `ci gate` through the job that calls reusable-python-ci.
    jobs = yaml.safe_load((ROOT / "template/python/.github/workflows/ci.yml").read_text())["jobs"]
    (caller,) = [i for i, j in jobs.items() if "/reusable-python-ci.yml@" in str(j.get("uses", ""))]
    assert "audit" not in (jobs[caller].get("with") or {})
    gate = next(j for j in jobs.values() if j.get("name") == "ci gate")
    assert caller in gate["needs"]


def test_uv_tools_run_in_the_synced_environment():
    # `uv run` without --no-sync would sync again with uv's defaults, which
    # leaves out the extras `uv-sync-args` installed.
    text = (ROOT / ".github/workflows/reusable-python-ci.yml").read_text()
    assert text.count('echo "RUN=uv run --no-sync"') == 3
    workflow = yaml.safe_load(text)
    assert workflow[True]["workflow_call"]["inputs"]["uv-sync-args"]["default"] == "--all-extras"


def test_catches_a_uv_entry_that_misses_the_root_lock(tmp_path):
    root = apply("python", tmp_path)
    (root / "uv.lock").write_text("version = 1\n")
    path = root / ".github/dependabot.yml"
    path.write_text(
        path.read_text().replace(
            "  - package-ecosystem: github-actions",
            "  - package-ecosystem: uv\n    directory: /tools\n    schedule:\n      interval: weekly\n"
            "    commit-message:\n      prefix: chore\n      prefix-development: chore\n"
            "  - package-ecosystem: github-actions",
        )
    )
    assert "dependabot-uv" in rules(root)


@pytest.mark.parametrize(
    "caller",
    [".github/workflows/auto-merge.yml", "template/core/.github/workflows/auto-merge.yml"],
)
def test_auto_merge_runs_the_default_branch_copy(caller):
    # pull_request would run the PR's own copy of the caller with a write
    # token, and a Dependabot PR edits that copy's reusable-workflow pin, so
    # a bump would run unreviewed code with write access (#93, reverted).
    workflow = yaml.safe_load((ROOT / caller).read_text())
    # PyYAML reads a bare `on:` as True.
    on = workflow.get("on", workflow.get(True))
    assert set(on) == {"pull_request_target"}
