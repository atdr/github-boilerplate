"""template-drift.sh compares a repo's copies with the template at the version
the repo pins, and never passes a failure off as an answer. Each test runs it
from a small boilerplate with three releases, so nothing here needs a network."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
CHECKS = """\
name: checks
jobs:
  markdown:
    uses: atdr/github-boilerplate/.github/workflows/markdown.yml@v0.0.0 # x-release-please-version
"""
CLEAN, DRIFT, USAGE, FAILED = 0, 1, 2, 3


GIT_USER = "[user]\n\tname = Example\n\temail = example@example.com\n"


@pytest.fixture(scope="module", autouse=True)
def git_environment(tmp_path_factory):
    """No signing, templates or URL rewriting from the machine's own config."""
    config = tmp_path_factory.mktemp("git") / "config"
    config.write_text(GIT_USER)
    with pytest.MonkeyPatch.context() as environment:
        environment.setenv("GIT_CONFIG_GLOBAL", str(config))
        environment.setenv("GIT_CONFIG_NOSYSTEM", "1")
        yield


def git(root: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(root), *args], check=True, capture_output=True, text=True
    )
    return result.stdout.strip()


def write(root: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


def release(root: Path, version: str, files: dict[str, str]) -> str:
    write(root, {**files, ".release-please-manifest.json": f'{{".": "{version}"}}\n'})
    git(root, "add", "-A")
    git(root, "commit", "-qm", f"release {version}")
    git(root, "tag", f"v{version}")
    return git(root, "rev-parse", "HEAD")


@pytest.fixture(scope="module")
def releases(git_environment, tmp_path_factory) -> Path:
    """v1.0.0, v1.1.0 (settings.txt changes) and v1.10.0 (extra.txt arrives,
    retired.txt goes), checked out at the last."""
    root = tmp_path_factory.mktemp("releases") / "boilerplate"
    (root / "scripts").mkdir(parents=True)
    for script in ("apply.sh", "template-drift.sh"):
        shutil.copy2(ROOT / "scripts" / script, root / "scripts" / script)
    git(root, "init", "-q", "-b", "main")
    core = root / "template" / "core"
    core.mkdir(parents=True)
    (core / "CLAUDE.md").symlink_to("AGENTS.md")
    release(
        root,
        "1.0.0",
        {
            "template/core/.github/workflows/checks.yml": CHECKS,
            "template/core/AGENTS.md": "# __REPO__\n",
            "template/core/LICENSE": "Copyright (c) 2020 Example\n",
            "template/core/README.md": "# __REPO__\n",
            "template/core/SECURITY.md": "https://github.com/__OWNER__/__REPO__/security\n",
            "template/core/retired.txt": "retired\n",
            "template/core/settings.txt": "one\ntwo\nthree\nfour\nfive\n",
            "template/node/node.txt": "node\n",
            "template/python/python.txt": "python\n",
            "template/tex/tex.txt": "tex\n",
        },
    )
    release(root, "1.1.0", {"template/core/settings.txt": "ONE\ntwo\nthree\nfour\nfive\n"})
    (core / "retired.txt").unlink()
    release(root, "1.10.0", {"template/core/extra.txt": "extra\n"})
    return root


@pytest.fixture
def boilerplate(releases, tmp_path) -> Path:
    return shutil.copytree(releases, tmp_path / "boilerplate", symlinks=True)


def bash(script: Path, *args: str, **kwargs) -> subprocess.CompletedProcess:
    shell = os.environ.get("APPLY_BASH", "bash")
    return subprocess.run([shell, str(script), *args], capture_output=True, text=True, **kwargs)


def drift(boilerplate: Path, *args: str) -> subprocess.CompletedProcess:
    return bash(boilerplate / "scripts" / "template-drift.sh", *args)


def copy_at(boilerplate: Path, version: str, overlay: str = "core") -> Path:
    """A repo that had the template applied at a release, in a directory whose
    name is not the repo's."""
    repo = boilerplate.parent / "checked-out-elsewhere"
    git(boilerplate.parent, "init", "-q", "-b", "main", str(repo))
    git(repo, "remote", "add", "origin", "git@github.com:example/widget.git")
    git(boilerplate, "checkout", "-q", version)
    applied = bash(boilerplate / "scripts" / "apply.sh", overlay, str(repo))
    git(boilerplate, "checkout", "-q", "main")
    assert applied.returncode == 0, applied.stderr
    return repo


def pin(repo: Path, ref: str, name: str = "checks.yml", workflow: str = "markdown.yml") -> None:
    path = repo / ".github" / "workflows" / name
    if not path.exists():
        path.write_text(CHECKS.replace("markdown.yml", workflow))
    path.write_text(re.sub(r"\.yml@.*", f".yml@{ref}", path.read_text()))


def rows(result: subprocess.CompletedProcess) -> dict[str, str]:
    """Each listed file of the move section, and what the report says to do."""
    section = result.stdout.partition("Moving to this checkout")[2]
    return {rel: verb for verb, rel in re.findall(r"^  ([a-z]+) +(\S+)", section, re.M)}


def test_a_copy_of_the_pinned_release_is_clean(boilerplate):
    # The current template differs from v1.0.0, which must not show as drift,
    # and neither may the owner, the repo or the LICENSE year.
    result = drift(boilerplate, str(copy_at(boilerplate, "v1.0.0")))
    assert result.returncode == CLEAN, result.stdout + result.stderr
    assert "example/widget: core template, compared at v1.0.0" in result.stdout
    assert "All 5 copied files match the template at v1.0.0." in result.stdout


def test_reports_an_edited_and_an_absent_file(boilerplate):
    repo = copy_at(boilerplate, "v1.0.0")
    (repo / "settings.txt").write_text("one\ntwo\nthree\nfour\nsix\n")
    (repo / "retired.txt").unlink()
    (repo / "README.md").write_text("rewritten, as it is meant to be\n")
    result = drift(boilerplate, str(repo))
    assert result.returncode == DRIFT
    assert "2 of 5 copied files" in result.stdout
    assert "  differs  settings.txt  (+1 -1)" in result.stdout
    assert "  absent   retired.txt" in result.stdout
    assert "+six" not in result.stdout
    assert "+six" in drift(boilerplate, str(repo), "--diff").stdout


def test_reports_a_symlink_replaced_by_a_file(boilerplate):
    repo = copy_at(boilerplate, "v1.0.0")
    (repo / "CLAUDE.md").unlink()
    (repo / "CLAUDE.md").write_text("@AGENTS.md\n")
    result = drift(boilerplate, str(repo), "--diff")
    assert result.returncode == DRIFT
    assert "-symlink to AGENTS.md" in result.stdout


def test_lists_what_a_move_to_the_checkout_needs(boilerplate):
    result = drift(boilerplate, str(copy_at(boilerplate, "v1.0.0")), "--diff")
    assert result.returncode == CLEAN
    # Not checks.yml, where only the pin differs.
    assert rows(result) == {"extra.txt": "add", "retired.txt": "remove", "settings.txt": "copy"}
    assert "+ONE" in result.stdout


@pytest.mark.parametrize(
    ("text", "verb"),
    [
        ("one\ntwo\nthree\nfour\nsix\n", "merge"),
        ("ONE\ntwo\nthree\nfour\nfive\n", "done"),
        ("ONE\ntwo\nthree\nfour\nsix\n", "done"),
        (None, "absent"),
    ],
    ids=["edited", "ported", "ported next to an edit", "not in the repo"],
)
def test_a_changed_file_says_how_to_bring_it_over(boilerplate, text, verb):
    repo = copy_at(boilerplate, "v1.0.0")
    if text is None:
        (repo / "settings.txt").unlink()
    else:
        (repo / "settings.txt").write_text(text)
    result = drift(boilerplate, str(repo))
    assert result.returncode == DRIFT
    assert rows(result)["settings.txt"] == verb


def test_a_changed_skeleton_is_only_for_review(boilerplate):
    repo = copy_at(boilerplate, "v1.10.0")
    write(boilerplate, {"template/core/AGENTS.md": "# __REPO__\n\nnew advice\n"})
    result = drift(boilerplate, str(repo))
    assert result.returncode == CLEAN
    assert rows(result) == {"AGENTS.md": "review"}


def test_a_new_skeleton_is_added_until_the_repo_has_its_own(boilerplate):
    repo = copy_at(boilerplate, "v1.10.0")
    write(boilerplate, {"template/core/.commitlintrc.yaml": "extends: [shared]\n"})
    assert rows(drift(boilerplate, str(repo))) == {".commitlintrc.yaml": "add"}
    write(repo, {".commitlintrc.yaml": "extends: [shared]\nrules: {}\n"})
    assert rows(drift(boilerplate, str(repo))) == {".commitlintrc.yaml": "review"}


def test_nothing_to_copy_at_the_current_release(boilerplate):
    result = drift(boilerplate, str(copy_at(boilerplate, "v1.10.0")))
    assert result.returncode == CLEAN
    assert "needs no file copied" in result.stdout


@pytest.mark.parametrize("comment", [" # v1.0.0", ""])
def test_a_commit_pin_is_its_release_and_not_drift(boilerplate, comment):
    repo = copy_at(boilerplate, "v1.0.0")
    pin(repo, git(boilerplate, "rev-parse", "v1.0.0") + comment)
    result = drift(boilerplate, str(repo))
    assert result.returncode == CLEAN, result.stdout + result.stderr
    assert "compared at v1.0.0" in result.stdout
    assert "note:" not in result.stdout


def test_a_moved_hook_rev_is_not_drift(boilerplate):
    hooks = "repos:\n  - repo: https://github.com/atdr/github-boilerplate\n    rev: {}\n"
    marked = hooks.format("v1.10.0 # x-release-please-version")
    release(boilerplate, "1.11.0", {"template/core/.pre-commit-config.yaml": marked})
    repo = copy_at(boilerplate, "v1.11.0")
    copied = repo / ".pre-commit-config.yaml"
    assert copied.read_text() == hooks.format("v1.11.0")
    copied.write_text(hooks.format("v1.12.0"))
    result = drift(boilerplate, str(repo))
    assert result.returncode == CLEAN, result.stdout
    copied.write_text(hooks.format("v1.11.0") + "# edited\n")
    assert drift(boilerplate, str(repo)).returncode == DRIFT


def test_a_commit_pin_wins_over_a_wrong_comment(boilerplate):
    repo = copy_at(boilerplate, "v1.0.0")
    pin(repo, git(boilerplate, "rev-parse", "v1.0.0") + " # v1.1.0")
    result = drift(boilerplate, str(repo))
    assert result.returncode == CLEAN
    assert "its comment says v1.1.0" in result.stdout


def test_mixed_pins_use_the_oldest_and_say_so(boilerplate):
    repo = copy_at(boilerplate, "v1.1.0")
    pin(repo, "v1.10.0")
    pin(repo, "v1.1.0", "other.yml")
    pin(repo, "main", "third.yml")
    result = drift(boilerplate, str(repo))
    assert result.returncode == CLEAN, result.stdout + result.stderr
    assert "compared at v1.1.0" in result.stdout
    assert "checks.yml@v1.10.0, other.yml@v1.1.0, third.yml@main" in result.stdout


def commit(root: Path, files: dict[str, str]) -> str:
    write(root, files)
    git(root, "add", "-A")
    git(root, "commit", "-qm", "between releases")
    return git(root, "rev-parse", "HEAD")


def test_commit_pins_of_one_version_use_the_one_the_others_contain(boilerplate):
    # Several, so that the first by SHA is hardly ever the oldest as well.
    settings = "template/core/settings.txt"
    pinned = [commit(boilerplate, {settings: f"change {n}\n"}) for n in range(8)]
    repo = copy_at(boilerplate, pinned[0])
    for n, sha in enumerate(reversed(pinned)):
        pin(repo, sha, f"caller-{n}.yml")
    pin(repo, pinned[-1])
    result = drift(boilerplate, str(repo))
    assert result.returncode == CLEAN, result.stdout + result.stderr
    assert f"compared at {pinned[0][:7]}" in result.stdout
    assert rows(result)["settings.txt"] == "copy"


def test_commit_pins_on_separate_branches_ask_which(boilerplate):
    one = commit(boilerplate, {"one.txt": "1\n"})
    git(boilerplate, "checkout", "-q", "-b", "side", "HEAD~1")
    two = commit(boilerplate, {"two.txt": "2\n"})
    repo = copy_at(boilerplate, "v1.10.0")
    pin(repo, one)
    pin(repo, two, "other.yml")
    result = drift(boilerplate, str(repo))
    assert result.returncode == FAILED
    assert one in result.stderr and two in result.stderr and "--at" in result.stderr
    assert drift(boilerplate, str(repo), "--at", "v1.10.0").returncode == CLEAN


@pytest.mark.parametrize(
    "url",
    [
        "git@github.com:example/widget.git",
        "ssh://git@github.com/example/widget",
        "ssh://git@ssh.github.com:443/example/widget.git",
    ],
)
def test_reads_the_owner_and_repo_from_any_form_of_remote(boilerplate, url):
    repo = copy_at(boilerplate, "v1.10.0")
    git(repo, "remote", "set-url", "origin", url)
    result = drift(boilerplate, str(repo))
    assert result.stdout.startswith("example/widget: "), result.stderr


def test_a_repo_following_main_is_compared_with_the_checkout(boilerplate):
    repo = copy_at(boilerplate, "v1.10.0")
    pin(repo, "main")
    result = drift(boilerplate, str(repo))
    assert result.returncode == CLEAN, result.stdout + result.stderr
    assert "No pin names a release (checks.yml@main)" in result.stdout


def test_a_commented_out_pin_is_no_pin(boilerplate):
    repo = copy_at(boilerplate, "v1.0.0")
    checks = repo / ".github" / "workflows" / "checks.yml"
    checks.write_text(checks.read_text().replace("    uses:", "    # uses:"))
    result = drift(boilerplate, str(repo))
    assert result.returncode == FAILED
    assert result.stdout == ""
    assert "--at" in result.stderr
    assert "compared at v1.0.0" in drift(boilerplate, str(repo), "--at", "v1.0.0").stdout


@pytest.mark.parametrize("ref", ["v9.9.9", "0" * 40])
def test_an_unknown_pin_says_how_to_fetch_it(boilerplate, ref):
    repo = copy_at(boilerplate, "v1.0.0")
    pin(repo, ref)
    result = drift(boilerplate, str(repo))
    assert result.returncode == FAILED
    assert result.stdout == ""
    assert f"{ref} (pinned in checks.yml) is not in" in result.stderr
    assert "fetch --tags" in result.stderr


def test_a_checkout_older_than_the_pin_does_not_guess_the_move(boilerplate):
    repo = copy_at(boilerplate, "v1.10.0")
    git(boilerplate, "checkout", "-q", "v1.0.0")
    result = drift(boilerplate, str(repo))
    assert result.returncode == CLEAN
    assert "does not contain v1.10.0" in result.stdout
    assert rows(result) == {}


@pytest.mark.parametrize(
    ("overlay", "uses"),
    [
        ("node", "atdr/github-boilerplate/.github/workflows/node-ci.yml@v1.0.0"),
        ("python", "atdr/github-boilerplate/.github/workflows/python-ci.yml@v1.0.0"),
        ("node", "atdr/github-boilerplate/.github/workflows/reusable-node-ci.yml@v1.0.0"),
        ("python", "atdr/github-boilerplate/.github/workflows/reusable-python-ci.yml@v1.0.0"),
        ("tex", "atdr/latex-build/.github/workflows/build.yml@v1"),
    ],
)
def test_works_out_the_overlay(boilerplate, overlay, uses):
    repo = copy_at(boilerplate, "v1.0.0", overlay)
    write(repo, {".github/workflows/ci.yml": f"jobs:\n  build:\n    uses: {uses}\n"})
    result = drift(boilerplate, str(repo))
    assert result.returncode == CLEAN, result.stdout + result.stderr
    assert f"{overlay} template" in result.stdout


def test_asks_for_the_overlay_when_two_fit(boilerplate):
    repo = copy_at(boilerplate, "v1.0.0")
    pin(repo, "v1.0.0", "node.yml", "node-ci.yml")
    pin(repo, "v1.0.0", "python.yml", "python-ci.yml")
    result = drift(boilerplate, str(repo))
    assert result.returncode == FAILED
    assert "(node python); choose one with --overlay" in result.stderr
    assert "core template" in drift(boilerplate, str(repo), "--overlay", "core").stdout


def test_a_directory_without_a_github_remote_is_a_failure(boilerplate):
    repo = copy_at(boilerplate, "v1.0.0")
    git(repo, "remote", "remove", "origin")
    result = drift(boilerplate, str(repo))
    assert result.returncode == FAILED
    assert "no GitHub origin remote" in result.stderr


def test_a_failed_render_is_a_failure(boilerplate):
    repo = copy_at(boilerplate, "v1.0.0")
    # Status 1, which must not come out as drift.
    (boilerplate / "scripts" / "apply.sh").write_text("echo broken >&2\nexit 1\n")
    result = drift(boilerplate, str(repo))
    assert result.returncode == FAILED
    assert result.stdout == ""
    assert "broken" in result.stderr


@pytest.fixture
def github(boilerplate, tmp_path, monkeypatch):
    """GitHub, as a gh that knows one repo and a URL that leads to it."""
    repo = copy_at(boilerplate, "v1.0.0")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "first")
    config = tmp_path / "gitconfig"
    config.write_text(
        f'{GIT_USER}[url "file://{repo}"]\n\tinsteadOf = https://github.com/example/widget.git\n'
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    gh = tmp_path / "bin" / "gh"
    write(
        tmp_path,
        {
            "bin/gh": '#!/bin/sh\n[ "$1 $2" = "api repos/example/old-name" ] || exit 1\n'
            "echo example/widget\n"
        },
    )
    gh.chmod(0o755)
    monkeypatch.setenv("PATH", f"{gh.parent}{os.pathsep}{os.environ['PATH']}")
    temporary = tmp_path / "tmp"
    temporary.mkdir()
    monkeypatch.setenv("TMPDIR", str(temporary))
    return repo


def test_clones_a_github_repo_under_its_current_name(boilerplate, github, tmp_path):
    result = drift(boilerplate, "example/old-name")
    assert result.returncode == CLEAN, result.stdout + result.stderr
    assert "example/widget: core template" in result.stdout
    assert list((tmp_path / "tmp").iterdir()) == []


def test_an_unreadable_github_repo_is_a_failure(boilerplate, github):
    result = drift(boilerplate, "example/unknown")
    assert result.returncode == FAILED
    assert "could not read example/unknown" in result.stderr


def test_a_failed_clone_is_a_failure(boilerplate, github):
    shutil.rmtree(github / ".git")
    result = drift(boilerplate, "example/old-name")
    assert result.returncode == FAILED
    assert "could not clone example/widget" in result.stderr


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["not-a-directory"],
        ["example/widget", "example/other"],
        ["example/widget", "--overlay"],
        ["example/widget", "--overlay", "ruby"],
        ["example/widget", "--at", ""],
        ["example/widget", "--force"],
    ],
)
def test_bad_arguments_print_usage(args):
    result = drift(ROOT, *args)
    assert result.returncode == USAGE
    assert "usage:" in result.stderr


def test_skips_the_same_skeletons_as_apply():
    listed = [
        re.findall(r'skeletons="([^"]+)"', (ROOT / "scripts" / name).read_text())
        for name in ("apply.sh", "template-drift.sh")
    ]
    assert len(listed[0]) == 1
    assert listed[0] == listed[1]
