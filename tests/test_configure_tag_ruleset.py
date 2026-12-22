"""configure.sh creates, updates and checks the release tag ruleset.

Run against the fake gh in fake_gh.py, so an --apply is visible to the --diff
that follows it. The repo has no workflows, its other settings in step.
"""

from __future__ import annotations

import copy
import json

import pytest
from fake_gh import SETTINGS, FakeRepo

TAGS = json.loads((SETTINGS / "ruleset-tags.json").read_text())


def live(**changes) -> dict:
    """The tracked ruleset as GitHub returns it, with the given keys changed."""
    ruleset = json.loads(json.dumps(TAGS))
    ruleset.update(id=7, source="example/repo", **changes)
    return ruleset


@pytest.fixture
def fake(tmp_path):
    return FakeRepo(tmp_path)


def configure(
    fake: FakeRepo,
    rulesets: list | None,
    *args: str,
    visibility: str = "public",
    parents: list = (),
):
    if rulesets is not None:
        fake.state["repository"]["visibility"] = visibility
        # The fixture's main ruleset stays in step unless the test brings its own.
        if not any(r["name"] == "main" for r in rulesets):
            rulesets = [r for r in fake.state["rulesets"] if r["name"] == "main"] + rulesets
        fake.state["rulesets"] = copy.deepcopy(rulesets)
        fake.state["parent_rulesets"] = list(parents)
    return fake.configure(*args), fake.calls


def tag_rulesets(fake: FakeRepo) -> list[dict]:
    return [r for r in fake.state["rulesets"] if r["name"] == "release tags"]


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
    fake.fail("*", "rulesets*")
    result, _ = configure(fake, [], "--diff")
    assert result.returncode != 0
    assert "missing" not in result.stdout


def test_admin_bypass_does_not_reach_the_tag_ruleset(fake):
    fake.state["files"][".github/admin-bypass"] = ""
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
