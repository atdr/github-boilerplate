#!/usr/bin/env bash
# Applies the repository settings in STANDARDS.md to a GitHub repo: merge
# rules, security features, the default workflow token, the main ruleset, the
# release tag ruleset, the Actions policy that lets auto-merge.yml run on
# pull_request_target, and the deployment environments its workflows publish
# from.
#
# Usage: scripts/configure.sh <owner/repo> [--apply|--diff]
#
# What a repo needs is read from its own workflows, not from which overlay it
# was built from: each gate where it has that gate's workflow, Actions may open
# PRs where it runs release-please, and only the publishing environments it
# names.
#
# The settings themselves are data in settings/, and STANDARDS.md says why
# each has its value. This script only sends them.
#
# Prints what it would change, and changes nothing, unless --apply is given.
# --diff compares what is live with what --apply would send: the merge and
# Actions settings, Dependabot alerts and security updates, and the branch
# policy of each publishing environment the workflows name. In a public repo
# also the main ruleset (scripts/ruleset-drift.jq says what counts), the
# release tag ruleset, the auto-merge Actions policy, secret scanning, push
# protection, private vulnerability reporting and CodeQL default setup. It
# reports classic branch protection too, which the ruleset does not replace.
# Any drift exits 1, and a read that fails aborts, since it says nothing about
# the setting. In a public repo it then notes each part of the repository
# profile that is missing, without failing.
# Actions may open PRs only in a repo whose workflows run release-please.
# Needs an authenticated gh. Written for bash 3.2 (macOS's stock /bin/bash).

set -euo pipefail

usage() {
	echo "usage: $0 <owner/repo> [--apply|--diff]" >&2
	exit 2
}

# At most one option: --apply --diff together would silently drop --diff and
# change a live repo where a comparison was meant. An empty mode is not a mode.
[ $# -ge 1 ] && [ $# -le 2 ] || usage
repo=$1
mode=${2:-}
[ $# -eq 1 ] || [ "$mode" = --apply ] || [ "$mode" = --diff ] || usage

here=$(cd "$(dirname "$0")/.." && pwd)
settings=$here/settings

# Each tracked key whose live value differs, as `key: live -> tracked`.
drift() {
	local endpoint=$1 file=$2
	gh api "$endpoint" | jq -r --slurpfile want "$file" '
		. as $live | $want[0] | to_entries[]
		| select($live[.key] != .value)
		| "  \(.key): \($live[.key]) -> \(.value)"'
}

# The id of the repo's ruleset of this name, one line each should several share
# it; empty where the repo has none.
ruleset_ids() {
	# includes_parents=false: an organization ruleset of the same name is
	# listed too by default, and can't be updated through the repo.
	gh api --paginate "repos/$repo/rulesets?includes_parents=false" \
		--jq ".[] | select(.name == \"$1\") | .id"
}

# The release tag ruleset's id, found by its name in settings/ruleset-tags.json.
tag_ruleset_id() {
	ruleset_ids "$(jq -r .name "$settings/ruleset-tags.json")"
}

# Where the main ruleset differs from $main_ruleset, which --apply would send,
# as `key: live -> tracked` lines, or one line where it is missing. Should two
# share the name, that is drift in itself, since GitHub enforces both, and the
# first is compared. `|| return` as in tag_ruleset_drift.
main_ruleset_drift() {
	local ids count
	ids=$(ruleset_ids main) || return
	if [ -z "$ids" ]; then
		echo "  ruleset main: missing -> $(required_checks)"
		return
	fi
	count=$(printf '%s\n' "$ids" | wc -l | tr -d ' ')
	[ "$count" -eq 1 ] || echo "  ruleset main: $count rulesets of that name -> 1"
	gh api "repos/$repo/rulesets/${ids%%$'\n'*}" |
		jq -r --argjson want "$main_ruleset" -f "$here/scripts/ruleset-drift.jq"
}

# What the main ruleset requires, from $gates.
required_checks() {
	if [ -n "$gates" ]; then
		echo "requires: $(printf '%s' "$gates" | paste -sd, - | sed 's/,/, /g')"
	else
		echo "requires no status checks: no workflow reports a gate"
	fi
}

# Stops where a security feature could not be read. GitHub answers 404 or 403
# to a caller without admin access, so neither is ever taken for off by itself.
security_unreadable() {
	echo "could not read $repo's $1 (it needs admin access; without it GitHub answers 404 or 403):" >&2
	cat "$api_error" >&2
	exit 1
}

# Prints a security feature's line unless its live state is the tracked one.
security_line() {
	[ "$2" = "$3" ] || echo "  $1: $2 -> $3"
}

# "enabled" or "disabled" from the `enabled` flag in $security_file, and
# "paused" where Dependabot has paused itself. An answer without the flag fails.
enabled_state() {
	jq -r 'if (.enabled | type) != "boolean" then error("no enabled flag in GitHub\u0027s answer")
		elif .enabled and .paused == true then "paused"
		elif .enabled then "enabled" else "disabled" end' "$security_file"
}

# Each security feature --apply switches on whose live state is anything else,
# as `feature: live -> tracked` lines. The two Dependabot ones in every repo,
# the rest only in a public one. Any answer but the one that means off aborts:
# called in $(...), where the exit ends the substitution with an error and
# set -e then stops the script.
security_drift() {
	local live
	# On answers 204 and off 404. Only the message tells off from no access,
	# which answers "Not Found".
	live=enabled
	if ! gh api "repos/$repo/vulnerability-alerts" --silent 2>"$api_error"; then
		grep 'Vulnerability alerts are disabled.*HTTP 404' "$api_error" >/dev/null ||
			security_unreadable "Dependabot alerts"
		live=disabled
	fi
	security_line "dependabot alerts" "$live" enabled
	if gh api "repos/$repo/automated-security-fixes" >"$security_file" 2>"$api_error"; then
		live=$(enabled_state) || exit 1
	elif grep 'HTTP 404' "$api_error" >/dev/null; then
		# Documented as off, and the read above has just shown admin access.
		live=disabled
	else
		security_unreadable "Dependabot security updates"
	fi
	# Paused after 90 days with a Dependabot PR nobody touched. They stay
	# enabled, so --apply may not wake them.
	[ "$live" != paused ] ||
		live="paused by Dependabot until someone merges or closes one of its PRs"
	security_line "dependabot security updates" "$live" enabled
	[ "$visibility" = public ] || return 0

	gh api "repos/$repo" >"$security_file" 2>"$api_error" ||
		security_unreadable "secret scanning settings"
	jq -r --slurpfile want "$settings/security-public.json" '
		(.security_and_analysis // {}) as $live
		| $want[0].security_and_analysis | to_entries[]
		| ($live[.key].status // "unreadable without admin access") as $status
		| select($status != .value.status)
		| "  \(.key): \($status) -> \(.value.status)"' "$security_file" || exit 1

	gh api "repos/$repo/private-vulnerability-reporting" >"$security_file" 2>"$api_error" ||
		security_unreadable "private vulnerability reporting"
	live=$(enabled_state) || exit 1
	security_line "private vulnerability reporting" "$live" enabled

	gh api "repos/$repo/code-scanning/default-setup" >"$security_file" 2>"$api_error" ||
		security_unreadable "CodeQL default setup"
	live=$(jq -r '.state // error("no state in GitHub\u0027s answer")' "$security_file") || exit 1
	# GitHub gives advanced setup, a CodeQL workflow of the repo's own, no
	# state of its own. Named because default setup disables that workflow. One
	# this cannot find, called from another repo say, would stop working too.
	if [ "$live" = not-configured ]; then
		if [ -n "$codeql_workflows" ]; then
			live="$live, and --apply would disable the repo's own CodeQL workflow (${codeql_workflows# })"
		else
			live="$live (no CodeQL workflow found here; if one in another repo scans this one, --apply would stop it)"
		fi
	fi
	security_line "codeql default setup" "$live" configured
}

# Where the tag ruleset differs from settings/ruleset-tags.json, as
# `key: live -> tracked` lines, or one line where it is missing. Compared on
# what the file sets: target, enforcement, the tags it covers, bypass actors
# and which rules it has. GitHub leaves bypass_actors out for a caller who
# can't edit the ruleset, so an absent list is reported as unreadable, never
# as the empty one tracked. `|| return` because a failed read inside $(...)
# would otherwise read as a missing ruleset.
tag_ruleset_drift() {
	local id name
	name=$(jq -r .name "$settings/ruleset-tags.json")
	id=$(tag_ruleset_id) || return
	if [ -z "$id" ]; then
		echo "  ruleset $name: missing -> $(jq -r '.conditions.ref_name.include | join(", ")' \
			"$settings/ruleset-tags.json")"
		return
	fi
	gh api "repos/$repo/rulesets/$id" | jq -r --arg name "$name" \
		--slurpfile want "$settings/ruleset-tags.json" '
		def shape: {target, enforcement,
			include: (.conditions.ref_name.include // [] | sort),
			exclude: (.conditions.ref_name.exclude // [] | sort),
			bypass_actors: (if has("bypass_actors") then .bypass_actors
				else "unreadable without admin access" end),
			rules: ([.rules[]?.type] | sort)};
		shape as $live | $want[0] | shape | to_entries[]
		| select($live[.key] != .value)
		| "  ruleset \($name) \(.key): \($live[.key] | tojson) -> \(.value | tojson)"'
}

# The repository Actions policy that lets auto-merge.yml run on
# pull_request_target, which GitHub blocks by default in public repos, found by
# its name in settings/actions-policy-auto-merge.json. Sent to every public
# repo, so it is already there when the PR adding auto-merge.yml merges; it
# covers only that path, so it does nothing where the file is absent. The
# default block does not apply to private repos. A public repo whose
# auto-merge.yml runs on any other event too gets none, and loses one it has,
# since a policy allowing only pull_request_target would stop those runs.
auto_merge_policy_file=$settings/actions-policy-auto-merge.json

# The policy's id, empty where the repo has none. The list answers an object
# whose policies array holds each policy without its conditions or rules.
# Only the first, should two share the name. Cut in the shell, not with head,
# which would stop reading early and break the pipe under pipefail.
auto_merge_policy_id() {
	local ids name
	name=$(jq -r .name "$auto_merge_policy_file")
	ids=$(gh api --paginate "repos/$repo/actions/policies" \
		--jq ".policies[] | select(.name == \"$name\") | .id") || return
	printf '%s\n' "${ids%%$'\n'*}"
}

# Where the policy differs from the settings file, as `key: live -> tracked`
# lines, or one line where it is missing. Compared on what the file sets:
# enforcement, the workflows it covers and its rules. `|| return` because a
# failed read inside $(...) would otherwise read as a missing policy.
auto_merge_policy_drift() {
	local id name
	name=$(jq -r .name "$auto_merge_policy_file")
	id=$(auto_merge_policy_id) || return
	if [ -z "$id" ]; then
		echo "  actions policy $name: missing ->" \
			"$(jq -r '.rules[].parameters.allowed_events | join(", ")' "$auto_merge_policy_file") for" \
			"$(jq -r '.conditions.workflow_path.include | join(", ")' "$auto_merge_policy_file")"
		return
	fi
	gh api "repos/$repo/actions/policies/$id" | jq -r --arg name "$name" \
		--slurpfile want "$auto_merge_policy_file" '
		def shape: {enforcement,
			include: (.conditions.workflow_path.include // [] | sort),
			exclude: (.conditions.workflow_path.exclude // [] | sort),
			rules: ([.rules[]? | {type, parameters: ((.parameters // {})
				| map_values(if type == "array" then sort else . end))}] | sort)};
		shape as $live | $want[0] | shape | to_entries[]
		| select($live[.key] != .value)
		| "  actions policy \($name) \(.key): \($live[.key] | tojson) -> \(.value | tojson)"'
}

# One line where the repo still has the policy although its auto-merge.yml
# runs on another event, which the policy blocks.
auto_merge_policy_stale() {
	local id
	id=$(auto_merge_policy_id) || return
	if [ -n "$id" ]; then
		echo "  actions policy $(jq -r .name "$auto_merge_policy_file"): present ->" \
			"removed, since auto-merge.yml runs on events it blocks"
	fi
}

# A repo running release-please lets Actions open PRs, because release-please
# opens its release PR with GITHUB_TOKEN; every other repo keeps it off.
#
# Any doubt aborts rather than guessing: a wrong `false` here would make
# --apply switch the permission off in a repo whose releases need it.
uses_release_please=false
auto_merge_on_other_event=false
workflow_settings=$(mktemp)
repository_settings=$(mktemp)
api_error=$(mktemp)
protection=$(mktemp)
environment_file=$(mktemp)
policies_file=$(mktemp)
security_file=$(mktemp)
trap 'rm -f "$workflow_settings" "$repository_settings" "$api_error" "$protection" \
	"$environment_file" "$policies_file" "$security_file"' EXIT
# Read first: a private repo gets no ruleset, so its gates are never used.
visibility=$(gh api "repos/$repo" --jq .visibility)
# Only a 404 means the repo has no workflows folder. gh prints that error body
# to stdout, so the output only counts when the call succeeded.
if ! workflows=$(gh api "repos/$repo/contents/.github/workflows" --jq '.[].path' 2>"$api_error"); then
	if grep 'HTTP 404' "$api_error" >/dev/null; then
		workflows=
	else
		echo "could not list $repo's workflows:" >&2
		cat "$api_error" >&2
		exit 1
	fi
fi
codeql_workflows=
for path in $workflows; do
	if ! content=$(gh api "repos/$repo/contents/$path" --jq .content); then
		echo "could not read $path in $repo" >&2
		exit 1
	fi
	# Decoded whole and matched with case, not piped into grep -q: under
	# pipefail an early grep exit can SIGPIPE the decoder and read as no match.
	decoded=$(printf '%s' "$content" | base64 --decode)
	# Whether a gate workflow has the job that reports its gate. A job the awk
	# script cannot read for certain prints `?...`; with the gate not found
	# otherwise, stop before changing anything rather than guess either way.
	case "$path" in
	.github/workflows/pull-request.yml | .github/workflows/checks.yml | .github/workflows/ci.yml)
		stem=${path##*/}
		stem=${stem%.yml}
		job_names=$(printf '%s\n' "$decoded" | awk -f "$here/scripts/workflow-job-names.awk")
		case "
$job_names
" in
		*"
$stem gate
"*) gate_jobs="${gate_jobs:-}$stem gate
" ;;
		*"
?"*)
			# Only where the answer is used: a private repo gets no ruleset.
			if [ "$visibility" = public ]; then
				echo "cannot tell whether $path has a job named \"$stem gate\":" >&2
				printf '%s\n' "$job_names" | sed -n 's/^?/  /p' >&2
				echo "Write each job's name: as one line in a block mapping, then rerun." >&2
				exit 1
			fi
			;;
		esac
		;;
	.github/workflows/auto-merge.yml)
		# Read from its top level on:, so an event named only in a comment, a
		# name or a step never counts. A declaration the awk script cannot
		# read prints `?...`; stop rather than guess, since a wrong guess
		# either blocks the workflow or withholds the policy it needs.
		triggers=$(printf '%s\n' "$decoded" | awk -f "$here/scripts/workflow-triggers.awk")
		case "
$triggers
" in
		*"
?"*)
			# Only where the answer is used: a private repo gets no policy.
			if [ "$visibility" = public ]; then
				echo "cannot tell which events $path runs on:" >&2
				printf '%s\n' "$triggers" | sed -n 's/^?/  /p' >&2
				echo "Write on: as one event, a one line list or a block, then rerun." >&2
				exit 1
			fi
			;;
		*)
			# Any event but pull_request_target, which the policy would block.
			if printf '%s\n' "$triggers" | grep -vx pull_request_target >/dev/null; then
				auto_merge_on_other_event=true
			fi
			;;
		esac
		;;
	esac
	if printf '%s\n' "$decoded" |
		grep -E "^[[:space:]]*(-[[:space:]]+)?uses:[[:space:]]*[\"']?github/codeql-action/analyze@" >/dev/null; then
		codeql_workflows="$codeql_workflows $path"
	fi
	all_workflows="${all_workflows:-}$decoded
"
done
case "${all_workflows:-}" in
*googleapis/release-please-action*) uses_release_please=true ;;
esac

# A repo whose owner commits straight to the default branch on purpose says so
# by committing .github/admin-bypass; the ruleset then lets the admin role
# bypass it (scripts/ruleset.jq). As above, only a 404 means no.
admin_bypass=false
if gh api "repos/$repo/contents/.github/admin-bypass" --silent 2>"$api_error"; then
	admin_bypass=true
elif ! grep 'HTTP 404' "$api_error" >/dev/null; then
	echo "could not check $repo for .github/admin-bypass:" >&2
	cat "$api_error" >&2
	exit 1
fi
if [ "$uses_release_please" = true ]; then
	jq -s '.[0] * .[1]' "$settings/actions-workflow.json" \
		"$settings/actions-workflow-release-please.json" >"$workflow_settings"
else
	cp "$settings/actions-workflow.json" "$workflow_settings"
fi

# A gate is required only where the repo has the workflow that reports it:
# `<stem> gate` comes from a job named exactly that in
# .github/workflows/<stem>.yml, and a ruleset requiring a check no job reports
# would block every merge. A workflow with that file name but no such job (a
# repo's own ci.yml, say) is reported in $gateless and requires nothing. A repo
# with no gate (a template whose workflows must also run in the repos made from
# it) keeps the rest of the ruleset. scripts/ruleset.jq does the cut.
gates=
gateless=
for stem in pull-request checks ci; do
	case "
${gate_jobs:-}
" in
	*"
$stem gate
"*) gates="$gates$stem gate
" ;;
	*)
		case "
$workflows
" in
		*"
.github/workflows/$stem.yml
"*) gateless="$gateless$stem.yml
" ;;
		esac
		;;
	esac
done

# Auto-merge only where the main ruleset requires at least one gate: with
# nothing required, auto-merge merges a Dependabot PR at once, before any
# check has run. That rules out private repos (GitHub Free gives them no
# ruleset) and any repo with none of the gate workflows.
if [ "$visibility" = public ] && [ -n "$gates" ]; then
	auto_merge=true
else
	auto_merge=false
fi
needs_auto_merge_policy=false
drops_auto_merge_policy=false
if [ "$visibility" = public ]; then
	if [ "$auto_merge_on_other_event" = true ]; then
		drops_auto_merge_policy=true
	else
		needs_auto_merge_policy=true
	fi
fi

# The main ruleset for this repo, which --apply sends and --diff compares. The
# Copilot review rule only where the Copilot auto-merge pilot runs
# (scripts/ruleset.jq).
copilot_review=false
case "
$workflows
" in
*"
.github/workflows/copilot-auto-merge.yml
"*) copilot_review=true ;;
esac
main_ruleset=$(jq -c --arg gates "$gates" --arg admin_bypass "$admin_bypass" \
	--arg copilot_review "$copilot_review" \
	-f "$here/scripts/ruleset.jq" "$settings/ruleset-main.json")

jq --argjson auto_merge "$auto_merge" '. + {allow_auto_merge: $auto_merge}' \
	"$settings/repository.json" >"$repository_settings"

# Classic branch protection on the default branch, left in $protection.
# GitHub enforces it alongside the ruleset, not instead of it, so one that
# still requires checks the workflows no longer report blocks every merge
# however the ruleset reads. A 404 means the branch has none, and private
# repos on GitHub Free cannot have it at all; anything else aborts. Called
# directly, never in $(...), so that the exit stops the script.
default_branch=$(gh api "repos/$repo" --jq .default_branch)
# A branch name may hold `#`, `?`, `;` or `$`, so it goes into a path encoded:
# unencoded, `release#1` would end the path at the `#` and its 404 would read
# as no protection. `/` stays as is, which is how the branches API takes it.
protection_endpoint=repos/$repo/branches/$(jq -rn --arg b "$default_branch" '$b | @uri | gsub("%2F"; "/")')/protection
has_classic_protection() {
	if gh api "$protection_endpoint" >"$protection" 2>"$api_error"; then
		return 0
	fi
	if grep -e 'HTTP 404' -e 'Upgrade to GitHub Pro' "$api_error" >/dev/null; then
		return 1
	fi
	echo "could not read $repo's branch protection:" >&2
	cat "$api_error" >&2
	exit 1
}
protection_summary() {
	jq -r '(.required_status_checks.contexts // [])
		| if length == 0 then "no status checks" else "requires " + join(", ") end' "$protection"
}

# Publishing environments. npm-release and pypi-release are limited to main,
# with `main` their only branch policy: the workflows add no check of their
# own, so that policy alone stops a workflow on another branch minting the
# publishing token. npm-prerelease is dispatched by hand from any branch a beta
# is built from, so it is left open. pypi is what pypi-release was called
# before 3.0.0, for a repo that has not moved yet. Only the environments the
# repo's workflows name: a repo that publishes nowhere gets none.
#
# Every environment the workflows' jobs name, in any form a job can declare it
# (see the awk program). Matched as whole lines below, so npm-release never
# matches npm-prerelease, and in lower case, since GitHub's environment names
# ignore case.
environments=$(printf '%s\n' "${all_workflows:-}" | awk -f "$here/scripts/workflow-environments.awk" |
	tr '[:upper:]' '[:lower:]')
names_environment() {
	case "
$environments
" in
	*"
$1
"*) return 0 ;;
	esac
	return 1
}

# The environment, left in $environment_file. Returns 1 where it does not
# exist; any other error aborts. Called directly, never in $(...), so that the
# exit stops the script.
read_environment() {
	if gh api "repos/$repo/environments/$1" >"$environment_file" 2>"$api_error"; then
		return 0
	fi
	if grep 'HTTP 404' "$api_error" >/dev/null; then
		return 1
	fi
	echo "could not read $repo's $1 environment:" >&2
	cat "$api_error" >&2
	exit 1
}

# The environment's branch policies as `<id> <type>:<name>` lines, left in
# $policies_file; a policy with no type reads `untyped:<name>`, since a tag
# can be named main too. GitHub answers 404 where the environment is missing or not
# limited to custom policies, and either way it has none; any other error
# aborts. Called directly, as above.
read_branch_policies() {
	if gh api --paginate "repos/$repo/environments/$1/deployment-branch-policies" \
		--jq '.branch_policies[] | "\(.id) \(.type // "untyped"):\(.name)"' >"$policies_file" 2>"$api_error"; then
		return 0
	fi
	: >"$policies_file"
	if grep 'HTTP 404' "$api_error" >/dev/null; then
		return 0
	fi
	echo "could not read $repo's $1 branch policies:" >&2
	cat "$api_error" >&2
	exit 1
}

# Appends a line to $environment_drift where the environment is not what it
# should be: for main, present and limited to exactly `branch:main`; for any,
# merely present.
check_environment() {
	local name=$1 limit=$2 live want=branch:main
	[ "$limit" = main ] || want="any branch"
	if ! read_environment "$name"; then
		live=missing
	elif [ "$limit" != main ]; then
		return 0
	else
		live=$(jq -r '.deployment_branch_policy
			| if . == null then "any branch"
			elif .protected_branches then "protected branches"
			elif .custom_branch_policies then "custom"
			else "any branch" end' "$environment_file")
		if [ "$live" = custom ]; then
			read_branch_policies "$name"
			live=$(cut -d' ' -f2- "$policies_file" | sort | paste -sd, - | sed 's/,/, /g')
			live=${live:-no branch}
		fi
	fi
	[ "$live" = "$want" ] ||
		environment_drift="${environment_drift}  environment $name: $live -> $want
"
}

# Notes on the repository profile (STANDARDS.md, Repository profile), one
# `note:` line for each part a public repo is missing. Advice, not drift: the
# words are the owner's to write and GitHub has no API for the social preview,
# so --apply could not fix any of it, and none of it changes the exit status.
# A read that fails says so on stderr and skips that part, never failing --diff.
profile_notes() {
	[ "$visibility" = public ] || return 0
	local about description homepage own topics custom readme banner
	banner=.github/social/social-preview-banner.png
	if about=$(gh api "repos/$repo" --jq '[.description // "", .homepage // "", (.topics // [] | length)] | @tsv'); then
		description=$(printf '%s' "$about" | cut -f1)
		homepage=$(printf '%s' "$about" | cut -f2)
		topics=$(printf '%s' "$about" | cut -f3)
		[ -n "$description" ] || echo "note: no description"
		if [ "${topics:-0}" -lt 5 ] || [ "${topics:-0}" -gt 10 ]; then
			echo "note: ${topics:-0} topics, STANDARDS.md asks for 5 to 10"
		fi
		# GitHub matches owner and repo names in any case.
		own=$(printf '%s' "https://github.com/$repo" | tr '[:upper:]' '[:lower:]')
		case "$(printf '%s' "$homepage" | tr '[:upper:]' '[:lower:]')" in
		"$own" | "$own/")
			echo "note: homepage is the repo's own URL; use its registry page or docs site, or leave it empty"
			;;
		"")
			if names_environment npm-release || names_environment pypi-release ||
				names_environment pypi; then
				echo "note: no homepage, though it publishes a package; use its registry page"
			fi
			;;
		esac
	else
		echo "note: could not read $repo's About box" >&2
	fi
	# shellcheck disable=SC2016 # $owner and $name are GraphQL variables.
	if custom=$(gh api graphql -f owner="${repo%%/*}" -f name="${repo#*/}" \
		-f query='query($owner: String!, $name: String!) { repository(owner: $owner, name: $name) { usesCustomOpenGraphImage } }' \
		--jq .data.repository.usesCustomOpenGraphImage); then
		[ "$custom" = true ] ||
			echo "note: no custom social preview; upload one under Settings, General, Social preview"
	else
		echo "note: could not check $repo's social preview" >&2
	fi
	# Only a 404 means there is no README; any other failure is unknown.
	if readme=$(gh api "repos/$repo/readme" --jq .content 2>"$api_error"); then
		case "$(printf '%s' "$readme" | base64 --decode)" in
		*"$banner"*) ;;
		*) echo "note: README does not open with the banner at $banner" ;;
		esac
	elif grep 'HTTP 404' "$api_error" >/dev/null; then
		echo "note: no README"
	else
		echo "note: could not read $repo's README" >&2
	fi
}

if [ "$mode" = --diff ]; then
	# Command substitution drops trailing newlines, so print each part rather
	# than concatenating them.
	repository=$(drift "repos/$repo" "$repository_settings")
	workflow=$(drift "repos/$repo/actions/permissions/workflow" "$workflow_settings")
	classic=
	if has_classic_protection; then
		classic="  classic branch protection on $default_branch ($(protection_summary)) -> none, the ruleset replaces it"
	fi
	security=$(security_drift)
	# Only in a public repo: GitHub Free has no rulesets for private ones.
	main=
	tags=
	if [ "$visibility" = public ]; then
		main=$(main_ruleset_drift)
		tags=$(tag_ruleset_drift)
	fi
	policy=
	if [ "$needs_auto_merge_policy" = true ]; then
		policy=$(auto_merge_policy_drift)
	elif [ "$drops_auto_merge_policy" = true ]; then
		policy=$(auto_merge_policy_stale)
	fi
	environment_drift=
	for name in npm-release pypi-release pypi; do
		if names_environment "$name"; then
			check_environment "$name" main
		fi
	done
	if names_environment npm-prerelease; then
		check_environment npm-prerelease any
	fi
	if [ -n "$repository$workflow$security$classic$main$tags$policy$environment_drift" ]; then
		echo "$repo differs from settings/ (live -> tracked):"
		[ -z "$repository" ] || echo "$repository"
		[ -z "$workflow" ] || echo "$workflow"
		[ -z "$security" ] || echo "$security"
		[ -z "$classic" ] || echo "$classic"
		[ -z "$main" ] || echo "$main"
		[ -z "$tags" ] || echo "$tags"
		[ -z "$policy" ] || echo "$policy"
		[ -z "$environment_drift" ] || printf '%s' "$environment_drift"
		profile_notes
		exit 1
	fi
	echo "$repo matches settings/ (release-please: $uses_release_please)"
	profile_notes
	exit 0
fi

run() {
	if [ "$mode" = --apply ]; then
		"$@"
	else
		printf 'would run:'
		printf ' %q' "$@"
		printf '\n'
	fi
}

# Sends a publishing environment. For main: limited to custom branch policies,
# with `main` the only one. Any other, added in the UI say, is deleted, since
# its branches could otherwise mint the publishing token.
environment() {
	local name=$1 limit=$2 id rule verb=removes
	if [ "$limit" != main ]; then
		run gh api -X PUT "repos/$repo/environments/$name" --silent
		return
	fi
	run gh api -X PUT "repos/$repo/environments/$name" --silent --input - <<'JSON'
{"deployment_branch_policy": {"protected_branches": false, "custom_branch_policies": true}}
JSON
	[ "$mode" = --apply ] || verb="would remove"
	read_branch_policies "$name"
	if grep ' untyped:' "$policies_file" >/dev/null; then
		echo "$name has a branch policy GitHub reports with no type, so it could be a branch or a tag; check it in the repo's environment settings" >&2
		exit 1
	fi
	# main first, so a failure part way never leaves main unable to publish.
	if ! grep ' branch:main$' "$policies_file" >/dev/null; then
		run gh api -X POST "repos/$repo/environments/$name/deployment-branch-policies" \
			--silent -f name=main -f type=branch
	fi
	# Read on fd 3, so that nothing run in the loop can consume the list.
	while read -r id rule <&3; do
		[ "$rule" != branch:main ] || continue
		echo "$name: $verb branch policy $rule (only main may publish)"
		run gh api -X DELETE "repos/$repo/environments/$name/deployment-branch-policies/$id" --silent
	done 3<"$policies_file"
}

echo "$repo is $visibility"

# Auto-merge is switched on only after the ruleset that gates it is in place
# (below), so a failure in between never leaves it on with nothing required.
if [ "$auto_merge" = true ]; then
	run gh api -X PATCH "repos/$repo" --silent --input "$settings/repository.json"
else
	run gh api -X PATCH "repos/$repo" --silent --input "$repository_settings"
fi
echo "auto-merge: $auto_merge (Dependabot's patch and minor bumps merge themselves only if so)"
echo "runs release-please: $uses_release_please (Actions may open PRs only if so)"
run gh api -X PUT "repos/$repo/actions/permissions/workflow" --silent \
	--input "$workflow_settings"

run gh api -X PUT "repos/$repo/vulnerability-alerts" --silent
run gh api -X PUT "repos/$repo/automated-security-fixes" --silent

if [ "$visibility" = public ]; then
	run gh api -X PATCH "repos/$repo" --silent --input "$settings/security-public.json"
	run gh api -X PUT "repos/$repo/private-vulnerability-reporting" --silent
	run gh api -X PATCH "repos/$repo/code-scanning/default-setup" --silent \
		-f state=configured

	required_checks
	for file in $gateless; do
		echo "not required: no job in $file reports \"${file%.yml} gate\""
	done
	if [ "$admin_bypass" = true ]; then
		echo "admins may bypass the ruleset: the repo commits .github/admin-bypass"
	fi
	if [ "$copilot_review" = true ]; then
		echo "requests a Copilot review on every push: the repo has copilot-auto-merge.yml"
	fi
	existing=$(ruleset_ids main)
	if [ -n "$existing" ]; then
		run gh api -X PUT "repos/$repo/rulesets/$existing" --silent --input - <<<"$main_ruleset"
	else
		run gh api -X POST "repos/$repo/rulesets" --silent --input - <<<"$main_ruleset"
	fi
	# Release tags: no one may move or delete a v*.*.* tag once it exists.
	# Creating one stays open, since release-please creates it with
	# GITHUB_TOKEN; floating tags such as v1, and build-* or prerelease/*,
	# stay free. .github/admin-bypass is not honoured here: it exists so the
	# owner can commit to the default branch, which never needs a release tag
	# moved, and a bypass would leave the tags callers pin as movable as
	# before. A botched release gets a new version instead.
	existing=$(tag_ruleset_id)
	echo "protects release tags: no update, force push or deletion of" \
		"$(jq -r '.conditions.ref_name.include | join(", ")' "$settings/ruleset-tags.json")"
	if [ -n "$existing" ]; then
		run gh api -X PUT "repos/$repo/rulesets/$existing" --silent \
			--input "$settings/ruleset-tags.json"
	else
		run gh api -X POST "repos/$repo/rulesets" --silent \
			--input "$settings/ruleset-tags.json"
	fi
	# The policy before auto-merge goes on, so no auto-merge run starts while
	# GitHub still blocks its event. Updated in place where it exists, so
	# rerunning never adds a second one.
	if [ "$needs_auto_merge_policy" = true ]; then
		echo "allows pull_request_target for .github/workflows/auto-merge.yml:" \
			"Actions policy \"$(jq -r .name "$auto_merge_policy_file")\""
		existing=$(auto_merge_policy_id)
		if [ -n "$existing" ]; then
			run gh api -X PUT "repos/$repo/actions/policies/$existing" --silent \
				--input "$auto_merge_policy_file"
		else
			run gh api -X POST "repos/$repo/actions/policies" --silent \
				--input "$auto_merge_policy_file"
		fi
	elif [ "$drops_auto_merge_policy" = true ]; then
		existing=$(auto_merge_policy_id)
		if [ -n "$existing" ]; then
			echo "removes Actions policy \"$(jq -r .name "$auto_merge_policy_file")\":" \
				"auto-merge.yml runs on events it blocks"
			run gh api -X DELETE "repos/$repo/actions/policies/$existing" --silent
		fi
	fi
	if [ "$auto_merge" = true ]; then
		run gh api -X PATCH "repos/$repo" --silent -F allow_auto_merge=true
	fi
	case "$gates" in
	*"pull-request gate"*"checks gate"*"ci gate"*) ;;
	*)
		# The gates come from the workflows on the default branch, so a PR
		# that adds one is not required until it merges.
		echo "only gates whose workflow is on $default_branch are required: if a" \
			"PR adds one, rerun --apply after it merges"
		;;
	esac
	# Left in place rather than deleted: it can hold settings the ruleset does
	# not, and removing it is the owner's call.
	if has_classic_protection; then
		echo "warning: $default_branch also has classic branch protection" \
			"($(protection_summary)). GitHub enforces both, so a check it requires" \
			"that no workflow reports blocks every merge. Once the ruleset covers" \
			"it, remove it with:" >&2
		# Quoted with %q, so the line is safe to paste whatever the name holds.
		printf '  gh api -X DELETE %q\n' "$protection_endpoint" >&2
	fi
else
	# GitHub Free has no rulesets, branch protection, secret scanning or
	# private vulnerability reporting for private repos.
	echo "skipped for a private repo on GitHub Free: secret scanning, private" \
		"vulnerability reporting, code scanning, the main and release tag rulesets"
fi

if names_environment npm-release; then
	environment npm-release main
	echo "then on npmjs.com: add a trusted publisher for publish-release.yml" \
		"(environment npm-release)"
fi
if names_environment npm-prerelease; then
	environment npm-prerelease any
	echo "then on npmjs.com: add a trusted publisher for publish-prerelease.yml" \
		"(environment npm-prerelease)"
fi
if names_environment pypi-release; then
	environment pypi-release main
	echo "then on pypi.org: add a trusted publisher for publish-release.yml" \
		"(environment pypi-release)"
fi
if names_environment pypi; then
	environment pypi main
	echo "then on pypi.org: add a trusted publisher for release-please.yml" \
		"(environment pypi)"
fi

# No API sets or reports either of these (STANDARDS.md, Repository settings).
echo "then on github.com, if Copilot reviews the repo's PRs: under Settings, Copilot," \
	"Code review, let Copilot approve PRs, but not count toward merge requirements"
echo "and add the CODECOV_TOKEN secret if the repo reports coverage"
[ "$mode" = --apply ] || echo "dry run: nothing changed. Rerun with --apply."
