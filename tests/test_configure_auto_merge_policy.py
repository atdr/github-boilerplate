"""configure.sh creates, updates and checks the auto-merge Actions policy.

GitHub blocks pull_request_target in public repos unless an Actions policy
allows it, so a public repo whose auto-merge.yml runs on that event needs the
policy in settings/actions-policy-auto-merge.json. Run against the fake gh in
fake_gh.py, so an --apply is visible to the --diff that follows it.
"""

from __future__ import annotations

import copy
import json

import pytest
from fake_gh import ROOT, SETTINGS, FakeRepo

POLICY = json.loads((SETTINGS / "actions-policy-auto-merge.json").read_text())
TEMPLATE_AUTO_MERGE = (ROOT / "template/core/.github/workflows/auto-merge.yml").read_text()

ON_PULL_REQUEST = (
    "name: auto-merge\n"
    "# Not pull_request_target: this copy runs the PR's own workflow.\n"
    "on:\n"
    "  pull_request:\n"
    "jobs:\n"
    "  merge:\n"
    "    name: pull_request_target is blocked here\n"
)
# Both events: the policy would still stop its pull_request runs.
ON_BOTH = "on: [pull_request, pull_request_target]\njobs: {}\n"
# Any event besides pull_request_target: the policy would block manual runs.
ON_DISPATCH = "on:\n- pull_request_target\n- workflow_dispatch\njobs: {}\n"


def live(policy_id: int = 4, **changes) -> dict:
    """The tracked policy as GitHub returns it, with the given keys changed."""
    policy = json.loads(json.dumps(POLICY))
    policy.update(id=policy_id, target="actions", source="example/repo", **changes)
    return policy


@pytest.fixture
def fake(tmp_path):
    return FakeRepo(tmp_path)


def configure(
    fake: FakeRepo,
    policies: list | None,
    *args: str,
    visibility: str = "public",
    auto_merge: str | None = TEMPLATE_AUTO_MERGE,
):
    if policies is not None:
        fake.state["repository"]["visibility"] = visibility
        fake.state["policies"] = copy.deepcopy(policies)
        if auto_merge is not None:
            fake.state["files"][".github/workflows/auto-merge.yml"] = auto_merge
    return fake.configure(*args), fake.calls


def policy_writes(calls: list[str]) -> list[str]:
    return [c for c in calls if "actions/policies" in c and " -X " in f" {c}"]


def test_diff_reports_a_missing_policy_and_apply_creates_it(fake):
    result, _ = configure(fake, [], "--diff")
    assert result.returncode == 1, result.stdout + result.stderr
    assert (
        f"  actions policy {POLICY['name']}: missing -> pull_request_target for .github/workflows/auto-merge.yml\n"
    ) in result.stdout
    result, calls = configure(fake, None, "--apply")
    assert result.returncode == 0, result.stderr
    assert policy_writes(calls) == [
        f"api -X POST repos/example/repo/actions/policies --silent --input {SETTINGS / 'actions-policy-auto-merge.json'}"
    ]
    result, _ = configure(fake, None, "--diff")
    assert result.returncode == 0, result.stdout
    assert len(fake.state["policies"]) == 1


def test_diff_is_clean_when_the_policy_matches(fake):
    # GitHub may list arrays in another order; that is not drift.
    result, _ = configure(
        fake,
        [
            live(
                conditions={
                    "workflow_path": {
                        "exclude": [],
                        "include": POLICY["conditions"]["workflow_path"]["include"],
                    }
                }
            )
        ],
        "--diff",
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "matches settings/" in result.stdout


@pytest.mark.parametrize(
    ("changes", "line"),
    [
        ({"enforcement": "evaluate"}, 'enforcement: "evaluate" -> "active"'),
        (
            {
                "conditions": {
                    "workflow_path": {"include": [".github/workflows/*.yml"], "exclude": []}
                }
            },
            'include: [".github/workflows/*.yml"] -> [".github/workflows/auto-merge.yml"]',
        ),
        (
            {
                "rules": [
                    {
                        "type": "restrict_action_events",
                        "parameters": {"allowed_events": ["pull_request"]},
                    }
                ]
            },
            "rules: ",
        ),
    ],
)
def test_diff_reports_drift_and_apply_updates_in_place(fake, changes, line):
    result, _ = configure(fake, [live(**changes)], "--diff")
    assert result.returncode == 1, result.stdout + result.stderr
    assert f"  actions policy {POLICY['name']} {line}" in result.stdout
    result, calls = configure(fake, None, "--apply")
    assert result.returncode == 0, result.stderr
    assert policy_writes(calls) == [
        f"api -X PUT repos/example/repo/actions/policies/4 --silent --input {SETTINGS / 'actions-policy-auto-merge.json'}"
    ]
    result, _ = configure(fake, None, "--diff")
    assert result.returncode == 0, result.stdout


def test_apply_never_adds_a_second_policy(fake):
    other = live(policy_id=2, name="something else")
    result, calls = configure(fake, [other, live()], "--apply")
    assert result.returncode == 0, result.stderr
    assert not any("-X POST" in c for c in policy_writes(calls))
    assert len(fake.state["policies"]) == 2


def test_dry_run_says_what_it_would_send_and_changes_nothing(fake):
    result, calls = configure(fake, [])
    assert result.returncode == 0, result.stderr
    assert (
        "would run: gh api -X POST repos/example/repo/actions/policies --silent --input "
        in result.stdout
    )
    assert not any(c.startswith("api -X") for c in calls)


def test_no_policy_in_a_private_repo(fake):
    # GitHub's default block applies to public repos only.
    for args in (("--diff",), ("--apply",)):
        result, calls = configure(fake, [], *args, visibility="private")
        assert result.returncode == 0, result.stdout + result.stderr
        assert not any("actions/policies" in c for c in calls)


@pytest.mark.parametrize(
    "auto_merge",
    [ON_PULL_REQUEST, ON_BOTH, ON_DISPATCH],
    ids=["pull_request", "both", "workflow_dispatch"],
)
def test_no_policy_where_auto_merge_runs_on_pull_request(fake, auto_merge):
    # A policy allowing only pull_request_target would stop this workflow.
    for args in (("--diff",), ("--apply",)):
        result, calls = configure(fake, [], *args, auto_merge=auto_merge)
        assert result.returncode == 0, result.stdout + result.stderr
        assert policy_writes(calls) == []


@pytest.mark.parametrize(
    "auto_merge",
    [ON_PULL_REQUEST, ON_BOTH, ON_DISPATCH],
    ids=["pull_request", "both", "workflow_dispatch"],
)
def test_apply_removes_a_policy_that_blocks_auto_merge(fake, auto_merge):
    # Sent before auto-merge.yml existed, then the repo added a pull_request one.
    other = live(policy_id=2, name="something else")
    result, _ = configure(fake, [other, live()], "--diff", auto_merge=auto_merge)
    assert result.returncode == 1, result.stdout + result.stderr
    assert f"  actions policy {POLICY['name']}: present -> removed" in result.stdout
    result, calls = configure(fake, None, "--apply")
    assert result.returncode == 0, result.stderr
    assert policy_writes(calls) == ["api -X DELETE repos/example/repo/actions/policies/4 --silent"]
    assert fake.state["policies"] == [other]
    result, _ = configure(fake, None, "--diff")
    assert result.returncode == 0, result.stdout


def test_stops_where_the_events_cannot_be_read(fake):
    result, calls = configure(fake, [], "--apply", auto_merge="on: {pull_request_target: {}}\n")
    assert result.returncode == 1
    assert "cannot tell which events .github/workflows/auto-merge.yml runs on" in result.stderr
    assert not any(c.startswith("api -X") for c in calls)


def test_public_repo_without_auto_merge_still_gets_the_policy(fake):
    # So it is there before the PR that adds auto-merge.yml merges.
    result, _ = configure(fake, [], "--diff", auto_merge=None)
    assert result.returncode == 1
    assert f"actions policy {POLICY['name']}: missing" in result.stdout
    result, calls = configure(fake, None, "--apply")
    assert result.returncode == 0, result.stdout + result.stderr
    assert any(
        c.startswith("api -X POST repos/example/repo/actions/policies")
        for c in policy_writes(calls)
    )
