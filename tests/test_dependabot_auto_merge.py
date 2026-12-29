"""The Dependabot auto-merge step (reusable-dependabot-auto-merge.yml), run
against a fake `gh`."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / ".github/workflows/reusable-dependabot-auto-merge.yml"
PR_URL = "https://github.com/example/repo/pull/1"
DISABLE = f"pr merge --disable-auto {PR_URL}"
SETTING = "api repos/example/repo --jq .allow_auto_merge"
ENABLE = f"pr merge --auto --squash {PR_URL}"
MAJOR = "version-update:semver-major"
MINOR = "version-update:semver-minor"

# Fails as many times as $FAKE/fail-<call> says, printing an error body to
# stdout as `gh api` does.
FAKE_GH = r"""#!/bin/bash
echo "$*" >>"$FAKE/calls"
case "$*" in
*--disable-auto*) call=disable ;;
api*) call=setting ;;
*) call=enable ;;
esac
left=$(cat "$FAKE/fail-$call" 2>/dev/null || echo 0)
if [ "$left" -gt 0 ]; then
	echo $((left - 1)) >"$FAKE/fail-$call"
	echo '{"message":"Server Error"}'
	exit 1
fi
if [ "$call" = setting ]; then
	cat "$FAKE/allowed" 2>/dev/null || echo true
fi
"""


def run(tmp_path: Path, update_type: str, **failures: int):
    (step,) = [
        step
        for step in yaml.safe_load(WORKFLOW.read_text())["jobs"]["merge"]["steps"]
        if "run" in step
    ]
    for name, content in {"gh": FAKE_GH, "sleep": "#!/bin/bash\n"}.items():
        (tmp_path / name).write_text(content)
        (tmp_path / name).chmod(0o755)
    for call, times in failures.items():
        (tmp_path / f"fail-{call}").write_text(f"{times}\n")
    env = {
        "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
        "FAKE": str(tmp_path),
        "REPO": "example/repo",
        "PR_URL": PR_URL,
        "UPDATE_TYPE": update_type,
    }
    # -e is what Actions runs a `run:` step with.
    result = subprocess.run(
        ["bash", "-e", "-c", step["run"]], env=env, capture_output=True, text=True
    )
    calls = (tmp_path / "calls").read_text().splitlines()
    return result, calls


@pytest.mark.parametrize(
    ("update_type", "failures", "expected"),
    [
        (MAJOR, {"disable": 2}, [DISABLE] * 3),
        (MINOR, {"setting": 2}, [SETTING] * 3 + [ENABLE]),
        (MINOR, {"enable": 2}, [SETTING] + [ENABLE] * 3),
    ],
)
def test_a_call_that_fails_twice_is_tried_again(tmp_path, update_type, failures, expected):
    result, calls = run(tmp_path, update_type, **failures)
    assert result.returncode == 0, result.stderr
    assert calls == expected


@pytest.mark.parametrize(
    ("update_type", "failures", "expected"),
    [
        (MAJOR, {"disable": 3}, [DISABLE] * 3),
        (MINOR, {"setting": 3}, [SETTING] * 3),
        (MINOR, {"enable": 3}, [SETTING] + [ENABLE] * 3),
    ],
)
def test_a_call_that_fails_three_times_fails_the_job(tmp_path, update_type, failures, expected):
    result, calls = run(tmp_path, update_type, **failures)
    assert result.returncode != 0
    assert calls == expected
    assert "left for review" not in result.stdout


def test_a_failed_try_stays_out_of_the_captured_setting(tmp_path):
    # Were the error body captured along with "false", auto-merge would be
    # switched on in a repo that has it off.
    (tmp_path / "allowed").write_text("false\n")
    result, calls = run(tmp_path, MINOR, setting=1)
    assert result.returncode == 0, result.stderr
    assert calls == [SETTING] * 2
    assert "auto-merge is off in this repo" in result.stdout
