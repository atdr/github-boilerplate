"""The Copilot auto-merge pilot's guards (copilot-auto-merge.yml, issue #71):
checked statically, and by running the sweep against a fake `gh`."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / ".github/workflows/copilot-auto-merge.yml"
REPO = "atdr/github-boilerplate"
OWNER = "atdr"
WRITE = {"actions": "write", "contents": "write", "pull-requests": "write"}


@pytest.fixture(scope="module")
def workflow() -> dict:
    return yaml.safe_load(WORKFLOW.read_text())


def steps(workflow: dict):
    for job in workflow["jobs"].values():
        yield from job["steps"]


def test_triggers_run_only_the_default_branch_copy(workflow):
    # PyYAML reads a bare `on:` as True.
    on = workflow.get("on", workflow.get(True))
    # pull_request_review would run the PR's own copy with a write token, and
    # a manual workflow_dispatch run can pick a PR branch's copy. workflow_run
    # and schedule both run the default branch's copy.
    assert set(on) == {"workflow_run", "schedule"}
    assert on["workflow_run"]["types"] == ["completed"]


def test_starts_when_any_run_a_merge_waits_on_finishes(workflow):
    on = workflow.get("on", workflow.get(True))
    workflows = set(on["workflow_run"]["workflows"])
    names = {
        yaml.safe_load(p.read_text())["name"] for p in (ROOT / ".github/workflows").glob("*.yml")
    }
    # The gates the ruleset requires, by workflow name. Not Copilot's review:
    # GitHub holds every run Copilot starts for approval, so it never runs.
    assert {"ci", "checks", "pull-request"} <= names
    assert workflows == {"ci", "checks", "pull-request"}


def test_marking_a_draft_ready_starts_a_run_the_sweep_follows(workflow):
    # The sweep skips drafts, and CI has often finished before one is marked
    # ready. Without this nothing but the schedule would look at the PR again.
    on = yaml.safe_load((ROOT / ".github/workflows/pull-request.yml").read_text())
    on = on.get("on", on.get(True))
    assert "ready_for_review" in on["pull_request"]["types"]


def test_permissions_are_minimal(workflow):
    assert workflow["permissions"] == {}
    for job in workflow["jobs"].values():
        assert job["permissions"] == WRITE


def test_nothing_from_the_pr_is_checked_out_or_run(workflow):
    for step in steps(workflow):
        assert "uses" not in step, "no actions at all, actions/checkout above all"
        assert "${{" not in step["run"], "values reach run through env"
    assert "checkout" not in WORKFLOW.read_text()


def test_merges_directly_never_through_auto_merge(workflow):
    # Auto-merge stays on across pushes, so a push Copilot never saw could
    # merge; a direct merge bound to the approved commit cannot.
    assert set(workflow["jobs"]) == {"sweep"}
    assert "--auto" not in WORKFLOW.read_text()


def test_concurrency_never_cancels(workflow):
    assert workflow["concurrency"]["cancel-in-progress"] is False


def test_sweep_guards_are_in_the_script(workflow):
    job = workflow["jobs"]["sweep"]
    (step,) = job["steps"]
    script = step["run"]
    assert step["env"]["OWNER"] == "${{ github.repository_owner }}"
    assert '[ "$author" != "$OWNER" ] || [ "$head_repo" != "$REPO" ]' in script
    assert "release-please--*" in script
    assert "dependabot/*" in script
    assert 'select(.user.login == "copilot-pull-request-reviewer[bot]")' in script
    # Anything but an approval of the head only decides whether to wait.
    assert '[ "$latest" != "APPROVED $head_sha" ]' in script
    assert '--match-head-commit "$head_sha"' in script


FAKE_GH = r"""#!/bin/bash
echo "$*" >>"$FAKE/calls"
if [ -f "$FAKE/api-seconds" ] && [ -f "$FAKE/clock" ]; then
	echo $(($(cat "$FAKE/clock") + $(cat "$FAKE/api-seconds"))) >"$FAKE/clock"
fi
if [ "$1" = pr ] && [ "$2" = view ]; then
	n=$3
	[ ! -f "$FAKE/view-fail-$n" ] || exit 1
	# The squash commit; the tip is the same unless a test moves it.
	case "$*" in *mergeCommit*) echo cccccccccccccccccccccccccccccccccccccccc; exit 0 ;; esac
	if [ -f "$FAKE/state-$n" ]; then cat "$FAKE/state-$n"; else echo CLEAN; fi
	exit 0
fi
# A merged PR leaves the open list that the next round reads.
if [ "$1 $2" = "pr merge" ] && [ ! -f "$FAKE/fail" ]; then
	n=${*: -1}
	grep -v "^$n	" "$FAKE/prs" >"$FAKE/prs.new" || true
	mv "$FAKE/prs.new" "$FAKE/prs"
fi
# Another merge landing between the two dispatches, when a test asks for one.
if [ "$1 $2 $3" = "workflow run ci.yml" ] && [ -f "$FAKE/advance-on-ci" ]; then
	echo dddddddddddddddddddddddddddddddddddddddd >"$FAKE/tip"
fi
if [ "$1" = api ]; then
	for arg in "$@"; do
		case "$arg" in
		repos/*/pulls\?*)
			case "$arg" in
			*"base=main&"*) cat "$FAKE/prs" ;;
			*) echo "wrong base: $arg" >&2; exit 1 ;;
			esac
			;;
		# Copilot's review check run, completed unless a file says otherwise,
		# read through the sweep's own --jq filter. pending-<sha> holds how many
		# more lookups find it running and the PR it then approves ("-" for
		# none); absent-<sha>, how many find no check run before that.
		repos/*/check-runs\?*)
			[ ! -f "$FAKE/checkruns-fail" ] || exit 1
			sha=${arg#*/commits/}
			sha=${sha%%/*}
			status=completed
			if [ -f "$FAKE/absent-$sha" ] && [ "$(cat "$FAKE/absent-$sha")" -gt 0 ]; then
				echo $(($(cat "$FAKE/absent-$sha") - 1)) >"$FAKE/absent-$sha"
				status=
			# race-<sha> holds a PR whose approval lands just as the check
			# run completes, after the sweep read its reviews.
			elif [ -f "$FAKE/race-$sha" ]; then
				echo "APPROVED $sha" >>"$FAKE/reviews-$(cat "$FAKE/race-$sha")"
				rm "$FAKE/race-$sha"
			elif [ -f "$FAKE/pending-$sha" ]; then
				read -r left n <"$FAKE/pending-$sha"
				if [ "$left" -gt 0 ]; then
					status=in_progress
					left=$((left - 1))
					echo "$left $n" >"$FAKE/pending-$sha"
					if [ "$left" = 0 ] && [ "$n" != - ]; then
						echo "APPROVED $sha" >>"$FAKE/reviews-$n"
					fi
				fi
			fi
			jq -n --arg s "$status" \
				'{check_runs: (if $s == "" then [] else [{status: $s}] end)}' |
				jq -r "${@: -1}"
			;;
		# Whether an open PR targets the merged branch: none unless a test says.
		"repos/$REPO/pulls")
			[ ! -f "$FAKE/stacked-fail" ] || exit 1
			if [ -f "$FAKE/stacked" ]; then echo 1; else echo 0; fi
			;;
		repos/*/git/refs/heads/*)
			[ ! -f "$FAKE/delete-fail" ] || exit 1
			;;
		repos/*/reviews*)
			n=${arg#*/pulls/}
			n=${n%%/*}
			[ ! -f "$FAKE/reviews-fail-$n" ] || exit 1
			[ ! -f "$FAKE/reviews-$n" ] || cat "$FAKE/reviews-$n"
			;;
		"repos/$REPO") echo main ;;
		"repos/$REPO/commits/main")
			if [ -f "$FAKE/tip" ]; then cat "$FAKE/tip"; else echo cccccccccccccccccccccccccccccccccccccccc; fi
			;;
		esac
	done
	exit 0
fi
[ ! -f "$FAKE/fail" ]
"""

# Never really sleeps: records the call and moves the fake clock instead.
FAKE_SLEEP = """#!/bin/bash
echo "sleep $*" >>"$FAKE/calls"
echo $(($(cat "$FAKE/clock") + $1)) >"$FAKE/clock"
# What changes while the sweep sleeps, when a test says.
[ ! -f "$FAKE/on-sleep" ] || . "$FAKE/on-sleep"
"""

# The fake clock, in seconds. A test makes every gh call take api-seconds.
FAKE_DATE = """#!/bin/bash
cat "$FAKE/clock"
"""

JQ_DIR = os.path.dirname(shutil.which("jq") or "/usr/bin/jq")
HEAD = "a" * 40
OLD = "b" * 40


def pr(number, author=OWNER, head_repo=REPO, ref="feat/x", sha=HEAD, draft=False, enabled_by="-"):
    return "\t".join([str(number), author, head_repo, ref, sha, str(draft).lower(), enabled_by])


def sweep(
    tmp_path: Path,
    prs: list[str],
    reviews: dict[int, list[str]],
    fail: bool = False,
    states: dict[int, str] | None = None,
    broken: tuple[str, ...] = (),
    pending: dict[str, tuple[int, int | str]] | None = None,
    wait: int = 600,
):
    script = yaml.safe_load(WORKFLOW.read_text())["jobs"]["sweep"]["steps"][0]["run"]
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "gh").write_text(FAKE_GH)
    (bin_dir / "gh").chmod(0o755)
    (bin_dir / "sleep").write_text(FAKE_SLEEP)
    (bin_dir / "sleep").chmod(0o755)
    (bin_dir / "date").write_text(FAKE_DATE)
    (bin_dir / "date").chmod(0o755)
    (tmp_path / "clock").write_text("1000\n")
    for sha, (rounds, number) in (pending or {}).items():
        (tmp_path / f"pending-{sha}").write_text(f"{rounds} {number}\n")
    (tmp_path / "prs").write_text("".join(f"{line}\n" for line in prs))
    for number, lines in reviews.items():
        (tmp_path / f"reviews-{number}").write_text("".join(f"{line}\n" for line in lines))
    if fail:
        (tmp_path / "fail").touch()
    for number, state in (states or {}).items():
        (tmp_path / f"state-{number}").write_text(f"{state}\n")
    for name in broken:
        (tmp_path / name).touch()
    (tmp_path / "calls").touch()
    (tmp_path / "sweep.sh").write_text(script)
    result = subprocess.run(
        # How GitHub runs a `run:` step on Linux.
        ["bash", "--noprofile", "--norc", "-eo", "pipefail", str(tmp_path / "sweep.sh")],
        # jq as on the runner, where ubuntu-latest has it.
        env={
            "PATH": f"{bin_dir}:{JQ_DIR}:/usr/bin:/bin",
            "FAKE": str(tmp_path),
            "REPO": REPO,
            "OWNER": OWNER,
            "POLL_SECONDS": "30",
            "WAIT_SECONDS": str(wait),
        },
        capture_output=True,
        text=True,
    )
    merges = [c for c in (tmp_path / "calls").read_text().splitlines() if c.startswith("pr merge")]
    return result, merges


def merge(number: int, sha: str = HEAD) -> str:
    return f"pr merge --squash --match-head-commit {sha} --repo {REPO} {number}"


def stacked_lookup(ref: str = "feat/x") -> str:
    return f"api -X GET repos/{REPO}/pulls -f state=open -f base={ref} -f per_page=1 --jq length"


def test_each_merge_starts_ci_and_checks_on_the_default_branch(tmp_path):
    # A GITHUB_TOKEN merge starts no push run, so the sweep dispatches them.
    result, _ = sweep(tmp_path, [pr(1)], {1: [f"APPROVED {HEAD}"]})
    assert result.returncode == 0, result.stderr
    calls = (tmp_path / "calls").read_text().splitlines()
    assert calls[-7:] == [
        merge(1),
        f"workflow run ci.yml --ref main --repo {REPO}",
        f"workflow run checks.yml --ref main --repo {REPO}",
        f"pr view 1 --repo {REPO} --json mergeCommit --jq .mergeCommit.oid",
        f"api repos/{REPO}/commits/main --jq .sha",
        stacked_lookup(),
        DELETE,
    ]
    assert "::warning" not in result.stdout


DELETE = f"api -X DELETE repos/{REPO}/git/refs/heads/feat/x --silent"


@pytest.mark.parametrize("broken", ["delete-fail", "stacked-fail"])
def test_a_failed_branch_delete_never_skips_the_dispatches(tmp_path, broken):
    # GitHub deletes no branch for a GITHUB_TOKEN merge, so the sweep does,
    # after the dispatches, and says so loudly when it cannot.
    result, merges = sweep(tmp_path, [pr(1)], {1: [f"APPROVED {HEAD}"]}, broken=(broken,))
    assert result.returncode == 1
    assert merges == [merge(1)]
    calls = (tmp_path / "calls").read_text().splitlines()
    assert f"workflow run ci.yml --ref main --repo {REPO}" in calls
    assert f"workflow run checks.yml --ref main --repo {REPO}" in calls
    assert "::warning::#1: merged, but could not" in result.stdout


def test_a_branch_name_is_encoded(tmp_path):
    # Unencoded, `#1` would end the path and delete `feat/x` instead, and `&`
    # would cut the lookup's base short.
    ref = "feat/x&y#1"
    result, _ = sweep(tmp_path, [pr(1, ref=ref)], {1: [f"APPROVED {HEAD}"]})
    assert result.returncode == 0, result.stderr
    calls = (tmp_path / "calls").read_text().splitlines()
    assert stacked_lookup(ref) in calls
    assert f"api -X DELETE repos/{REPO}/git/refs/heads/feat/x%26y%231 --silent" in calls


def test_a_branch_another_pr_targets_is_kept(tmp_path):
    # Deleting a stacked PR's base would close that PR.
    result, _ = sweep(tmp_path, [pr(1)], {1: [f"APPROVED {HEAD}"]}, broken=("stacked",))
    assert result.returncode == 0, result.stderr
    assert DELETE not in (tmp_path / "calls").read_text().splitlines()
    assert "::notice::#1: kept feat/x, which an open PR targets" in result.stdout


@pytest.mark.parametrize("when", ["before both dispatches", "between the dispatches"])
def test_a_merge_overtaken_before_its_dispatches_is_reported(tmp_path, when):
    # A dispatched run tests the tip at that moment, so this commit would lack
    # one or both runs of its own.
    if when == "before both dispatches":
        (tmp_path / "tip").write_text("d" * 40 + "\n")
    else:
        (tmp_path / "advance-on-ci").touch()
    result, merges = sweep(tmp_path, [pr(1)], {1: [f"APPROVED {HEAD}"]})
    assert result.returncode == 1
    assert merges == [merge(1)]
    assert f"#1: main moved past its merge commit {'c' * 40}" in result.stdout


def test_ci_and_checks_accept_a_dispatch():
    for name in ("ci", "checks"):
        on = yaml.safe_load((ROOT / f".github/workflows/{name}.yml").read_text())
        on = on.get("on", on.get(True))
        assert "workflow_dispatch" in on


def test_sweep_merges_only_an_approval_of_the_current_head(tmp_path):
    approved = [f"APPROVED {HEAD}"]
    result, merges = sweep(
        tmp_path,
        [
            pr(1),
            pr(2),  # approved an older head
            pr(3),  # approved, then commented on the head
            pr(4, author="someone"),
            pr(5, head_repo="someone/fork"),
            pr(6, head_repo="-"),  # fork since deleted
            pr(7, author="dependabot[bot]", ref="dependabot/npm/x"),
            pr(8, author="github-actions[bot]", ref="release-please--branches--main"),
            pr(9, ref="release-please--branches--main"),
            pr(10, draft=True),
            pr(11, enabled_by=OWNER),  # the owner switched auto-merge on
            pr(12),  # no Copilot review yet
        ],
        {
            1: approved,
            2: [f"APPROVED {OLD}"],
            3: [f"APPROVED {HEAD}", f"COMMENTED {HEAD}"],
            **{n: approved for n in range(4, 12)},
        },
    )
    assert result.returncode == 0, result.stderr
    assert merges == [merge(1)]


def test_sweep_waits_until_github_reports_the_pr_mergeable(tmp_path):
    approved = [f"APPROVED {HEAD}"]
    result, merges = sweep(
        tmp_path,
        [pr(1), pr(2), pr(3), pr(4)],
        {n: approved for n in range(1, 5)},
        states={1: "BLOCKED", 2: "BEHIND", 3: "UNSTABLE", 4: "UNKNOWN"},
    )
    assert result.returncode == 0, result.stderr
    assert merges == [merge(3)]


def test_one_failed_read_does_not_stop_the_sweep(tmp_path):
    approved = [f"APPROVED {HEAD}"]
    result, merges = sweep(
        tmp_path,
        [pr(1), pr(2), pr(3)],
        {n: approved for n in range(1, 4)},
        broken=("reviews-fail-1", "view-fail-2"),
    )
    assert result.returncode == 1
    assert "#1: could not read its reviews" in result.stdout
    assert "#2: could not read its merge state" in result.stdout
    assert merges == [merge(3)]


def test_sweep_fails_visibly_but_tries_every_pr(tmp_path):
    result, merges = sweep(
        tmp_path,
        [pr(1), pr(2)],
        {1: [f"APPROVED {HEAD}"], 2: [f"APPROVED {HEAD}"]},
        fail=True,
    )
    assert result.returncode == 1
    assert merges == [merge(1), merge(2)]


def test_sweep_with_no_open_prs(tmp_path):
    result, merges = sweep(tmp_path, [], {})
    assert result.returncode == 0, result.stderr
    assert merges == []


def calls(tmp_path: Path) -> list[str]:
    return (tmp_path / "calls").read_text().splitlines()


def rounds(tmp_path: Path) -> int:
    return sum(1 for c in calls(tmp_path) if "pulls?state=open" in c)


def sleeps(tmp_path: Path) -> list[str]:
    return [c for c in calls(tmp_path) if c.startswith("sleep")]


def test_a_review_still_running_is_waited_for(tmp_path):
    # Copilot's review usually lands after CI, and nothing it starts can start
    # a sweep, so the sweep waits for it and merges in a later round.
    result, merges = sweep(tmp_path, [pr(1)], {1: [f"APPROVED {OLD}"]}, pending={HEAD: (2, 1)})
    assert result.returncode == 0, result.stderr
    assert merges == [merge(1)]
    assert rounds(tmp_path) == 3
    assert sleeps(tmp_path) == ["sleep 30", "sleep 30"]
    assert "Copilot has not finished reviewing #1; looking again in 30s" in result.stdout
    assert "::warning" not in result.stdout


def test_a_review_that_has_not_started_is_waited_for(tmp_path):
    # Copilot's check run can appear after the run that started the sweep has
    # finished: first none, then one running, then its approval.
    (tmp_path / f"absent-{HEAD}").write_text("2\n")
    result, merges = sweep(tmp_path, [pr(1)], {}, pending={HEAD: (1, 1)})
    assert result.returncode == 0, result.stderr
    assert merges == [merge(1)]
    assert rounds(tmp_path) == 4


def test_a_review_that_never_starts_is_given_up_on(tmp_path):
    (tmp_path / f"absent-{HEAD}").write_text("99\n")
    result, merges = sweep(tmp_path, [pr(1)], {}, wait=60)
    assert result.returncode == 0, result.stderr
    assert merges == []
    assert rounds(tmp_path) == 3


def test_a_pr_ready_while_waiting_merges_in_that_round(tmp_path):
    # Every round goes over every PR, not only the one being waited for, and
    # a PR merged in one round is not tried again in the next.
    result, merges = sweep(
        tmp_path,
        [pr(1), pr(2, sha=OLD)],
        {1: [f"APPROVED {HEAD}"], 2: []},
        pending={OLD: (1, 2)},
    )
    assert result.returncode == 0, result.stderr
    assert merges == [merge(1), merge(2, OLD)]
    assert rounds(tmp_path) == 2


def test_a_pr_not_waited_for_that_becomes_ready_merges_in_a_later_round(tmp_path):
    # #1 is approved but its gates are still running, so it is not pending;
    # #2's review keeps the sweep waiting. Once #1's gates pass, a later round
    # merges it, which only a round over every PR does.
    third = "c" * 40
    (tmp_path / "state-1").write_text("BLOCKED\n")
    (tmp_path / "on-sleep").write_text('echo CLEAN >"$FAKE/state-1"\n')
    result, merges = sweep(
        tmp_path,
        [pr(1), pr(2, sha=third)],
        {1: [f"APPROVED {HEAD}"]},
        pending={third: (3, "-")},
    )
    assert result.returncode == 0, result.stderr
    assert merges == [merge(1)]
    assert rounds(tmp_path) == 4


def test_nothing_running_means_one_round_and_no_sleep(tmp_path):
    # No review running and none approving: nothing to wait for.
    result, merges = sweep(tmp_path, [pr(1), pr(2)], {1: [f"COMMENTED {HEAD}"]})
    assert result.returncode == 0, result.stderr
    assert merges == []
    assert rounds(tmp_path) == 1
    assert sleeps(tmp_path) == []


def test_only_a_pr_it_would_merge_is_waited_for(tmp_path):
    # A review running on a draft, a fork or someone else's PR changes nothing.
    result, merges = sweep(
        tmp_path,
        [pr(1, draft=True), pr(2, author="someone"), pr(3, head_repo="someone/fork")],
        {},
        pending={HEAD: (99, "-")},
    )
    assert result.returncode == 0, result.stderr
    assert merges == []
    assert rounds(tmp_path) == 1
    assert "check-runs" not in (tmp_path / "calls").read_text()


def test_the_wait_stops_at_its_limit_without_merging(tmp_path):
    result, merges = sweep(tmp_path, [pr(1)], {}, pending={HEAD: (99, "-")}, wait=60)
    assert result.returncode == 0, result.stderr
    assert merges == []
    assert rounds(tmp_path) == 3
    assert sleeps(tmp_path) == ["sleep 30", "sleep 30"]
    assert "::notice::Copilot has not finished reviewing #1 after 60s" in result.stdout


def test_a_failed_check_run_lookup_warns_and_does_not_wait(tmp_path):
    result, merges = sweep(
        tmp_path,
        [pr(1), pr(2)],
        {2: [f"APPROVED {HEAD}"]},
        pending={HEAD: (99, "-")},
        broken=("checkruns-fail",),
    )
    assert result.returncode == 1
    assert merges == [merge(2)]
    assert "::warning::#1: could not tell whether Copilot is still reviewing it" in result.stdout
    assert rounds(tmp_path) == 1
    assert sleeps(tmp_path) == []


def test_the_check_run_lookup_names_copilots_review(tmp_path):
    sweep(tmp_path, [pr(1)], {})
    assert any(
        (
            f"api repos/{REPO}/commits/{HEAD}/check-runs"
            "?check_name=copilot-pull-request-reviewer&per_page=100"
        )
        in c
        for c in calls(tmp_path)
    )


def test_an_approval_landing_between_the_two_reads_still_merges(tmp_path):
    # The reviews read stale, then the check run reads completed: the sweep
    # reads the reviews again rather than leave it for the hourly schedule.
    (tmp_path / f"race-{HEAD}").write_text("1\n")
    result, merges = sweep(tmp_path, [pr(1)], {1: []})
    assert result.returncode == 0, result.stderr
    assert merges == [merge(1)]
    assert rounds(tmp_path) == 1
    assert sleeps(tmp_path) == []


def test_the_limit_counts_the_api_calls_and_caps_the_last_sleep(tmp_path):
    # Each gh call takes 7s here, so a round of 3 calls takes 21s: the wait
    # ends by the clock, and a sleep only fills what is left. The round after
    # the last sleep may run past the limit, by one round at most.
    (tmp_path / "api-seconds").write_text("7\n")
    result, merges = sweep(tmp_path, [pr(1)], {}, pending={HEAD: (99, "-")}, wait=100)
    assert result.returncode == 0, result.stderr
    assert merges == []
    assert sleeps(tmp_path) == ["sleep 30", "sleep 21"]
    assert "::notice::Copilot has not finished reviewing #1 after 121s" in result.stdout


def test_the_job_timeout_covers_the_wait(workflow):
    job = workflow["jobs"]["sweep"]
    env = job["steps"][0]["env"]
    assert int(env["WAIT_SECONDS"]) + 5 * 60 <= job["timeout-minutes"] * 60
