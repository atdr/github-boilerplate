"""The rules check-conventions.py gained in 2.0.0, each on the smallest repo
that shows it. What the template must pass is in test_boilerplate.py."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

spec = importlib.util.spec_from_file_location(
    "check_conventions", ROOT / "scripts" / "check-conventions.py"
)
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)


def write(root: Path, path: str, text: str) -> None:
    (root / path).parent.mkdir(parents=True, exist_ok=True)
    (root / path).write_text(text)


def found(root: Path, rule: str) -> list[str]:
    """What the checker says under one rule, each as `file: message`."""
    return [f"{path}: {message}" for path, id, message in checker.run(root) if id == rule]


# --- yaml ---------------------------------------------------------------------

YAML_FILES = [
    ".github/workflows/bad.yml",
    ".github/dependabot.yml",
    ".pre-commit-config.yaml",
    "codecov.yml",
]


@pytest.mark.parametrize("path", YAML_FILES)
@pytest.mark.parametrize(
    "text, problem",
    [
        ("a: [1\n", "not readable as YAML"),
        ("a: 2026-13-45\n", "not readable as YAML"),
        ("- a\n", "must be a mapping, found a list"),
        ("just text\n", "must be a mapping, found a str"),
    ],
)
def test_reports_a_file_it_cannot_read_and_still_checks_the_others(tmp_path, path, text, problem):
    write(tmp_path, path, text)
    # Sorts after bad.yml, so a crash or an early return would hide it.
    write(tmp_path, ".github/workflows/later.yml", "name: Wrong\non: push\njobs: {}\n")
    (finding,) = found(tmp_path, "yaml")
    assert finding.startswith(f"{path}: ") and problem in finding
    assert len(found(tmp_path, "workflow-name")) == 1


@pytest.mark.parametrize("path", YAML_FILES)
def test_an_empty_file_is_readable(tmp_path, path):
    write(tmp_path, path, "# nothing yet\n")
    assert found(tmp_path, "yaml") == []


def test_an_unreadable_file_can_be_exempt(tmp_path):
    write(tmp_path, "codecov.yml", "a: [1\n")
    write(
        tmp_path, checker.EXEMPT_FILE, "- {path: codecov.yml, reason: generated, rules: [yaml]}\n"
    )
    assert found(tmp_path, "yaml") == []


WRONG = ["text", "3", "[1, [2], {a: 1}, null]", "{a: 1, b: [1], c: {d: null}}", "null"]


@pytest.mark.parametrize("wrong", WRONG)
@pytest.mark.parametrize(
    "path, text",
    [
        (".github/workflows/w.yml", "on: WRONG"),
        (".github/workflows/w.yml", "on: {push: WRONG}"),
        (".github/workflows/w.yml", "on: pull_request_target\npermissions: WRONG"),
        (".github/workflows/w.yml", "on: pull_request_target\nenv: WRONG\njobs: WRONG"),
        (".github/workflows/w.yml", "on: pull_request_target\njobs: {a: WRONG}"),
        (
            ".github/workflows/w.yml",
            "on: pull_request_target\npermissions: write-all\n"
            "jobs: {a: {uses: WRONG, with: WRONG, env: WRONG, concurrency: WRONG, steps: WRONG}}",
        ),
        (
            ".github/workflows/w.yml",
            "on: pull_request_target\npermissions: write-all\n"
            "jobs: {a: {steps: [{uses: actions/checkout@v7, with: WRONG, env: WRONG}, "
            "{run: WRONG, env: WRONG}, {uses: WRONG}]}}",
        ),
        (".github/workflows/w.yml", "jobs: {a: {name: w gate, needs: WRONG}, b: WRONG, c: {}}"),
        (".github/workflows/w.yml", "jobs: {a: {name: w gate}, b: {needs: WRONG}}"),
        (".github/workflows/w.yml", "jobs: {a: {uses: ./conventional.yml, with: WRONG}}"),
        (".github/dependabot.yml", "updates: WRONG"),
        (
            ".github/dependabot.yml",
            "updates: [{package-ecosystem: WRONG, directory: WRONG, directories: WRONG, "
            "groups: WRONG, cooldown: WRONG, commit-message: WRONG}]",
        ),
        (
            ".github/dependabot.yml",
            "updates: [{groups: {a: WRONG}, cooldown: {default-days: WRONG}}]",
        ),
        (".pre-commit-config.yaml", "repos: WRONG"),
        (".pre-commit-config.yaml", "repos: [{hooks: WRONG}]"),
        (
            ".pre-commit-config.yaml",
            "repos: [{hooks: [{id: conventional-pre-commit, args: WRONG}]}]",
        ),
        ("codecov.yml", "coverage: WRONG"),
        ("codecov.yml", "coverage: {status: WRONG}"),
        ("codecov.yml", "coverage: {status: {project: WRONG, patch: {default: WRONG}}}"),
    ],
)
def test_a_wrong_type_never_crashes_the_checker(tmp_path, path, text, wrong):
    write(tmp_path, "uv.lock", "")
    write(tmp_path, path, text.replace("WRONG", wrong) + "\n")
    checker.run(tmp_path)
