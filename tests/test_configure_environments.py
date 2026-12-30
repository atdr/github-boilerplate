"""configure.sh checks and enforces the publishing environments' branch policy.

Run against the fake gh in fake_gh.py, so an --apply is visible to the --diff
that follows it. The repo is public with no gate, its other settings in step.
"""

from __future__ import annotations

import copy

import pytest
from fake_gh import FakeRepo

PUBLISH = ".github/workflows/publish.yml"
WORKFLOW = (
    "jobs:\n"
    "  release:\n"
    "    environment: npm-release\n"
    "  beta:\n"
    "    environment:\n"
    "      name: npm-prerelease\n"
    "  python:\n"
    "    environment: pypi-release\n"
    "  python-before-3:\n"
    "    environment: pypi\n"
)

RESTRICTED = {"protected_branches": False, "custom_branch_policies": True}


def main_only(*extra: dict) -> dict:
    return {"policy": RESTRICTED, "branches": [{"id": 1, "name": "main", "type": "branch"}, *extra]}


CLEAN = {
    "npm-release": main_only(),
    "pypi-release": main_only(),
    "pypi": main_only(),
    "npm-prerelease": {"policy": None, "branches": []},
}


@pytest.fixture
def fake(tmp_path):
    return FakeRepo(tmp_path, files={PUBLISH: WORKFLOW})


def configure(fake: FakeRepo, environments: dict, *args: str, keep: bool = False):
    if not keep:
        fake.state["environments"] = copy.deepcopy(environments)
    return fake.configure(*args), fake.calls


def test_diff_is_clean_when_each_environment_is_right(fake):
    result, _ = configure(fake, CLEAN, "--diff")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "matches settings/" in result.stdout


@pytest.mark.parametrize(
    ("name", "env", "line"),
    [
        ("npm-release", {"policy": None, "branches": []}, "npm-release: any branch -> branch:main"),
        (
            "npm-release",
            {
                "policy": {"protected_branches": True, "custom_branch_policies": False},
                "branches": [],
            },
            "npm-release: protected branches -> branch:main",
        ),
        ("npm-release", None, "npm-release: missing -> branch:main"),
        (
            "npm-release",
            main_only({"id": 7, "name": "feature/*", "type": "branch"}),
            "npm-release: branch:feature/*, branch:main -> branch:main",
        ),
        ("pypi", {"policy": RESTRICTED, "branches": []}, "pypi: no branch -> branch:main"),
        (
            "pypi",
            {"policy": RESTRICTED, "branches": [{"id": 1, "name": "main", "type": "tag"}]},
            "pypi: tag:main -> branch:main",
        ),
        ("pypi-release", None, "pypi-release: missing -> branch:main"),
        ("npm-prerelease", None, "npm-prerelease: missing -> any branch"),
    ],
)
def test_diff_reports_an_environment_that_drifted(fake, name, env, line):
    environments = dict(CLEAN)
    if env is None:
        del environments[name]
    else:
        environments[name] = env
    result, _ = configure(fake, environments, "--diff")
    assert result.returncode == 1, result.stdout + result.stderr
    assert f"  environment {line}\n" in result.stdout


def test_diff_leaves_npm_prerelease_open(fake):
    environments = dict(CLEAN)
    environments["npm-prerelease"] = main_only({"id": 5, "name": "beta/*", "type": "branch"})
    result, _ = configure(fake, environments, "--diff")
    assert result.returncode == 0, result.stdout


def test_apply_removes_each_extra_policy_then_diff_is_clean(fake):
    environments = dict(CLEAN)
    environments["npm-release"] = main_only(
        {"id": 7, "name": "feature/*", "type": "branch"},
        {"id": 8, "name": "v*", "type": "tag"},
    )
    result, calls = configure(fake, environments, "--apply")
    assert result.returncode == 0, result.stderr
    assert (
        "npm-release: removes branch policy branch:feature/* (only main may publish)"
        in result.stdout
    )
    assert "npm-release: removes branch policy tag:v* (only main may publish)" in result.stdout
    deletes = [c for c in calls if c.startswith("api -X DELETE")]
    assert deletes == [
        f"api -X DELETE repos/example/repo/environments/npm-release/deployment-branch-policies/{i} --silent"
        for i in (7, 8)
    ]
    assert not any("-X POST" in c and "deployment-branch-policies" in c for c in calls)
    result, _ = configure(fake, {}, "--diff", keep=True)
    assert result.returncode == 0, result.stdout


def test_apply_restricts_an_open_environment_then_diff_is_clean(fake):
    environments = dict(CLEAN)
    environments["pypi"] = {"policy": None, "branches": []}
    result, _ = configure(fake, environments, "--apply")
    assert result.returncode == 0, result.stderr
    result, _ = configure(fake, {}, "--diff", keep=True)
    assert result.returncode == 0, result.stdout


def test_dry_run_says_what_it_would_remove_and_changes_nothing(fake):
    environments = dict(CLEAN)
    environments["npm-release"] = main_only({"id": 7, "name": "feature/*", "type": "branch"})
    result, calls = configure(fake, environments)
    assert result.returncode == 0, result.stderr
    assert (
        "npm-release: would remove branch policy branch:feature/* (only main may publish)"
        in result.stdout
    )
    assert (
        "would run: gh api -X DELETE repos/example/repo/environments/npm-release/"
        "deployment-branch-policies/7 --silent"
    ) in result.stdout
    assert not any(c.startswith("api -X") for c in calls)
    result, _ = configure(fake, {}, "--diff", keep=True)
    assert result.returncode == 1
    assert (
        "  environment npm-release: branch:feature/*, branch:main -> branch:main\n" in result.stdout
    )


def test_apply_adds_main_before_removing_anything(fake):
    # A failed add leaves the old policy, so main can still publish.
    environments = dict(CLEAN)
    environments["npm-release"] = {
        "policy": RESTRICTED,
        "branches": [{"id": 3, "name": "*", "type": "branch"}],
    }
    fake.fail("POST", "environments/npm-release/deployment-branch-policies")
    result, calls = configure(fake, environments, "--apply")
    assert result.returncode != 0
    assert (
        "api -X POST repos/example/repo/environments/npm-release/deployment-branch-policies"
        " --silent -f name=main -f type=branch"
    ) in calls
    assert not any(c.startswith("api -X DELETE") for c in calls)
    assert fake.state["environments"]["npm-release"]["branches"] == [
        {"id": 3, "name": "*", "type": "branch"}
    ]


def test_apply_refuses_a_policy_with_no_type(fake):
    # It could be a tag named main, so it is neither kept nor deleted blindly.
    environments = dict(CLEAN)
    environments["npm-release"] = {"policy": RESTRICTED, "branches": [{"id": 4, "name": "main"}]}
    result, _ = configure(fake, environments, "--diff")
    assert result.returncode == 1
    assert "  environment npm-release: untyped:main -> branch:main\n" in result.stdout
    result, calls = configure(fake, environments, "--apply")
    assert result.returncode == 1
    assert "no type" in result.stderr
    assert not any("deployment-branch-policies" in c and "-X" in c for c in calls)


def test_environment_names_ignore_case(fake):
    # GitHub treats NPM-RELEASE as npm-release.
    fake.state["files"][PUBLISH] = WORKFLOW.replace(
        "environment: npm-release", "environment: NPM-Release"
    )
    environments = dict(CLEAN)
    environments["npm-release"] = {"policy": None, "branches": []}
    result, _ = configure(fake, environments, "--diff")
    assert result.returncode == 1
    assert "  environment npm-release: any branch -> branch:main\n" in result.stdout


def test_an_example_in_a_script_names_no_environment(fake):
    fake.state["files"][PUBLISH] = (
        "jobs:\n"
        "  docs:\n"
        "    steps:\n"
        "      - run: |\n"
        "          cat <<EOF\n"
        "          environment: npm-release\n"
        "          environment:\n"
        "            name: pypi\n"
        "          EOF\n"
    )
    environments = {"pypi": {"policy": None, "branches": []}}
    result, calls = configure(fake, environments, "--apply")
    assert result.returncode == 0, result.stderr
    assert not any("environments" in c for c in calls)
