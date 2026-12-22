"""The trigger reading configure.sh uses to decide on the auto-merge policy."""

import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def triggers(workflow: str) -> list[str]:
    result = subprocess.run(
        ["awk", "-f", str(ROOT / "scripts/workflow-triggers.awk")],
        input=workflow,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.splitlines()


WORKFLOWS = sorted(
    path
    for pattern in (".github/workflows", "template/*/.github/workflows")
    for path in ROOT.glob(f"{pattern}/*.yml")
)


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: str(p.relative_to(ROOT)))
def test_real_workflows_are_readable(path):
    found = triggers(path.read_text())
    assert found
    assert not any(t.startswith("?") for t in found), found


def test_template_auto_merge_runs_on_pull_request_target_only():
    assert triggers((ROOT / "template/core/.github/workflows/auto-merge.yml").read_text()) == [
        "pull_request_target"
    ]


@pytest.mark.parametrize(
    ("workflow", "expected"),
    [
        ("on: push\n", ["push"]),
        ("'on': \"push\"  # trailing\n", ["push"]),
        ('on: [push, "pull_request"]\n', ["push", "pull_request"]),
        (
            "on:\n  - pull_request\n  - pull_request_target\n",
            ["pull_request", "pull_request_target"],
        ),
        # YAML allows a block list without indenting its items.
        (
            "on:\n- pull_request\n- pull_request_target\njobs: {}\n",
            ["pull_request", "pull_request_target"],
        ),
        (
            "on:\n  pull_request:\n    types: [opened]\n  pull_request_target: {}\n",
            ["pull_request", "pull_request_target"],
        ),
        ("on:\r\n  pull_request_target:\r\n", ["pull_request_target"]),
    ],
)
def test_forms(workflow, expected):
    assert triggers(workflow) == expected


def test_mentions_outside_on_never_count():
    workflow = (
        "name: pull_request\n"
        "# pull_request\n"
        "on:\n"
        "  pull_request_target:\n"
        "jobs:\n"
        "  pull_request:\n"
        "    steps:\n"
        "      - run: echo pull_request\n"
    )
    assert triggers(workflow) == ["pull_request_target"]


@pytest.mark.parametrize(
    "workflow",
    [
        "on: {pull_request: {}}\n",
        "on: [push,\n  pull_request]\n",
        "on: *events\n",
        "on:\n  pull_request: *filters\n",
        "on:\n    push:\n  pull_request:\n",
        "name: no events\n",
    ],
)
def test_unreadable_forms_say_so(workflow):
    assert any(t.startswith("?") for t in triggers(workflow))
