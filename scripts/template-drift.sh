#!/usr/bin/env bash
# Reports how a repository's copied template files differ from the template at
# the version the repository pins, and which template files have changed between
# that version and this checkout. Changes nothing in either repository.
#
# Usage: scripts/template-drift.sh <dir|owner/repo> [--overlay <name>] [--at <ref>] [--diff]
#
# A directory is read as it stands, uncommitted edits included. Anything else
# is taken as a GitHub repository, whose default branch is cloned into a
# temporary directory.
# --overlay  core, node, python or tex, instead of working it out from the
#            workflows the repo calls.
# --at       the release or commit to compare with, instead of the pinned one.
# --diff     also print the differences, not only the list of files.
#
# Exits 0 when every copied file matches the template at the pinned version, 1
# when any differs or is absent, 2 on a usage error, and 3 when no comparison
# could be made. Template changes since the pin do not affect the exit code.
# apply.sh does the rendering. Written for bash 3.2 (macOS's stock /bin/bash).

set -euo pipefail

work=
answered=
# With set -e a command that fails ends the script with its own status, which
# could be 1 or 2. Only an exit that sets $answered may use those.
finish() {
	status=$?
	[ -z "$work" ] || rm -rf "$work"
	[ -n "$answered" ] || status=3
	exit "$status"
}
trap finish EXIT

usage() {
	echo "usage: $0 <dir|owner/repo> [--overlay <core|node|python|tex>] [--at <ref>] [--diff]" >&2
	answered=1
	exit 2
}

fail() {
	printf '%s\n' "$@" >&2
	exit 3
}

source=
overlay=
at=
show_diff=
while [ $# -gt 0 ]; do
	case "$1" in
	--overlay | --at)
		[ $# -ge 2 ] && [ -n "$2" ] || usage
		if [ "$1" = --at ]; then at=$2; else overlay=$2; fi
		shift
		;;
	--diff) show_diff=1 ;;
	-* | '') usage ;;
	*)
		[ -z "$source" ] || usage
		source=$1
		;;
	esac
	shift
done
case "$overlay" in '' | core | node | python | tex) ;; *) usage ;; esac
if [ ! -d "$source" ] && ! [[ $source =~ ^[A-Za-z0-9-]+/[A-Za-z0-9._-]+$ ]]; then
	[ -z "$source" ] || echo "$source is neither a directory nor owner/repo" >&2
	usage
fi

here=$(cd "$(dirname "$0")/.." && pwd)
work=$(mktemp -d)

if [ -d "$source" ]; then
	target=$(cd "$source" && pwd)
	slug=$(git -C "$target" remote get-url origin 2>/dev/null |
		sed -nE 's#^.*github\.com(:[0-9]+/|[:/])([^/]+/[^/]+)/?$#\2#p' | sed 's#\.git$##') || true
	# apply.sh would guess from the directory name, and a wrong guess shows up
	# as a difference in every file that holds a placeholder.
	[ -n "$slug" ] || fail "$target has no GitHub origin remote, so the template's owner and repo cannot be filled in"
else
	target=$work/clone
	# The name GitHub has now: a renamed repo still answers to its old one.
	slug=$(gh api "repos/$source" --jq .full_name) || fail "could not read $source from GitHub"
	GIT_TERMINAL_PROMPT=0 git -c credential.helper= -c credential.helper='!gh auth git-credential' \
		clone -q --depth 1 "https://github.com/$slug.git" "$target" || fail "could not clone $slug"
fi

# Every boilerplate workflow the repo calls: file, workflow, ref and the version
# in the comment that follows a commit SHA.
calls=$(
	for file in "$target"/.github/workflows/*.yml "$target"/.github/workflows/*.yaml; do
		[ -f "$file" ] || continue
		sed -nE "s%^[[:space:]]*(-[[:space:]]+)?uses:[[:space:]]*[\"']?atdr/github-boilerplate/\.github/workflows/([^@]+)@([^[:space:]\"']+)[\"']?([[:space:]]+#[[:space:]]*(v[0-9][0-9.]*))?.*%$(basename "$file") \2 \3 \5%p" "$file"
	done
)

if [ -z "$overlay" ]; then
	# Without the reusable- prefix up to 2.x.
	found=$(awk '$2 ~ /^(reusable-)?node-ci\.yml$/ { print "node" } $2 ~ /^(reusable-)?python-ci\.yml$/ { print "python" }' <<<"$calls")
	if grep -qsE '^[^#]*uses:.*atdr/latex-build[/@]' "$target"/.github/workflows/*.y*ml; then
		found="$found tex"
	fi
	found=$(tr -s ' \n' '\n' <<<"$found" | sed '/^$/d' | sort -u)
	if [ "$(grep -c . <<<"$found")" -gt 1 ]; then
		fail "$slug calls the workflows of more than one overlay ($(tr '\n' ' ' <<<"$found" | sed 's/ $//')); choose one with --overlay"
	fi
	overlay=${found:-core}
fi

commit_of() {
	git -C "$here" rev-parse -q --verify "refs/tags/$1^{commit}" ||
		git -C "$here" rev-parse -q --verify "$1^{commit}"
}
version_at() {
	git -C "$here" show "$1:.release-please-manifest.json" | jq -r '."."'
}
# The release tag for a commit, or its short SHA between releases.
name_of() {
	git -C "$here" describe --tags --exact-match --match 'v[0-9]*' "$1" 2>/dev/null ||
		git -C "$here" rev-parse --short "$1"
}
missing_ref() {
	fail "$1 is not in $here. Fetch it, then run this again:" \
		"  git -C $here fetch --tags https://github.com/atdr/github-boilerplate main"
}

notes=()
base=
if [ -n "$at" ]; then
	base=$(commit_of "$at") || missing_ref "$at"
else
	[ -n "$calls" ] || fail \
		"$slug calls no atdr/github-boilerplate workflow, so there is no pinned version to compare with." \
		"Name the version its files were copied from with --at, for example --at v1.0.0."
	versions=
	unversioned=
	while read -r file _ ref comment; do
		if [[ $ref =~ ^(v[0-9][0-9.]*|[0-9a-f]{40})$ ]]; then
			commit=$(commit_of "$ref") || missing_ref "$ref (pinned in $file)"
			versions="$versions$(version_at "$commit") $commit"$'\n'
			if [ -n "$comment" ] && [ "$(commit_of "$comment")" != "$commit" ]; then
				notes+=("$file pins $(name_of "$commit") by commit, but its comment says $comment. The commit is what runs, so it is used here.")
			fi
		else
			unversioned="$unversioned $file@$ref"
		fi
	done <<<"$calls"
	# Commits between two releases share a version, so the oldest of those is the
	# one the others contain.
	lowest=$(sort -t. -k1,1n -k2,2n -k3,3n <<<"$versions" |
		awk 'NF { if (first == "") first = $1; if ($1 == first && !seen[$2]++) print $2 }')
	for commit in $lowest; do
		base=$commit
		for other in $lowest; do
			git -C "$here" merge-base --is-ancestor "$commit" "$other" || base=
		done
		[ -z "$base" ] || break
	done
	if [ -n "$lowest" ] && [ -z "$base" ]; then
		fail "$slug pins commits on separate branches, so none is the oldest:" "$lowest" \
			"Name the one to compare with using --at."
	fi
	if [ "$(awk '{ print $3 }' <<<"$calls" | sort -u | grep -c .)" -gt 1 ]; then
		notes+=("The pins are not all the same:$(awk '{ printf "%s %s@%s", (NR > 1 ? "," : ""), $1, substr($3, 1, 12) }' <<<"$calls").")
		[ -z "$base" ] || notes+=("The oldest pinned release is used, so that no later template change is missed.")
	fi
	if [ -z "$base" ]; then
		notes+=("No pin names a release ($(sed 's/^ //; s/ /, /g' <<<"$unversioned")), so the files are compared with this checkout. Name a release with --at to compare with that.")
	fi
fi

# The template as apply.sh writes it for this repo, from commit $2 or, without
# one, from this checkout. Applied to an empty repository that has only the
# origin remote, which is where apply.sh gets the owner and repo.
render() {
	local dest=$1 commit=${2:-} root=$here
	if [ -n "$commit" ]; then
		root=$dest.boilerplate
		mkdir -p "$root/scripts"
		git -C "$here" cat-file -e "$commit:template/$overlay" 2>/dev/null ||
			fail "the template has no $overlay overlay at $(name_of "$commit")"
		git -C "$here" archive "$commit" template .release-please-manifest.json | tar -x -C "$root"
		cp "$here/scripts/apply.sh" "$root/scripts/apply.sh"
	fi
	git init -q "$dest"
	git -C "$dest" remote add origin "https://github.com/$slug"
	"$BASH" "$root/scripts/apply.sh" "$overlay" "$dest" >"$dest.log" 2>&1 ||
		fail "could not render the template:" "$(cat "$dest.log")"
	rm -rf "$dest/.git"
	unpin "$dest"
}

# Rewrites every boilerplate pin in a temporary tree as the version compared
# with. Dependabot moves the pins, and a repo may prefer a commit SHA to a tag,
# so a pin is never a difference worth reporting.
unpin() {
	find "$1" -type f -exec sed -i.unpin -E \
		-e "s%(atdr/github-boilerplate/\.github/workflows/[^@[:space:]]+)@[^[:space:]\"']+([[:space:]]+#[[:space:]]*v[0-9][0-9.]*)?%\1@$label%" \
		-e "/^[[:space:]]*-?[[:space:]]*repo:[[:space:]]*[\"']?https:\/\/github\.com\/atdr\/github-boilerplate([.]git)?[\"']?[[:space:]]*\$/{n;s%(rev:[[:space:]]*).*%\1$label%;}" {} +
	find "$1" -name '*.unpin' -exec rm -f {} +
}

files_in() {
	(cd "$1" && find . \( -type f -o -type l \) | sed 's#^\./##' | sort)
}
exists() { [ -e "$1" ] || [ -L "$1" ]; }
same() {
	if [ -L "$1" ] || [ -L "$2" ]; then
		[ -L "$1" ] && [ -L "$2" ] && [ "$(readlink "$1")" = "$(readlink "$2")" ]
	else
		cmp -s "$1" "$2"
	fi
}
# Whether merging the template's change into the repo's copy would alter nothing,
# as when the change was copied across by hand next to local edits.
has_change() {
	[ -f "$old" ] && [ ! -L "$old" ] && [ ! -L "$new" ] && [ ! -L "$repo" ] &&
		git merge-file -p "$repo" "$old" "$new" >"$work/merged" 2>/dev/null &&
		cmp -s "$work/merged" "$repo"
}
# A unified diff of one file between two trees, with a symlink shown as its
# target and a file only one side has shown against nothing.
show() {
	local rel=$1 from=$2 to=$3 side status=0
	for side in "$from" "$to"; do
		if [ -L "$side/$rel" ]; then
			echo "symlink to $(readlink "$side/$rel")"
		elif [ -e "$side/$rel" ]; then
			cat "$side/$rel"
		fi >"$work/side.$([ "$side" = "$from" ] && echo from || echo to)"
	done
	diff -u --label "$4/$rel" --label "$5/$rel" "$work/side.from" "$work/side.to" || status=$?
	[ "$status" -le 1 ] || fail "could not compare $rel"
}
size() {
	awk '/^@@/ { body = 1; next } body && /^\+/ { a++ } body && /^-/ { d++ } END { printf "+%d -%d", a, d }'
}

checkout=$(git -C "$here" describe --tags --always --dirty --match 'v[0-9]*' 2>/dev/null) ||
	fail "$here is not a git checkout with commits"
if [ -n "$base" ]; then label=$(name_of "$base"); else label=$checkout; fi
render "$work/new"
if [ -n "$base" ]; then render "$work/old" "$base"; else cp -R "$work/new" "$work/old"; fi

mkdir "$work/repo"
paths=$({ files_in "$work/old" && files_in "$work/new"; } | sort -u)
while IFS= read -r rel; do
	if exists "$target/$rel"; then printf '%s\n' "$rel"; fi
done <<<"$paths" >"$work/present"
if [ -s "$work/present" ]; then
	tar -c -f - -C "$target" -T "$work/present" | tar -x -f - -C "$work/repo"
	unpin "$work/repo"
fi

# The files apply.sh --diff leaves alone too, since a repo is meant to rewrite
# them. tests/test_template_drift.py checks the two lists agree.
skeletons=" README.md AGENTS.md LICENSE .commitlintrc.yaml "

compared=0
drift=()
changed=()
diffs=$work/diffs
: >"$diffs.drift"
: >"$diffs.changed"
row() { printf '  %-8s %s' "$1" "$2"; }
while IFS= read -r rel; do
	old=$work/old/$rel new=$work/new/$rel repo=$work/repo/$rel
	skeleton=
	case "$skeletons" in *" $rel "*) skeleton=1 ;; esac

	if [ -z "$skeleton" ] && exists "$old"; then
		compared=$((compared + 1))
		if ! exists "$repo"; then
			drift+=("$(row absent "$rel")")
		elif ! same "$old" "$repo"; then
			show "$rel" "$work/old" "$work/repo" "template@$label" repo >"$work/one"
			drift+=("$(row differs "$rel")  ($(size <"$work/one"))")
			cat "$work/one" >>"$diffs.drift"
		fi
	fi

	if exists "$old" && exists "$new" && same "$old" "$new"; then continue; fi
	if [ -n "$skeleton" ] && exists "$repo"; then
		changed+=("$(row review "$rel")  (a starting point the repo rewrites)")
	elif ! exists "$new"; then
		exists "$repo" || continue
		if same "$old" "$repo"; then
			changed+=("$(row remove "$rel")  (gone from the template)")
		else
			changed+=("$(row remove "$rel")  (gone from the template, edited in the repo)")
		fi
	elif ! exists "$repo"; then
		if exists "$old"; then
			changed+=("$(row absent "$rel")  (changed, but the repo does not have it)")
		else
			changed+=("$(row add "$rel")  (new in the template)")
		fi
	elif same "$new" "$repo" || has_change; then
		changed+=("$(row "done" "$rel")  (the repo already has this)")
	elif exists "$old" && same "$old" "$repo"; then
		changed+=("$(row copy "$rel")")
	else
		changed+=("$(row merge "$rel")  (differs in the repo, so a plain copy would lose its edits)")
	fi
	show "$rel" "$work/old" "$work/new" "template@$label" "template@$checkout" >>"$diffs.changed"
done <<<"$paths"

echo "$slug: $overlay template, compared at $label"
if [ ${#notes[@]} -gt 0 ]; then printf '  note: %s\n' "${notes[@]}"; fi
echo
if [ ${#drift[@]} -eq 0 ]; then
	echo "All $compared copied files match the template at $label."
else
	echo "${#drift[@]} of $compared copied files are not as the template has them at $label:"
	printf '%s\n' "${drift[@]}"
	echo "  An edit made for this repo is expected here. What is worth finding is a template"
	echo "  change that never arrived."
fi
echo "Not compared, as a repo rewrites them:${skeletons% }"
if [ -n "$show_diff" ] && [ ${#drift[@]} -gt 0 ]; then
	echo
	cat "$diffs.drift"
fi

if [ -n "$base" ]; then
	echo
	if ! git -C "$here" merge-base --is-ancestor "$base" HEAD; then
		echo "This checkout ($checkout) does not contain $label, so what a move would need is unknown."
		echo "Run this from an up to date checkout to see it."
	elif [ ${#changed[@]} -eq 0 ]; then
		echo "Moving to this checkout ($checkout) needs no file copied: the template is the same apart from its pins."
	else
		echo "Moving to this checkout ($checkout), the template changes ${#changed[@]} of the files it copies:"
		printf '%s\n' "${changed[@]}"
		if [ -n "$show_diff" ]; then
			echo
			cat "$diffs.changed"
		fi
	fi
fi
if [ -z "$show_diff" ] && [ $((${#drift[@]} + ${#changed[@]})) -gt 0 ]; then
	echo
	echo "Add --diff to see the differences."
fi

answered=1
[ ${#drift[@]} -eq 0 ] || exit 1
