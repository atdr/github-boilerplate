"""Third party actions are pinned by commit SHA in every job whose token can
write or mint an OIDC credential, and Dependabot can keep those pins current
(STANDARDS.md, Dependabot)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
SHA_PIN = re.compile(r"[^@]+@[0-9a-f]{40}")
WORKFLOWS = sorted(
    path
    for extension in ("yml", "yaml")
    for pattern in (
        f".github/workflows/*.{extension}",
        f"template/*/.github/workflows/*.{extension}",
    )
    for path in ROOT.glob(pattern)
)


def is_privileged(workflow: dict, job: dict) -> bool:
    """Whether the job's token can write. A job's own block replaces the
    workflow's. With neither, the token is whatever the repo's default or a
    reusable workflow's caller grants, which may include writes."""
    permissions = job.get("permissions", workflow.get("permissions"))
    if isinstance(permissions, dict):
        return "write" in permissions.values()
    return permissions != "read-all"


def third_party(job: dict) -> list[str]:
    """What the job and its steps use, less local paths and the owner's own
    repos (exempt, see STANDARDS.md)."""
    used = [str(entry["uses"]) for entry in [job, *job.get("steps", [])] if "uses" in entry]
    return [ref for ref in used if not ref.startswith(("./", "atdr/"))]


def privileged_jobs(workflow: dict) -> set[str]:
    """Jobs whose token can write, plus every job a privileged job can download
    an artifact from: what a build job uploads is what the publish job sends.
    An artifact can come from any job that finished earlier in the run, so
    everything upstream counts, through jobs that download nothing too."""
    jobs = workflow["jobs"]
    found = {name for name, job in jobs.items() if is_privileged(workflow, job)}
    pending = [
        name
        for name in found
        if any(ref.startswith("actions/download-artifact@") for ref in third_party(jobs[name]))
    ]
    upstream: set[str] = set()
    while pending:
        needs = jobs[pending.pop()].get("needs", [])
        for name in [needs] if isinstance(needs, str) else needs:
            if name not in upstream:
                upstream.add(name)
                pending.append(name)
    return found | upstream


def pin_problems(text: str) -> list[str]:
    workflow = yaml.safe_load(text)
    privileged = privileged_jobs(workflow)
    problems = []
    for name, job in workflow["jobs"].items():
        for ref in third_party(job):
            if SHA_PIN.fullmatch(ref):
                # The parser drops comments, so look at the lines themselves.
                commented = re.compile(re.escape(ref) + r"[\"']? # v\d+\.\d+\.\d+$")
                lines = [line for line in text.splitlines() if ref in line]
                if not all(commented.search(line) for line in lines):
                    problems.append(f"{name}: {ref} has no `# vX.Y.Z` comment")
            elif name in privileged:
                problems.append(f"{name}: {ref} is not pinned by SHA")
    return problems


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: str(p.relative_to(ROOT)))
def test_privileged_jobs_pin_actions_by_sha(path):
    assert pin_problems(path.read_text()) == []


@pytest.mark.parametrize(
    "directories",
    [
        [".github/workflows"],
        *(["template/core", f"template/{o}"] for o in ("node", "python", "tex")),
    ],
    ids=lambda d: d[-1],
)
def test_an_action_pinned_by_sha_has_one_ref(directories):
    # Dependabot merges every use of an action in a directory into one
    # dependency at the lowest version. A major tag beside a SHA makes that
    # `7`, which v7.x.y never exceeds, so the SHA would sit still until v8. An
    # overlay lands in the same directory as core, so they are read together.
    refs: dict[str, set[str]] = {}
    for path in WORKFLOWS:
        if any(path.is_relative_to(ROOT / d) for d in directories):
            for job in yaml.safe_load(path.read_text())["jobs"].values():
                for used in third_party(job):
                    action, _, ref = used.partition("@")
                    refs.setdefault(action.lower(), set()).add(ref)
    mixed = {
        action: found
        for action, found in refs.items()
        if len(found) > 1 and any(re.fullmatch(r"[0-9a-f]{40}", ref) for ref in found)
    }
    assert mixed == {}


SHA = "0123456789abcdef0123456789abcdef01234567"


def workflow_text(uses: str, workflow: str = "", job: str = "") -> str:
    return f"{workflow}\njobs:\n  a:\n    {job}\n    steps:\n      - uses: {uses}\n"


@pytest.mark.parametrize(
    "workflow, job, privileged",
    [
        ("", "permissions: {id-token: write}", True),
        ("", "permissions: {contents: read, issues: write}", True),
        ("", "permissions: write-all", True),
        ("permissions: {contents: write}", "", True),
        ("permissions: write-all", "", True),
        ("", "", True),
        ("permissions: {}", "permissions: {id-token: write}", True),
        ("permissions: write-all", "permissions: {contents: read}", False),
        ("permissions: {contents: write}", "permissions: {}", False),
        ("permissions: {contents: read}", "", False),
        ("permissions: read-all", "", False),
        ("permissions: {}", "", False),
    ],
)
def test_guard_reads_effective_permissions(workflow, job, privileged):
    for ref in ("v7", "v7.0.1", "release/v1", SHA[:12]):
        assert bool(pin_problems(workflow_text(f"o/r@{ref}", workflow, job))) is privileged
    assert pin_problems(workflow_text(f"o/r@{SHA} # v7.0.1", workflow, job)) == []


@pytest.mark.parametrize("comment", ["", " # v7", " # pinned"])
@pytest.mark.parametrize("job", ["permissions: {contents: write}", "permissions: {contents: read}"])
def test_guard_wants_the_exact_version_beside_a_sha(comment, job):
    assert pin_problems(workflow_text(f"o/r@{SHA}{comment}", job=job))


BUILD_AND_PUBLISH = """
jobs:
  build:
    permissions: {{contents: read}}
    steps:
      - uses: o/build@v1
  unrelated:
    permissions: {{contents: read}}
    steps:
      - uses: o/other@v1
  publish:
    needs: {needs}
    permissions: {{id-token: write}}
    steps:
      - uses: actions/download-artifact@0123456789abcdef0123456789abcdef01234567 # v8.0.2
"""


@pytest.mark.parametrize("needs", ["build", "[build]"])
def test_guard_counts_a_job_that_feeds_a_privileged_one(needs):
    assert pin_problems(BUILD_AND_PUBLISH.format(needs=needs)) == [
        "build: o/build@v1 is not pinned by SHA"
    ]


def test_guard_reaches_a_feeding_job_through_one_that_downloads_nothing():
    text = BUILD_AND_PUBLISH.format(needs="check").replace(
        "  unrelated:\n",
        "  check:\n    needs: build\n    permissions: {}\n    steps: []\n  unrelated:\n",
    )
    assert pin_problems(text) == ["build: o/build@v1 is not pinned by SHA"]


def test_guard_ignores_a_needed_job_when_nothing_is_downloaded():
    text = BUILD_AND_PUBLISH.format(needs="build").replace(
        "actions/download-artifact@0123456789abcdef0123456789abcdef01234567 # v8.0.2",
        "o/publish@" + SHA + " # v1.0.0",
    )
    assert pin_problems(text) == []


def test_guard_covers_reusable_workflow_calls_but_not_the_owners_own():
    call = "permissions: write-all\njobs:\n  a:\n    uses: {}\n"
    assert pin_problems(call.format("o/r/.github/workflows/x.yml@v1"))
    assert pin_problems(call.format("atdr/latex-build/.github/workflows/build.yml@v1")) == []
    assert pin_problems(call.format("./.github/workflows/x.yml")) == []
