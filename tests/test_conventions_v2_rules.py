"""The rules check-conventions.py gained in 2.0.0, each on the smallest repo
that shows it. What the template must pass is in test_boilerplate.py."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest
import yaml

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


# --- commit-types ---------------------------------------------------------------

SCRIPTS = [
    f"{name}.{extension}"
    for name in (".commitlintrc", "commitlint.config")
    for extension in ("js", "cjs", "mjs", "ts", "cts", "mts")
]


def commitlint(types: list[str]) -> dict:
    return {"extends": ["x"], "rules": {"type-enum": [2, "always", types]}}


def commit_type_findings(root: Path, path: str, text: str) -> list[str]:
    write(root, path, text)
    return [f for f in found(root, "commit-types") if f.startswith(f"{path}: ")]


@pytest.mark.parametrize("path", SCRIPTS)
def test_reads_the_type_list_of_every_commitlint_script(tmp_path, path):
    good = f"export default {json.dumps(commitlint(checker.COMMIT_TYPES))}\n"
    assert commit_type_findings(tmp_path, path, good) == []
    assert commit_type_findings(tmp_path, path, good.replace('"perf", ', ""))


@pytest.mark.parametrize("types, passes", [(checker.COMMIT_TYPES, True), (["feat", "fix"], False)])
@pytest.mark.parametrize(
    "path, render",
    [
        (".commitlintrc", yaml.safe_dump),
        (".commitlintrc", lambda config: json.dumps(config, indent="\t")),
        (".commitlintrc.json", json.dumps),
        (".commitlintrc.yaml", yaml.safe_dump),
        (".commitlintrc.yml", yaml.safe_dump),
        ("package.json", lambda config: json.dumps({"commitlint": config})),
        ("package.yaml", lambda config: yaml.safe_dump({"commitlint": config})),
    ],
)
def test_reads_the_type_list_of_every_commitlint_data_file(tmp_path, path, render, types, passes):
    assert (commit_type_findings(tmp_path, path, render(commitlint(types))) == []) is passes


@pytest.mark.parametrize(
    "rules",
    [
        {},
        {"type-enum": [0]},
        {"type-enum": [0, "always", checker.COMMIT_TYPES]},
        {"type-enum": [2, "never", checker.COMMIT_TYPES]},
        {"type-enum": "feat"},
        None,
    ],
)
def test_catches_a_commitlintrc_that_sets_no_type_list(tmp_path, rules):
    (finding,) = commit_type_findings(tmp_path, ".commitlintrc.json", json.dumps({"rules": rules}))
    assert "set a type-enum rule" in finding


@pytest.mark.parametrize(
    "extends, rules, passes",
    [
        ([checker.COMMITLINT_SHARED], {"atdr/scope-enum": [2, "always", ["a"]]}, True),
        (checker.COMMITLINT_SHARED, None, True),
        ([checker.COMMITLINT_SHARED], {"type-enum": [2, "always", ["feat"]]}, False),
        (["@commitlint/config-conventional"], None, False),
        (["@commitlint/config-conventional", checker.COMMITLINT_SHARED], None, True),
        ([checker.COMMITLINT_SHARED, "@commitlint/config-conventional"], None, False),
    ],
)
def test_a_config_that_extends_the_shared_one_has_its_types(tmp_path, extends, rules, passes):
    text = json.dumps({"extends": extends, "rules": rules})
    assert (commit_type_findings(tmp_path, ".commitlintrc.json", text) == []) is passes


@pytest.mark.parametrize(
    "level, passes",
    [
        ("2, 'always'", True),
        ("RuleConfigSeverity.Error, 'always'", True),
        ("0, 'always'", False),
        ("1, 'always'", False),
        ("RuleConfigSeverity.Warning, 'always'", False),
        ("2, 'never'", False),
    ],
)
def test_a_commitlint_type_list_must_be_an_error(tmp_path, level, passes):
    text = f"export default {{ rules: {{ 'type-enum': [{level}, {checker.COMMIT_TYPES}] }} }};"
    assert (commit_type_findings(tmp_path, "commitlint.config.ts", text) == []) is passes


def test_a_commitlintrc_type_list_that_only_warns_is_not_set(tmp_path):
    config = {"rules": {"type-enum": [1, "always", checker.COMMIT_TYPES]}}
    assert commit_type_findings(tmp_path, ".commitlintrc.json", json.dumps(config))


def test_package_json_without_a_commitlint_key_is_left_alone(tmp_path):
    assert commit_type_findings(tmp_path, "package.json", '{"name": "x"}') == []
    assert commit_type_findings(tmp_path, "package.json", "{broken") == []


def test_reports_a_commitlintrc_it_cannot_read(tmp_path):
    assert commit_type_findings(tmp_path, ".commitlintrc.json", "{broken")
    write(tmp_path, ".commitlintrc", "a: [1\n")
    assert len(found(tmp_path, "yaml")) == 1


# --- dependabot-cooldown ----------------------------------------------------------


@pytest.mark.parametrize(
    "cooldown, passes",
    [
        ("cooldown: {default-days: 3}", True),
        ("cooldown: {exclude: ['atdr/*']}", True),
        ("cooldown: {default-days: 3, semver-major-days: 0}", True),
        ("directory: /", False),
        ("cooldown:", False),
        ("cooldown: {}", False),
        ("cooldown: 3", False),
        ("cooldown: {default-days: 0}", False),
        ("cooldown: {default-days: 0, exclude: ['atdr/*']}", False),
        ("cooldown: {default-days:}", False),
        ("cooldown: {default-days: 3, semver-patch-days: 0}", False),
    ],
)
def test_every_dependabot_entry_needs_a_cooldown_that_waits(tmp_path, cooldown, passes):
    good = "updates:\n- {package-ecosystem: github-actions, cooldown: {default-days: 3}}\n"
    write(tmp_path, ".github/dependabot.yml", f"{good}- package-ecosystem: npm\n  {cooldown}\n")
    findings = found(tmp_path, "dependabot-cooldown")
    assert (findings == []) is passes
    assert all(" npm: " in finding for finding in findings)


# --- gate-needs -------------------------------------------------------------------

BY_EVENT = "${{ github.event_name == 'pull_request' && 'ci gate' || 'ci gate (not the pull request run)' }}"


def gate_findings(root: Path, needs: str, name: str = "ci gate", test_needs: str = "[]"):
    """The findings on a ci.yml with jobs plan, test and coverage and this gate."""
    write(
        root,
        ".github/workflows/ci.yml",
        "name: ci\non: pull_request\njobs:\n"
        f"  plan: {{}}\n  test: {{needs: {test_needs}}}\n  coverage: {{}}\n"
        f"  gate:\n    name: {name}\n{needs}",
    )
    return found(root, "gate-needs")


ALL = "    needs: [plan, test, coverage]\n"
TWO = "    needs: [plan, test]\n"
EXEMPT = "    # gate-exempt: coverage: reports only\n"


@pytest.mark.parametrize("name", ["ci gate", BY_EVENT])
def test_a_gate_must_need_every_other_job(tmp_path, name):
    assert gate_findings(tmp_path, ALL, name) == []
    (finding,) = gate_findings(tmp_path, TWO, name)
    assert "must list coverage in needs" in finding
    (finding,) = gate_findings(tmp_path, "    needs: plan\n", name)
    assert "must list coverage, test in needs" in finding
    (finding,) = gate_findings(tmp_path, "    steps: []\n", name)
    assert "must list coverage, plan, test in needs" in finding


def test_a_job_that_is_not_the_gate_needs_nothing(tmp_path):
    assert gate_findings(tmp_path, TWO, "something else") == []


def test_needs_may_be_a_string(tmp_path):
    write(
        tmp_path,
        ".github/workflows/ci.yml",
        "jobs:\n  test: {}\n  gate: {name: ci gate, needs: test}\n",
    )
    assert found(tmp_path, "gate-needs") == []


@pytest.mark.parametrize(
    "above",
    [
        EXEMPT,
        "    # Why the gate is so.\n" + EXEMPT + "    # And more.\n",
        "    # gate-exempt: coverage: codecov: informational\n",
    ],
)
def test_a_recorded_exemption_lets_a_job_out_of_the_gate(tmp_path, above):
    assert gate_findings(tmp_path, above + TWO) == []


@pytest.mark.parametrize(
    "needs",
    [
        EXEMPT + "\n" + TWO,
        EXEMPT + "    timeout-minutes: 5\n" + TWO,
        TWO + EXEMPT,
        "    # coverage only reports\n" + TWO,
    ],
)
def test_an_exemption_counts_only_directly_above_needs(tmp_path, needs):
    (finding,) = gate_findings(tmp_path, needs)
    assert "must list coverage" in finding


@pytest.mark.parametrize(
    "above, needs, problem",
    [
        ("    # gate-exempt: coverage\n", TWO, "'coverage' gives no reason"),
        ("    # gate-exempt: coverage:\n", TWO, "'coverage' gives no reason"),
        ("    # gate-exempt: lint: gone\n", ALL, "'lint' names no other job"),
        ("    # gate-exempt: gate: itself\n", ALL, "'gate' names no other job"),
        ("    # gate-exempt:\n", ALL, "'' names no other job"),
        (EXEMPT, ALL, "'coverage' is for a job that needs already lists"),
    ],
)
def test_a_faulty_exemption_is_a_finding(tmp_path, above, needs, problem):
    (finding,) = gate_findings(tmp_path, above + needs)
    assert problem in finding


@pytest.mark.parametrize("test_needs", ["plan", "[plan]"])
def test_a_job_that_a_listed_job_needs_is_never_exempt(tmp_path, test_needs):
    needs = "    # gate-exempt: plan: decides\n    needs: [test, coverage]\n"
    assert gate_findings(tmp_path, needs) == []
    (finding,) = gate_findings(tmp_path, needs, test_needs=test_needs)
    assert "'plan' is for a job that test needs" in finding


# --- workflow-permissions ---------------------------------------------------------


@pytest.mark.parametrize(
    "permissions, passes",
    [
        ("permissions: {}", True),
        ("permissions: {contents: read}", True),
        ("permissions: {contents: read, pull-requests: read, issues: none}", True),
        ("env: {}", False),
        ("permissions:", False),
        ("permissions: read-all", False),
        ("permissions: write-all", False),
        ("permissions: {contents: write}", False),
        ("permissions: {contents: read, id-token: write}", False),
    ],
)
def test_top_level_permissions_only_read(tmp_path, permissions, passes):
    job = "jobs: {a: {permissions: {contents: write}}}"
    write(tmp_path, ".github/workflows/w.yml", f"{permissions}\n{job}\n")
    assert (found(tmp_path, "workflow-permissions") == []) is passes


# --- pull-request-target ----------------------------------------------------------


def target_findings(root: Path, step: dict, on="pull_request_target", env=None, job_env=None):
    workflow = {"on": on, "env": env or {}, "jobs": {"a": {"env": job_env or {}, "steps": [step]}}}
    write(root, ".github/workflows/w.yml", yaml.safe_dump(workflow))
    return found(root, "pull-request-target")


def checkout(**inputs) -> dict:
    return {"uses": "actions/checkout@v7", "with": inputs}


HEAD = "${{ github.event.pull_request.head.sha }}"


@pytest.mark.parametrize(
    "step",
    [
        checkout(ref=HEAD),
        checkout(ref="${{ github.event.pull_request.head.ref }}"),
        checkout(ref="${{ github.event['pull_request']['head']['sha'] }}"),
        checkout(ref="${{ github.head_ref }}"),
        checkout(ref="${{ github.head_ref || github.ref }}"),
        checkout(ref="${{github.HEAD_REF}}"),
        checkout(ref="${{ github.event.pull_request.merge_commit_sha }}"),
        checkout(ref="refs/pull/${{ github.event.number }}/merge"),
        checkout(ref="${{ format('refs/pull/{0}/merge', github.event.number) }}"),
        checkout(ref="pull/${{ github.event.number }}/head"),
        checkout(Repository="${{ github.event.pull_request.head.repo.full_name }}"),
        {"uses": "Actions/Checkout@v7", "with": {"ref": HEAD}},
        {"run": "gh pr checkout 5"},
        {"run": "if gh -R o/r pr checkout ${{ github.event.number }}; then make; fi"},
        {"run": "gh co 5"},
        {"run": "git fetch origin refs/pull/5/head"},
        {"run": "git fetch origin +refs/pull/${{ github.event.number }}/merge:pr"},
        {"run": "git fetch origin pull/$NUMBER/head:pr && git checkout pr"},
        {"run": "git -C repo pull origin '${{ github.head_ref }}'"},
        {"run": "git checkout ${{ github.event.pull_request.head.sha || 'x' }}"},
        {"run": 'git switch "$GITHUB_HEAD_REF"'},
        {"run": 'x=$(git fetch origin "$REF")', "env": {"REF": HEAD}},
        {"run": "git reset --hard ${REF}", "env": {"REF": HEAD}},
        {"run": "git checkout ${{ env.REF }}", "env": {"REF": HEAD}},
    ],
)
def test_catches_a_pull_request_checked_out_with_the_repos_token(tmp_path, step):
    assert len(target_findings(tmp_path, step)) == 1
    assert target_findings(tmp_path, step, on="pull_request") == []


@pytest.mark.parametrize(
    "run",
    [
        "git restore --source=$REF -- .",
        "git cherry-pick $REF",
        "git rebase $REF",
        "git read-tree -u -m $REF",
        "gh repo clone ${{ github.event.pull_request.head.repo.full_name }}",
        'git checkout "${MISSING:-$GITHUB_HEAD_REF}"',
        'git checkout "${MISSING:-${GITHUB_HEAD_REF}}"',
        'git checkout "${MISSING:-${UNSET:-${GITHUB_HEAD_REF}}}"',
        "git checkout ${EMPTY:-$REF}",
        "git checkout $env:REF",
        "git checkout ${env:REF}",
    ],
)
def test_catches_every_command_and_variable_that_brings_the_code_in(tmp_path, run):
    assert target_findings(tmp_path, {"run": run}, env={"REF": HEAD, "EMPTY": ""}), run


@pytest.mark.parametrize(
    "step",
    [
        checkout(ref="${{ startsWith(github.head_ref, 'release/') && 'stable' || 'main' }}"),
        checkout(ref="${{ github.head_ref == 'next' && 'next' || 'main' }}"),
        {"run": "git checkout main -- docs/refs/pull/guide.md"},
        {"run": "git checkout ${BASE:-$GITHUB_HEAD_REF}"},
        {"run": "git checkout ${BASE:-${GITHUB_HEAD_REF}}"},
        {"run": "gh repo clone atdr/contrail"},
    ],
)
def test_allows_a_pull_request_that_is_only_tested_or_not_used(tmp_path, step):
    assert target_findings(tmp_path, step, env={"BASE": "main"}) == []


def test_a_test_beside_the_ref_does_not_hide_it(tmp_path):
    ref = "${{ github.head_ref != '' && github.head_ref || 'main' }}"
    assert target_findings(tmp_path, checkout(ref=ref))


@pytest.mark.parametrize("on", [["push", "pull_request_target"], {"pull_request_target": None}])
def test_reads_every_form_of_trigger(tmp_path, on):
    assert target_findings(tmp_path, checkout(ref=HEAD), on=on)


def test_follows_a_ref_through_the_environment(tmp_path):
    step = checkout(ref="${{ env.REF }}")
    assert target_findings(tmp_path, step, env={"REF": HEAD})
    assert target_findings(tmp_path, step, job_env={"REF": HEAD})
    # The nearest one wins, and one may be set from another.
    assert target_findings(tmp_path, step, env={"REF": HEAD}, job_env={"REF": "main"}) == []
    assert target_findings(tmp_path, step, env={"X": HEAD}, job_env={"REF": "${{ env.X }}"})
    assert target_findings(tmp_path, step) == []


@pytest.mark.parametrize(
    "step",
    [
        {"uses": "actions/checkout@v7"},
        checkout(ref="${{ github.base_ref }}"),
        checkout(ref="${{ github.event.pull_request.base.sha }}"),
        checkout(ref="${{ github.event.repository.default_branch }}", path="pull/head"),
        {"uses": "actions/labeler@v6", "with": {"ref": HEAD}},
        {"run": "echo git checkout ${{ github.head_ref }}"},
        {"run": "# git fetch origin refs/pull/5/head"},
        {"run": "cat <<'EOF'\ngh pr checkout 5\nEOF"},
        {
            "run": 'gh pr merge --auto "$URL"',
            "env": {"URL": "${{ github.event.pull_request.url }}"},
        },
        {"run": "gh pr view 5 && gh pr comment 5 --body checkout"},
        {"run": 'git fetch origin "$BASE"', "env": {"BASE": "${{ github.base_ref }}", "H": HEAD}},
        {"run": "git checkout main -- docs/pull/requests.md"},
        {"run": "git log ${{ github.head_ref }}"},
    ],
)
def test_allows_what_leaves_the_pull_request_alone(tmp_path, step):
    assert target_findings(tmp_path, step) == []


# --- status-functions -------------------------------------------------------------


def status_findings(root: Path, text: str) -> list[str]:
    write(root, ".github/workflows/w.yml", text)
    return found(root, "status-functions")


@pytest.mark.parametrize(
    "text, where",
    [
        ("env: {A: '${{ always() }}'}", "env.A"),
        ("run-name: ${{ success() && 'a' || 'b' }}", "run-name"),
        (
            "concurrency: {cancel-in-progress: '${{ !cancelled() }}'}",
            "concurrency.cancel-in-progress",
        ),
        ("jobs: {a: {env: {if: '${{ always() }}'}}}", "jobs.a.env.if"),
        ("jobs: {a: {with: {if: '${{ always() }}'}}}", "jobs.a.with.if"),
        ("jobs: {a: {name: 'x ${{ failure() }}'}}", "jobs.a.name"),
        ("jobs: {a: {outputs: {o: '${{ failure() }}'}}}", "jobs.a.outputs.o"),
        ("jobs: {a: {continue-on-error: '${{ failure() }}'}}", "jobs.a.continue-on-error"),
        ("jobs: {a: {steps: [{}, {run: 'x ${{ ALWAYS ( ) }}'}]}}", "jobs.a.steps.1.run"),
        ("jobs: {a: {steps: [{with: {if: '${{ always() }}'}}]}}", "jobs.a.steps.0.with.if"),
        ("jobs: {a: {steps: [{run: \"${{ 'it''s }}' && always() }}\"}]}}", "jobs.a.steps.0.run"),
        ("if: ${{ always() }}", "if"),
    ],
)
def test_catches_a_status_function_outside_if(tmp_path, text, where):
    (finding,) = status_findings(tmp_path, text + "\n")
    assert f": {where} calls " in finding


@pytest.mark.parametrize(
    "text",
    [
        "jobs: {a: {if: always()}, b: {if: '${{ !cancelled() }}'}}",
        "jobs: {a: {steps: [{if: failure()}, {if: '${{ success() || failure() }}'}]}}",
        "jobs: {a: {steps: [{run: 'success() { :; }; success (); ${{ github.ref }} always()'}]}}",
        "jobs: {a: {name: always() runs}} # ${{ always() }}",
        "env: {A: \"${{ 'always()' }}\", B: \"${{ format('it''s always() {0}', 1) }}\"}",
        "env: {A: '${{ job.status }}', B: '${{ steps.failure.outputs.success }}'}",
        "jobs: {a: &a {if: always(), env: {A: b}}, b: *a}",
    ],
)
def test_allows_status_functions_in_if_and_their_names_anywhere(tmp_path, text):
    assert status_findings(tmp_path, text + "\n") == []


def test_a_step_reused_where_if_is_only_a_name_is_checked_there_too(tmp_path):
    text = """
jobs:
  a:
    steps:
      - &step
        if: ${{ always() }}
        run: "true"
      - env: *step
"""
    (finding,) = status_findings(tmp_path, text)
    assert "jobs.a.steps.1.env.if" in finding


def test_an_anchor_that_holds_itself_ends(tmp_path):
    assert len(status_findings(tmp_path, "env: &e {A: *e, B: '${{ always() }}'}\n")) == 1
