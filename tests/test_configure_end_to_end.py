"""configure.sh run from end to end against a fake gh, one repo shape at a time."""

from __future__ import annotations

import json
import os
import shlex
import subprocess

import pytest
from fake_gh import (
    BASE,
    SETTINGS,
    SLUG,
    FakeRepo,
    setting,
    template_files,
    tracked_main_ruleset,
)

ALL_GATES = ("pull-request", "checks", "ci")
TMP = "<tmp>"
REPOSITORY = f"{SETTINGS / 'repository.json'}"
PATCH = f"api -X PATCH {BASE} --silent"
WORKFLOW_TOKEN = f"api -X PUT {BASE}/actions/permissions/workflow --silent --input {TMP}"
DEPENDABOT = [
    f"api -X PUT {BASE}/vulnerability-alerts --silent",
    f"api -X PUT {BASE}/automated-security-fixes --silent",
]
SECURITY = [
    f"{PATCH} --input {SETTINGS / 'security-public.json'}",
    f"api -X PUT {BASE}/private-vulnerability-reporting --silent",
    f"api -X PATCH {BASE}/code-scanning/default-setup --silent -f state=configured",
]
RULESETS = [
    f"api -X POST {BASE}/rulesets --silent --input -",
    f"api -X POST {BASE}/rulesets --silent --input {SETTINGS / 'ruleset-tags.json'}",
]
POLICY = (
    f"api -X POST {BASE}/actions/policies --silent"
    f" --input {SETTINGS / 'actions-policy-auto-merge.json'}"
)
AUTO_MERGE_ON = f"{PATCH} -F allow_auto_merge=true"


def environment(name: str, main: bool = True) -> list[str]:
    put = f"api -X PUT {BASE}/environments/{name} --silent"
    if not main:
        return [put]
    return [
        f"{put} --input -",
        f"api -X POST {BASE}/environments/{name}/deployment-branch-policies"
        " --silent -f name=main -f type=branch",
    ]


def public_writes(auto_merge: bool) -> list[str]:
    """The writes for a new public repo, in the order configure.sh makes them."""
    return [
        f"{PATCH} --input {REPOSITORY if auto_merge else TMP}",
        WORKFLOW_TOKEN,
        *DEPENDABOT,
        *SECURITY,
        *RULESETS,
        POLICY,
        *([AUTO_MERGE_ON] if auto_merge else []),
    ]


# A repo's own workflows, under a gate's file name or none, with no gate job.
NO_GATE_FILES = {
    **template_files("tex"),
    ".github/workflows/ci.yml": "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n",
}

SHAPES = {
    "public node": {
        "repo": {
            "files": template_files("core", "node"),
            "gates": ALL_GATES,
            "release_please": True,
            "environments": ("npm-release", "npm-prerelease"),
        },
        "writes": [
            *public_writes(auto_merge=True),
            *environment("npm-release"),
            *environment("npm-prerelease", main=False),
        ],
        "output": [
            "auto-merge: true",
            "runs release-please: true",
            "requires: pull-request gate, checks gate, ci gate",
        ],
        "absent": ["not required:", "admins may bypass", "only gates whose workflow"],
    },
    "private": {
        "repo": {
            "visibility": "private",
            "files": template_files("core", "node"),
            "gates": ALL_GATES,
            "release_please": True,
            "environments": ("npm-release", "npm-prerelease"),
        },
        "writes": [
            f"{PATCH} --input {TMP}",
            WORKFLOW_TOKEN,
            *DEPENDABOT,
            *environment("npm-release"),
            *environment("npm-prerelease", main=False),
        ],
        "output": [
            f"{SLUG} is private",
            "auto-merge: false",
            "runs release-please: true",
            "skipped for a private repo on GitHub Free",
        ],
        "absent": ["requires", "protects release tags", "allows pull_request_target"],
    },
    "admin bypass": {
        "repo": {
            "files": {**template_files("core"), ".github/admin-bypass": ""},
            "gates": ("pull-request", "checks"),
        },
        "writes": public_writes(auto_merge=True),
        "output": [
            "runs release-please: false",
            "requires: pull-request gate, checks gate\n",
            "admins may bypass the ruleset",
            "only gates whose workflow is on main are required: if a PR adds one",
        ],
        "absent": ["not required:", "npmjs.com", "pypi.org"],
    },
    "no gate workflows": {
        "repo": {"files": NO_GATE_FILES},
        "writes": public_writes(auto_merge=False),
        "output": [
            "auto-merge: false",
            "runs release-please: false",
            "requires no status checks: no workflow reports a gate",
            'not required: no job in ci.yml reports "ci gate"',
        ],
        "absent": ["admins may bypass"],
    },
    "release-please": {
        "repo": {
            "files": template_files("core", "python"),
            "gates": ALL_GATES,
            "release_please": True,
            "environments": ("pypi",),
        },
        "writes": [*public_writes(auto_merge=True), *environment("pypi")],
        "output": [
            "runs release-please: true",
            "then on pypi.org: add a trusted publisher",
        ],
        "absent": ["npmjs.com"],
    },
}


def normalised(argv: list[str]) -> str:
    """A call as one string, each temporary --input file named alike."""
    argv = list(argv)
    for i, arg in enumerate(argv[:-1]):
        value = argv[i + 1]
        if arg == "--input" and value != "-" and not value.startswith(str(SETTINGS)):
            argv[i + 1] = TMP
    return " ".join(argv)


def printed(stdout: str) -> list[str]:
    lines = [line for line in stdout.splitlines() if line.startswith("would run: ")]
    argvs = [shlex.split(line.removeprefix("would run: ")) for line in lines]
    assert all(argv[0] == "gh" for argv in argvs)
    return [normalised(argv[1:]) for argv in argvs]


def live(repo: FakeRepo) -> dict:
    """The parts of a repo's state that configure.sh sets."""
    state = repo.state
    keys = [*setting("repository.json"), "allow_auto_merge"]
    analysis = state["repository"]["security_and_analysis"]
    public = state["repository"]["visibility"] == "public"
    return {
        "repository": {key: state["repository"][key] for key in keys},
        "secret scanning": analysis if public else None,
        "actions_workflow": state["actions_workflow"],
        "security": state["security"],
        "rulesets": [{k: v for k, v in r.items() if k != "id"} for r in state["rulesets"]],
        "policies": [{k: v for k, v in p.items() if k != "id"} for p in state["policies"]],
        "environments": state["environments"],
    }


@pytest.mark.parametrize("shape", SHAPES)
def test_apply_sends_what_the_dry_run_printed(tmp_path, shape):
    expected = SHAPES[shape]
    repo = FakeRepo(tmp_path, in_step=False, **{**expected["repo"], "gates": ()})

    dry = repo.configure()
    assert dry.returncode == 0, dry.stderr
    assert repo.writes == []
    assert printed(dry.stdout) == expected["writes"]
    for text in expected["output"]:
        assert text in dry.stdout
    for text in expected["absent"]:
        assert text not in dry.stdout
    assert dry.stdout.endswith("dry run: nothing changed. Rerun with --apply.\n")

    applied = repo.configure("--apply")
    assert applied.returncode == 0, applied.stderr
    assert [normalised(write["argv"]) for write in repo.writes] == expected["writes"]
    assert "would run" not in applied.stdout

    # What --apply left behind is what FakeRepo builds as in step for the shape.
    built = FakeRepo(tmp_path / "in-step", **expected["repo"])
    assert live(repo) == live(built)

    diff = repo.configure("--diff")
    assert diff.returncode == 0, diff.stdout + diff.stderr
    released = str(expected["repo"].get("release_please", False)).lower()
    assert f"{SLUG} matches settings/ (release-please: {released})" in diff.stdout
    # --apply leaves the About box to the owner, so a public repo gets the advice.
    assert ("note:" in diff.stdout) == (expected["repo"].get("visibility") != "private")
    assert repo.writes == []


DRIFT = {
    "public node": (
        lambda state: (
            state["repository"].update(allow_merge_commit=True, allow_auto_merge=False),
            state["actions_workflow"].update(can_approve_pull_request_reviews=False),
        ),
        [
            "  allow_merge_commit: true -> false",
            "  allow_auto_merge: false -> true",
            "  can_approve_pull_request_reviews: false -> true",
        ],
    ),
    "private": (
        lambda state: (
            state["repository"].update(allow_auto_merge=True),
            state["actions_workflow"].update(default_workflow_permissions="write"),
        ),
        [
            "  allow_auto_merge: true -> false",
            "  default_workflow_permissions: write -> read",
        ],
    ),
    "admin bypass": (
        lambda state: (
            state.update(protection=["build"]),
            state["actions_workflow"].update(can_approve_pull_request_reviews=True),
        ),
        [
            "  can_approve_pull_request_reviews: true -> false",
            "  classic branch protection on main (requires build) -> none, the ruleset replaces it",
        ],
    ),
    "no gate workflows": (
        lambda state: state["repository"].update(
            allow_auto_merge=True, squash_merge_commit_title="COMMIT_OR_PR_TITLE"
        ),
        [
            "  squash_merge_commit_title: COMMIT_OR_PR_TITLE -> PR_TITLE",
            "  allow_auto_merge: true -> false",
        ],
    ),
    "release-please": (
        lambda state: (
            state["actions_workflow"].update(can_approve_pull_request_reviews=False),
            state["environments"].pop("pypi"),
        ),
        [
            "  can_approve_pull_request_reviews: false -> true",
            "  environment pypi: missing -> branch:main",
        ],
    ),
}


@pytest.mark.parametrize("shape", SHAPES)
def test_diff_names_each_key_that_drifted(tmp_path, shape):
    change, lines = DRIFT[shape]
    repo = FakeRepo(tmp_path, **SHAPES[shape]["repo"])
    change(repo.state)
    result = repo.configure("--diff")
    assert result.returncode == 1, result.stdout + result.stderr
    header, *reported = result.stdout.splitlines()
    assert header == f"{SLUG} differs from settings/ (live -> tracked):"
    # Every part is in step but what changed, and the profile draws no note.
    assert sorted(reported) == sorted(lines)
    assert repo.writes == []


def test_a_rerun_updates_what_is_there(tmp_path):
    repo = FakeRepo(tmp_path, **SHAPES["public node"]["repo"])
    result = repo.configure()
    assert result.returncode == 0, result.stderr
    writes = printed(result.stdout)
    assert f"api -X PUT {BASE}/rulesets/1 --silent --input -" in writes
    assert (
        f"api -X PUT {BASE}/rulesets/2 --silent --input {SETTINGS / 'ruleset-tags.json'}" in writes
    )
    assert not any("-X POST" in write for write in writes)


@pytest.mark.parametrize(
    "failing", [("POST", "rulesets"), ("POST", "actions/policies")], ids=["ruleset", "policy"]
)
def test_auto_merge_stays_off_when_what_must_come_first_fails(tmp_path, failing):
    shape = SHAPES["public node"]["repo"]
    repo = FakeRepo(tmp_path, in_step=False, **{**shape, "gates": ()})
    repo.fail(*failing)
    result = repo.configure("--apply")
    assert result.returncode != 0
    assert repo.state["repository"]["allow_auto_merge"] is False
    assert not any("allow_auto_merge" in (write["body"] or {}) for write in repo.writes)


def test_apply_sends_the_bodies_for_the_shape(tmp_path):
    repo = FakeRepo(tmp_path, files=NO_GATE_FILES)
    repo.state["repository"]["allow_auto_merge"] = True
    result = repo.configure("--apply")
    assert result.returncode == 0, result.stderr
    bodies = {write["endpoint"]: write["body"] for write in repo.writes}
    # With nothing required, auto-merge is switched off rather than left.
    assert bodies[BASE + "/rulesets/1"] == tracked_main_ruleset(())
    assert repo.state["repository"]["allow_auto_merge"] is False


def gh(repo: FakeRepo, *args: str) -> subprocess.CompletedProcess:
    (repo.dir / "state.json").write_text(json.dumps(repo.state))
    return subprocess.run(
        [repo.dir / "bin/gh", *args],
        env={"PATH": os.environ["PATH"], "FAKE_GH_DIR": str(repo.dir)},
        capture_output=True,
        text=True,
    )


# configure.sh writes these but --diff does not read them back yet, so their
# shapes (as GitHub's REST API answers) are pinned here.
def test_the_fake_reads_back_what_configure_writes(tmp_path):
    repo = FakeRepo(tmp_path, gates=("checks",))

    def read(path: str) -> dict:
        result = gh(repo, "api", f"{BASE}/{path}")
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)

    main = read("rulesets/1")
    assert main["current_user_can_bypass"] == "never" and main["source"] == SLUG
    sent = tracked_main_ruleset(("checks",))
    pull_request = next(r for r in main["rules"] if r["type"] == "pull_request")["parameters"]
    assert pull_request["required_reviewers"] == []
    assert main["rules"] != sent["rules"], "GitHub adds parameters nobody sent"
    assert read("automated-security-fixes") == {"enabled": True, "paused": False}
    assert read("private-vulnerability-reporting") == {"enabled": True}
    assert read("code-scanning/default-setup")["state"] == "configured"
    # On answers 204 with no body, off answers 404.
    assert gh(repo, "api", f"{BASE}/vulnerability-alerts").stdout == ""
    repo.state["security"]["vulnerability_alerts"] = False
    off = gh(repo, "api", f"{BASE}/vulnerability-alerts")
    assert off.returncode == 1
    assert "Vulnerability alerts are disabled. (HTTP 404)" in off.stderr


@pytest.mark.parametrize(
    "args",
    [
        ["api", f"{BASE}/hooks"],
        ["api", "repos/example/other"],
        ["api", BASE, "--template", "x"],
        ["api", "-X", "DELETE", BASE],
        ["api", "-X", "PATCH", BASE, "-f", "has_wiki=false"],
        ["api", f"{BASE}/rulesets?per_page=1"],
        ["repo", "view"],
    ],
)
def test_the_fake_refuses_what_it_does_not_model(tmp_path, args):
    repo = FakeRepo(tmp_path)
    result = gh(repo, *args)
    assert result.returncode == 99
    assert result.stdout == ""
    assert "fake gh:" in (repo.dir / "errors").read_text()
