"""configure.sh creates, updates and checks the release tag ruleset.

Run against a fake gh that keeps the repo's rulesets in a JSON file, so an
--apply is visible to the --diff that follows it.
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
TAGS = json.loads((SETTINGS / "ruleset-tags.json").read_text())

# A repo with no workflows, no .github/admin-bypass and no classic protection,
# whose merge and Actions settings match settings/. Its visibility and
# rulesets live in $FAKE/state.json; every call is logged.
FAKE_GH = r"""#!{python}
import json, os, subprocess, sys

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
rulesets = state["rulesets"]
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
rest, _, query = (rest or "").partition("?")
rest = rest if endpoint.startswith(base) else None
parts = rest.strip("/").split("/") if rest else []
if method == "GET" and rest == "":
    repo = json.load(open({repository!r}))
    repo.update(visibility=state["visibility"], default_branch="main", allow_auto_merge=False)
    out(repo)
elif method == "GET" and rest == "/actions/permissions/workflow":
    out(json.load(open({workflow!r})))
elif parts[:1] == ["rulesets"]:
    if os.path.exists(os.path.join(fake, "rulesets-fail")):
        sys.stderr.write("gh: Server Error (HTTP 500)\n")
        sys.exit(1)
    if len(parts) == 1 and method == "GET":
        # GitHub lists inherited organization rulesets too, unless asked not to.
        parents = [] if query == "includes_parents=false" else state.get("parents", [])
        out([{{"id": r["id"], "name": r["name"]}} for r in rulesets + parents])
    elif len(parts) == 1 and method == "POST":
        new = body()
        new["id"] = max([r["id"] for r in rulesets] + [0]) + 1
        rulesets.append(new)
        save()
    elif len(parts) == 2:
        match = [r for r in rulesets if str(r["id"]) == parts[1]]
        if not match:
            not_found()
        if method == "GET":
            out(match[0])
        elif method == "PUT":
            match[0].clear()
            match[0].update(body(), id=int(parts[1]))
            save()
        else:
            sys.exit(99)
    else:
        sys.exit(99)
elif rest == "/actions/policies" and method == "GET":
    # The auto-merge policy is already there and matches, so it stays out of
    # what these tests check.
    out({{"total_count": 1, "policies": [{{"id": 1, "name": json.load(open({policy!r}))["name"]}}]}})
elif rest == "/actions/policies/1" and method == "GET":
    out(dict(json.load(open({policy!r})), id=1))
elif rest == "/actions/policies/1" and method == "PUT":
    pass
elif method == "GET":
    not_found()
"""


def live(**changes) -> dict:
    """The tracked ruleset as GitHub returns it, with the given keys changed."""
    ruleset = json.loads(json.dumps(TAGS))
    ruleset.update(id=7, source="example/repo", **changes)
    return ruleset


@pytest.fixture
def fake(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text(
        FAKE_GH.format(
            python=sys.executable,
            repository=str(SETTINGS / "repository.json"),
            policy=str(SETTINGS / "actions-policy-auto-merge.json"),
            workflow=str(SETTINGS / "actions-workflow.json"),
        )
    )
    gh.chmod(0o755)
    (tmp_path / "calls").touch()
    return tmp_path


def configure(
    fake: Path, rulesets: list | None, *args: str, visibility: str = "public", parents: list = ()
):
    if rulesets is not None:
        state = {"visibility": visibility, "rulesets": rulesets, "parents": list(parents)}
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


def tag_rulesets(fake: Path) -> list[dict]:
    state = json.loads((fake / "state.json").read_text())
    return [r for r in state["rulesets"] if r["name"] == "release tags"]


def test_tracked_ruleset_guards_only_release_tags():
    assert TAGS["target"] == "tag"
    assert TAGS["conditions"]["ref_name"] == {"include": ["refs/tags/v*.*.*"], "exclude": []}
    assert sorted(r["type"] for r in TAGS["rules"]) == ["deletion", "non_fast_forward", "update"]
    assert TAGS["bypass_actors"] == []


def test_apply_creates_it_when_missing_then_diff_is_clean(fake):
    result, calls = configure(fake, [], "--diff")
    assert result.returncode == 1, result.stdout + result.stderr
    assert "  ruleset release tags: missing -> refs/tags/v*.*.*\n" in result.stdout
    result, calls = configure(fake, [], "--apply")
    assert result.returncode == 0, result.stderr
    assert (
        f"api -X POST repos/example/repo/rulesets --silent --input {SETTINGS / 'ruleset-tags.json'}"
        in calls
    )
    created = tag_rulesets(fake)
    assert len(created) == 1
    assert created[0]["rules"] == TAGS["rules"]
    result, _ = configure(fake, None, "--diff")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "matches settings/" in result.stdout


def test_apply_updates_the_one_it_finds_by_name(fake):
    main = {"id": 3, "name": "main", "target": "branch", "rules": []}
    drifted = live(rules=[{"type": "deletion"}])
    result, calls = configure(fake, [main, drifted], "--apply")
    assert result.returncode == 0, result.stderr
    assert (
        f"api -X PUT repos/example/repo/rulesets/7 --silent --input {SETTINGS / 'ruleset-tags.json'}"
        in calls
    )
    # The main ruleset is updated in place too, but never with the tag file.
    assert not any(
        c.startswith("api -X PUT repos/example/repo/rulesets/3") and "ruleset-tags" in c
        for c in calls
    )
    assert not any(
        c.startswith("api -X POST repos/example/repo/rulesets") and "ruleset-tags" in c
        for c in calls
    )
    updated = tag_rulesets(fake)
    assert len(updated) == 1 and updated[0]["id"] == 7
    assert updated[0]["rules"] == TAGS["rules"]


def test_diff_is_clean_when_it_matches(fake):
    # GitHub adds keys of its own, and may list the rules in another order.
    ruleset = live(rules=list(reversed(TAGS["rules"])), created_at="2026-01-01T00:00:00Z")
    result, _ = configure(fake, [ruleset], "--diff")
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize(
    ("changes", "line"),
    [
        (
            {"rules": [{"type": "deletion"}, {"type": "non_fast_forward"}]},
            'rules: ["deletion","non_fast_forward"] -> ["deletion","non_fast_forward","update"]',
        ),
        (
            {"conditions": {"ref_name": {"include": ["refs/tags/v*"], "exclude": []}}},
            'include: ["refs/tags/v*"] -> ["refs/tags/v*.*.*"]',
        ),
        ({"enforcement": "evaluate"}, 'enforcement: "evaluate" -> "active"'),
        (
            {
                "bypass_actors": [
                    {"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"}
                ]
            },
            'bypass_actors: [{"actor_id":5,"actor_type":"RepositoryRole","bypass_mode":"always"}] -> []',
        ),
    ],
)
def test_diff_reports_drift(fake, changes, line):
    result, _ = configure(fake, [live(**changes)], "--diff")
    assert result.returncode == 1, result.stdout + result.stderr
    assert f"  ruleset release tags {line}\n" in result.stdout


def test_diff_does_not_read_absent_bypass_actors_as_none(fake):
    # GitHub omits the field for a caller who can't edit the ruleset.
    ruleset = live()
    del ruleset["bypass_actors"]
    result, _ = configure(fake, [ruleset], "--diff")
    assert result.returncode == 1, result.stdout + result.stderr
    assert (
        '  ruleset release tags bypass_actors: "unreadable without admin access" -> []\n'
        in result.stdout
    )


def test_dry_run_says_what_it_would_run_and_changes_nothing(fake):
    result, calls = configure(fake, [])
    assert result.returncode == 0, result.stderr
    assert (
        f"would run: gh api -X POST repos/example/repo/rulesets --silent --input {SETTINGS / 'ruleset-tags.json'}"
    ) in result.stdout
    assert not any(c.startswith("api -X") for c in calls)
    assert tag_rulesets(fake) == []


def test_a_failed_read_is_not_a_missing_ruleset(fake):
    (fake / "rulesets-fail").touch()
    result, _ = configure(fake, [], "--diff")
    assert result.returncode != 0
    assert "missing" not in result.stdout


def test_admin_bypass_does_not_reach_the_tag_ruleset(fake):
    # The fake has no .github/admin-bypass, so stand one in by answering it.
    script = (fake / "bin/gh").read_text()
    (fake / "bin/gh").write_text(
        script.replace(
            'elif method == "GET":\n    not_found()',
            'elif rest == "/contents/.github/admin-bypass":\n    out({})\nelif method == "GET":\n    not_found()',
        )
    )
    result, _ = configure(fake, [], "--apply")
    assert result.returncode == 0, result.stderr
    assert "admins may bypass the ruleset" in result.stdout
    assert tag_rulesets(fake)[0]["bypass_actors"] == []


def test_private_repo_gets_none(fake):
    result, calls = configure(fake, [], "--apply", visibility="private")
    assert result.returncode == 0, result.stderr
    assert not any("rulesets" in c for c in calls)
    result, calls = configure(fake, [], "--diff", visibility="private")
    assert result.returncode == 0, result.stdout + result.stderr
    assert not any("rulesets" in c for c in calls)


def test_an_inherited_ruleset_of_the_same_name_is_left_alone(fake):
    org = {"id": 900, "name": "release tags"}
    result, calls = configure(fake, [], "--apply", parents=[org])
    assert result.returncode == 0, result.stderr
    assert not any("rulesets/900" in c for c in calls)
    assert (
        f"api -X POST repos/example/repo/rulesets --silent --input {SETTINGS / 'ruleset-tags.json'}"
        in calls
    )
    assert len(tag_rulesets(fake)) == 1

    result, calls = configure(fake, [live()], "--diff", parents=[org])
    assert result.returncode == 0, result.stderr
    assert "release tags" not in result.stdout
