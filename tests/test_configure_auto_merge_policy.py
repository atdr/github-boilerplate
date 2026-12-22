"""configure.sh creates, updates and checks the auto-merge Actions policy.

GitHub blocks pull_request_target in public repos unless an Actions policy
allows it, so a public repo whose auto-merge.yml runs on that event needs the
policy in settings/actions-policy-auto-merge.json. Run against a fake gh that
keeps the repo's policies in a JSON file, so an --apply is visible to the
--diff that follows it.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SETTINGS = ROOT / "settings"
POLICY = json.loads((SETTINGS / "actions-policy-auto-merge.json").read_text())
TEMPLATE_AUTO_MERGE = (ROOT / "template/core/.github/workflows/auto-merge.yml").read_text()

# A repo with no gate, no .github/admin-bypass, no classic protection and a
# release tag ruleset that matches, whose merge and Actions settings match
# settings/. Its visibility, auto-merge.yml and policies live in
# $FAKE/state.json; every call is logged. Writes other than to the policies
# succeed and change nothing.
FAKE_GH = r"""#!{python}
import base64, json, os, subprocess, sys

fake = os.environ["FAKE"]
args = sys.argv[2:]
with open(os.path.join(fake, "calls"), "a") as log:
    log.write(" ".join(sys.argv[1:]) + "\n")
method, jq, endpoint, body_from = "GET", None, None, None
i = 0
while i < len(args):
    a = args[i]
    if a == "-X":
        method = args[i + 1]; i += 1
    elif a == "--jq":
        jq = args[i + 1]; i += 1
    elif a in ("--input", "-f", "-F"):
        if a == "--input":
            body_from = args[i + 1]
        i += 1
    elif not a.startswith("-") and endpoint is None:
        endpoint = a
    i += 1
state_path = os.path.join(fake, "state.json")
state = json.load(open(state_path))
policies = state["policies"]
base = "repos/example/repo"

def not_found():
    print('{{"message":"Not Found","status":"404"}}')
    sys.stderr.write("gh: Not Found (HTTP 404)\n")
    sys.exit(1)

def body():
    return json.load(sys.stdin if body_from == "-" else open(body_from))

def save():
    json.dump(state, open(state_path, "w"))

def out(value):
    text = json.dumps(value)
    if jq is not None:
        text = subprocess.run(["jq", "-r", jq], input=text, text=True,
                              capture_output=True, check=True).stdout
        sys.stdout.write(text)
    else:
        print(text)

rest = endpoint[len(base):] if endpoint.startswith(base) else None
rest = (rest or "").partition("?")[0] if rest is not None else None
parts = rest.strip("/").split("/") if rest else []
workflow = state["auto_merge"]
if method == "GET" and rest == "":
    repo = json.load(open({repository!r}))
    repo.update(visibility=state["visibility"], default_branch="main", allow_auto_merge=False)
    out(repo)
elif method == "GET" and rest == "/contents/.github/workflows":
    if workflow is None:
        not_found()
    out([{{"path": ".github/workflows/auto-merge.yml"}}])
elif method == "GET" and rest == "/contents/.github/workflows/auto-merge.yml":
    out({{"content": base64.b64encode(workflow.encode()).decode()}})
elif method == "GET" and rest == "/actions/permissions/workflow":
    out(json.load(open({workflow_settings!r})))
elif method == "GET" and rest == "/rulesets":
    out([{{"id": 1, "name": "release tags"}}])
elif method == "GET" and rest == "/rulesets/1":
    out(dict(json.load(open({tags!r})), id=1))
elif parts[:2] == ["actions", "policies"]:
    if len(parts) == 2 and method == "GET":
        # The list leaves each policy's conditions and rules out.
        out({{"total_count": len(policies), "policies": [
            {{k: p[k] for k in ("id", "name", "enforcement")}} for p in policies]}})
    elif len(parts) == 2 and method == "POST":
        new = body()
        new["id"] = max([p["id"] for p in policies] + [0]) + 1
        policies.append(new)
        save()
    elif len(parts) == 3:
        match = [p for p in policies if str(p["id"]) == parts[2]]
        if not match:
            not_found()
        if method == "GET":
            out(match[0])
        elif method == "PUT":
            match[0].update(body())
            save()
        elif method == "DELETE":
            policies.remove(match[0])
            save()
        else:
            sys.exit(99)
    else:
        sys.exit(99)
elif method == "GET":
    not_found()
"""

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
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text(
        FAKE_GH.format(
            python=sys.executable,
            repository=str(SETTINGS / "repository.json"),
            workflow_settings=str(SETTINGS / "actions-workflow.json"),
            tags=str(SETTINGS / "ruleset-tags.json"),
        )
    )
    gh.chmod(0o755)
    (tmp_path / "calls").touch()
    return tmp_path


def configure(
    fake: Path,
    policies: list | None,
    *args: str,
    visibility: str = "public",
    auto_merge: str | None = TEMPLATE_AUTO_MERGE,
):
    if policies is not None:
        state = {"visibility": visibility, "auto_merge": auto_merge, "policies": policies}
        (fake / "state.json").write_text(json.dumps(state))
    (fake / "calls").write_text("")
    jq_dir = os.path.dirname(shutil.which("jq") or "/usr/bin/jq")
    result = subprocess.run(
        ["/bin/bash", str(ROOT / "scripts/configure.sh"), "example/repo", *args],
        env={"PATH": f"{fake / 'bin'}:{jq_dir}:/usr/bin:/bin", "FAKE": str(fake)},
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
    )
    return result, (fake / "calls").read_text().splitlines()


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
    state = json.loads((fake / "state.json").read_text())
    assert len(state["policies"]) == 1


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
    assert len(json.loads((fake / "state.json").read_text())["policies"]) == 2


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
    assert json.loads((fake / "state.json").read_text())["policies"] == [other]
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
