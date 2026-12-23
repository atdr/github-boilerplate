"""configure.sh --diff compares the main ruleset and the security features.

Run against the fake gh in fake_gh.py, on a repo in step with settings/ but for
what each test changes. test_configure_end_to_end.py covers an --apply followed
by a clean --diff for each shape of repo.
"""

from __future__ import annotations

import copy

import pytest
from fake_gh import BASE, SLUG, FakeRepo, template_files

GATES = ("pull-request", "checks", "ci")
ADMIN = {"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"}
CODEQL = """on: push
jobs:
  analyze:
    runs-on: ubuntu-latest
    steps:
      - uses: github/codeql-action/analyze@v4
"""


@pytest.fixture
def fake(tmp_path):
    return FakeRepo(
        tmp_path, files=template_files("core", "node"), gates=GATES, release_please=True
    )


@pytest.fixture
def bare(tmp_path):
    """A repo with no workflows, so no gates and fewer reads."""
    return FakeRepo(tmp_path)


def main_ruleset(repo: FakeRepo) -> dict:
    return next(r for r in repo.state["rulesets"] if r["name"] == "main")


def parameters(repo: FakeRepo, rule_type: str) -> dict:
    return next(r for r in main_ruleset(repo)["rules"] if r["type"] == rule_type)["parameters"]


def reported(repo: FakeRepo) -> list[str]:
    """The drift --diff prints, [] where it says the repo matches."""
    result = repo.configure("--diff")
    assert repo.writes == []
    lines = [line for line in result.stdout.splitlines() if not line.startswith("note: ")]
    if lines[:1] == [f"{SLUG} differs from settings/ (live -> tracked):"]:
        assert result.returncode == 1, result.stderr
        assert len(lines) > 1
        return lines[1:]
    assert result.returncode == 0, result.stdout + result.stderr
    assert "matches settings/" in lines[0] and len(lines) == 1
    return []


def with_environments(repo: FakeRepo) -> FakeRepo:
    for name in ("npm-release", "npm-prerelease"):
        repo.state["environments"][name] = {
            "policy": {"protected_branches": False, "custom_branch_policies": True},
            "branches": [{"id": 1, "name": "main", "type": "branch"}],
        }
    return repo


def test_a_removed_gate_is_named(fake):
    with_environments(fake)
    checks = parameters(fake, "required_status_checks")["required_status_checks"]
    checks[:] = [c for c in checks if c["context"] != "ci gate"]
    assert reported(fake) == ["  ruleset main required check ci gate: missing -> required"]


def test_each_difference_in_required_checks_is_named(fake):
    with_environments(fake)
    checks = parameters(fake, "required_status_checks")["required_status_checks"]
    by_name = {c["context"]: c for c in checks}
    by_name["checks gate"]["integration_id"] = 42
    del by_name["ci gate"]["integration_id"]
    checks.append({"context": "build"})
    assert reported(fake) == [
        "  ruleset main required check build: required -> not required",
        "  ruleset main required check checks gate: from app 42 -> from app 15368",
        "  ruleset main required check ci gate: from any app -> from app 15368",
    ]
    # The whole rule gone still names each gate.
    ruleset = main_ruleset(fake)
    ruleset["rules"] = [r for r in ruleset["rules"] if r["type"] != "required_status_checks"]
    assert reported(fake) == [
        "  ruleset main rule required_status_checks: missing -> present",
        "  ruleset main required check checks gate: missing -> required",
        "  ruleset main required check ci gate: missing -> required",
        "  ruleset main required check pull-request gate: missing -> required",
    ]


def test_order_and_what_github_adds_do_not_count(fake):
    with_environments(fake)
    fake.state["files"][".github/admin-bypass"] = ""
    ruleset = main_ruleset(fake)
    ruleset["bypass_actors"] = [{"bypass_mode": "always", "added_later": 1, **ADMIN}]
    ruleset["rules"].reverse()
    parameters(fake, "required_status_checks")["required_status_checks"].reverse()
    parameters(fake, "pull_request").update(added_later=True, required_reviewers=["x"])
    assert reported(fake) == []
    # Where a list does differ, both sides print sorted.
    ruleset = main_ruleset(fake)
    parameters(fake, "pull_request")["allowed_merge_methods"] = ["squash", "merge"]
    ruleset["conditions"]["ref_name"]["include"] = ["refs/heads/z", "refs/heads/a"]
    assert reported(fake) == [
        '  ruleset main include: ["refs/heads/a","refs/heads/z"] -> ["~DEFAULT_BRANCH"]',
        '  ruleset main pull_request allowed_merge_methods: ["merge","squash"] -> ["squash"]',
    ]


def test_each_part_of_the_main_ruleset_is_compared(bare):
    ruleset = main_ruleset(bare)
    in_step = copy.deepcopy(ruleset)
    ruleset.update(target="tag", enforcement="disabled", bypass_actors=[ADMIN])
    ruleset["conditions"]["ref_name"]["exclude"] = ["refs/heads/x"]
    ruleset["rules"] = [r for r in ruleset["rules"] if r["type"] != "deletion"]
    ruleset["rules"].append({"type": "required_signatures"})
    del parameters(bare, "pull_request")["require_code_owner_review"]
    parameters(bare, "pull_request")["required_review_thread_resolution"] = False
    assert reported(bare) == [
        '  ruleset main target: "tag" -> "branch"',
        '  ruleset main enforcement: "disabled" -> "active"',
        '  ruleset main exclude: ["refs/heads/x"] -> []',
        '  ruleset main bypass_actors: [{"actor_id":5,"actor_type":"RepositoryRole",'
        '"bypass_mode":"always"}] -> []',
        "  ruleset main rule deletion: missing -> present",
        "  ruleset main rule required_signatures: present -> none",
        "  ruleset main pull_request require_code_owner_review: null -> false",
        "  ruleset main pull_request required_review_thread_resolution: false -> true",
    ]
    # GitHub leaves the actors out for a caller who can't edit the ruleset.
    ruleset = main_ruleset(bare)
    ruleset.clear()
    ruleset.update(in_step)
    del ruleset["bypass_actors"]
    assert reported(bare) == [
        '  ruleset main bypass_actors: "unreadable without admin access" -> []'
    ]


def test_what_the_repo_commits_decides_what_is_tracked(bare):
    # In step without these files, so each now makes the live ruleset differ.
    bare.state["files"].update(
        {
            ".github/admin-bypass": "",
            ".github/workflows/copilot-auto-merge.yml": "on: push\njobs: {}\n",
        }
    )
    assert reported(bare) == [
        '  ruleset main bypass_actors: [] -> [{"actor_id":5,"actor_type":"RepositoryRole",'
        '"bypass_mode":"always"}]',
        "  ruleset main rule copilot_code_review: missing -> present",
    ]


def test_a_missing_ruleset_and_others_of_the_same_name(fake):
    with_environments(fake)
    ruleset = main_ruleset(fake)
    # An organization's is not the repo's own.
    fake.state["parent_rulesets"] = [{**ruleset, "id": 900}]
    assert reported(fake) == []
    fake.state["rulesets"].append({**copy.deepcopy(ruleset), "id": 8, "enforcement": "disabled"})
    assert reported(fake) == ["  ruleset main: 2 rulesets of that name -> 1"]
    fake.state["rulesets"] = [r for r in fake.state["rulesets"] if r["name"] != "main"]
    assert reported(fake) == [
        "  ruleset main: missing -> requires: pull-request gate, checks gate, ci gate"
    ]
    assert not any("rulesets/900" in call for call in fake.calls)


NO_CODEQL_SEEN = (
    "  codeql default setup: not-configured (no CodeQL workflow found here; if one in another"
    " repo scans this one, --apply would stop it) -> configured"
)


def test_each_security_feature_switched_off_is_named(bare):
    bare.state["security"].update(
        vulnerability_alerts=False,
        private_vulnerability_reporting=False,
        code_scanning="not-configured",
    )
    analysis = bare.state["repository"]["security_and_analysis"]
    analysis["secret_scanning"] = {"status": "disabled"}
    # A part GitHub leaves out is not one that is off.
    del analysis["secret_scanning_push_protection"]
    assert reported(bare) == [
        "  dependabot alerts: disabled -> enabled",
        "  dependabot security updates: disabled -> enabled",
        "  secret_scanning: disabled -> enabled",
        "  secret_scanning_push_protection: unreadable without admin access -> enabled",
        "  private vulnerability reporting: disabled -> enabled",
        NO_CODEQL_SEEN,
    ]


def test_states_between_on_and_off_are_named(bare):
    bare.state["security"].update(security_updates_paused=True, code_scanning="not-configured")
    bare.state["files"][".github/workflows/codeql.yml"] = CODEQL
    assert reported(bare) == [
        "  dependabot security updates: paused by Dependabot until someone merges or closes one"
        " of its PRs -> enabled",
        "  codeql default setup: not-configured, and --apply would disable the repo's own CodeQL"
        " workflow (.github/workflows/codeql.yml) -> configured",
    ]
    # Uploading another tool's results is not CodeQL, and an unknown state is
    # reported as it reads.
    bare.state["files"][".github/workflows/codeql.yml"] = CODEQL.replace(
        "analyze@", "upload-sarif@"
    )
    bare.state["security"].update(security_updates_paused=False)
    assert reported(bare) == [NO_CODEQL_SEEN]
    bare.state["security"]["code_scanning"] = "updating"
    assert reported(bare) == ["  codeql default setup: updating -> configured"]


@pytest.mark.parametrize(
    ("endpoint", "status", "message"),
    [
        # Without admin access alerts answer 404 too, but not that they are off.
        ("vulnerability-alerts", 404, "Dependabot alerts (it needs admin access"),
        ("automated-security-fixes", 500, "Dependabot security updates (it needs admin access"),
        ("private-vulnerability-reporting", 404, "private vulnerability reporting (it needs"),
        ("code-scanning/default-setup", 403, "CodeQL default setup (it needs admin access"),
        ("rulesets", 500, "HTTP 500"),
        ("rulesets/1", 404, "HTTP 404"),
    ],
)
def test_a_failed_read_aborts(bare, endpoint, status, message):
    bare.fail("GET", endpoint, status)
    result = bare.configure("--diff")
    assert result.returncode != 0
    assert message in result.stderr and f"HTTP {status}" in result.stderr
    # Neither a verdict nor a line of drift.
    assert result.stdout == ""
    # It stopped there, rather than at a later read that fails the same way.
    reads = [entry["endpoint"].partition("?")[0] for entry in bare.log]
    assert reads[-1] == f"{BASE}/{endpoint}" and reads.count(reads[-1]) == 1


def test_a_private_repo_reads_only_the_dependabot_features(tmp_path):
    repo = FakeRepo(tmp_path, visibility="private")
    repo.state["security"]["automated_security_fixes"] = False
    assert reported(repo) == ["  dependabot security updates: disabled -> enabled"]
    public_only = ("rulesets", "private-vulnerability-reporting", "code-scanning")
    assert not any(part in call for call in repo.calls for part in public_only)
