"""The test results that node-ci and python-ci send to Codecov: the steps run as
CI runs them, with npm and pytest replaced by stand-ins."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
JOBS = [("node-ci", "quality"), ("python-ci", "test")]


def steps(workflow: str, job: str) -> list[dict]:
    path = ROOT / f".github/workflows/{workflow}.yml"
    return yaml.safe_load(path.read_text())["jobs"][job]["steps"]


def named(workflow: str, job: str, name: str) -> dict:
    return next(s for s in steps(workflow, job) if s.get("name") == name)


def run_step(step: dict, cwd: Path, stubs: dict[str, str], **env: str):
    bin_dir = cwd / "bin"
    bin_dir.mkdir()
    for name, body in stubs.items():
        (bin_dir / name).write_text("#!/bin/bash\n" + body)
        (bin_dir / name).chmod(0o755)
    clean = {k: v for k, v in os.environ.items() if k != "NODE_OPTIONS"}
    path = f"{bin_dir}{os.pathsep}{os.environ['PATH']}"
    # GitHub's own shell for a run: step with no shell: set.
    return subprocess.run(
        ["bash", "-e", "-c", step["run"]],
        cwd=cwd,
        env={**clean, "PATH": path, "RUNNER_TEMP": str(cwd), **env},
        capture_output=True,
        text=True,
    )


@pytest.mark.parametrize("workflow, job", JOBS)
def test_the_upload_runs_after_a_failure_and_never_fails_the_job(workflow, job):
    look = named(workflow, job, "Look for test results")
    upload = steps(workflow, job)[-1]
    assert upload["uses"].startswith("codecov/codecov-action@")
    assert upload["continue-on-error"] is True
    assert upload["with"]["report_type"] == "test_results"
    assert upload["with"]["disable_search"] is True
    assert "matrix." in upload["with"]["flags"]
    assert "!cancelled()" in look["if"] and "!cancelled()" in upload["if"]
    assert "inputs.coverage && inputs.test-results" in look["if"]


NPM = 'echo "$2|$NODE_OPTIONS" >> npm.log\n[ "$2" != broken ]\n'


@pytest.mark.parametrize(
    "scripts, wanted, reports",
    [
        ({"test": "node --test"}, "true", True),
        ({"test": "node --test"}, "false", False),
        ({"test": "node --test --test-reporter=dot"}, "true", False),
        ({"test": "npm run unit", "unit": "node --test --test-reporter dot"}, "true", False),
        ({"test": "node --test --test-reporter=lcov --test-reporter-destination=x"}, "true", True),
        (None, "true", True),
    ],
)
def test_node_reports_unless_a_script_names_a_reporter_alone(tmp_path, scripts, wanted, reports):
    package = {} if scripts is None else {"scripts": scripts}
    (tmp_path / "package.json").write_text(json.dumps(package))
    step = named("node-ci", "quality", "Run npm scripts")
    done = run_step(step, tmp_path, {"npm": NPM}, SCRIPTS="lint test:unit", TEST_RESULTS=wanted)
    assert done.returncode == 0, done.stderr
    lint, unit = (tmp_path / "npm.log").read_text().splitlines()
    assert lint.startswith("lint|") and unit.startswith("test:unit|")
    assert ("--test-reporter=junit" in unit) is reports
    # A file for each script, so a second suite does not overwrite the first.
    assert unit.endswith("/test-unit.junit.xml") is reports
    assert lint.endswith("/lint.junit.xml") is reports


def test_a_failing_npm_script_still_fails_the_step(tmp_path):
    (tmp_path / "package.json").write_text("{}")
    step = named("node-ci", "quality", "Run npm scripts")
    done = run_step(step, tmp_path, {"npm": NPM}, SCRIPTS="broken test", TEST_RESULTS="true")
    assert done.returncode != 0
    assert len((tmp_path / "npm.log").read_text().splitlines()) == 1


@pytest.mark.parametrize("wanted, code", [("true", 0), ("true", 1), ("false", 0), ("false", 1)])
def test_pytest_keeps_its_exit_code_with_and_without_results(tmp_path, wanted, code):
    stub = f'echo "$@" > pytest.log\nexit {code}\n'
    step = named("python-ci", "test", "Run pytest")
    done = run_step(step, tmp_path, {"pytest": stub}, TEST_RESULTS=wanted, RUN="")
    assert done.returncode == code
    assert ("--junitxml=" in (tmp_path / "pytest.log").read_text()) is (wanted == "true")


@pytest.mark.parametrize("workflow, job", JOBS)
@pytest.mark.parametrize("found", [[], ["junit.xml"], ["a.junit.xml", "b.junit.xml"]])
def test_only_results_that_were_written_are_uploaded(tmp_path, workflow, job, found):
    (tmp_path / "empty.junit.xml").touch()
    for name in found:
        (tmp_path / name).write_text("<testsuites/>")
    output = tmp_path / "output"
    step = named(workflow, job, "Look for test results")
    done = run_step(step, tmp_path, {}, GITHUB_OUTPUT=str(output))
    assert done.returncode == 0, done.stderr
    assert output.read_text() == "files=" + ",".join(str(tmp_path / n) for n in found) + "\n"
