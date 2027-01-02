# github-boilerplate

[![GitHub release](https://img.shields.io/github/v/release/atdr/github-boilerplate?style=flat-square&label=release)](https://github.com/atdr/github-boilerplate/releases)
[![GitHub last commit](https://img.shields.io/github/last-commit/atdr/github-boilerplate.svg?style=flat-square)](https://github.com/atdr/github-boilerplate)
[![CI](https://img.shields.io/github/actions/workflow/status/atdr/github-boilerplate/ci.yml?branch=main&style=flat-square&label=CI)](https://github.com/atdr/github-boilerplate/actions/workflows/ci.yml)

Reusable GitHub Actions workflows, a repository template and the scripts that
apply them: the setup shared by atdr's repositories, written down once.
[STANDARDS.md](STANDARDS.md) explains every decision.

Versioned with semver since 1.0: a change that can turn a passing caller red is
a major release.
[STANDARDS.md](STANDARDS.md#reusable-workflows-pinned-to-exact-tags) says what
counts.

## What you get

- **Reusable workflows**, pinned by tag: Node and Python CI, Markdown lint,
  conventional commit and PR title checks, a conventions check, and auto-merge
  for Dependabot's patch and minor bumps.
- **A template**: a shared core (issue and PR templates, Dependabot,
  `SECURITY.md`, `AGENTS.md`, lint settings, caller workflows) plus an overlay
  for Node, Python or TeX.
- **A shared commitlint config**, used in CI and in local hooks, to which each
  repo adds its own commit scopes.
- **Repository settings** as code: squash only merges, security features, a
  branch ruleset that requires the CI gates, and a tag ruleset that keeps
  release tags from moving.

## Usage

Copy the template into a repo, new or existing:

```bash
scripts/apply.sh node ~/dev/my-package
```

Files already in the target are left alone and listed. `--force` overwrites
them, and `--diff` changes nothing but shows how the repo's copies differ from
the template, and which template files it lacks:

```bash
scripts/apply.sh node ~/dev/my-package --diff
```

The caller workflows and configs are copied, not pinned, so a template change
reaches a repo only when you copy it across. To see what to bring over, compare
the repo, as a directory or as `owner/repo` on GitHub, with the release it pins:

```bash
scripts/template-drift.sh atdr/my-package
```

It changes nothing. It lists the copied files that differ from the template at
that release, then the files a move to your checkout of this repo needs copied,
marking those a plain copy would overwrite local edits in. `--diff` adds the
differences themselves. `--overlay` and `--at` name the overlay and the release
where the repo's workflows do not. With `--at` an older release, a file listed
as `copy` is an untouched old copy, not an edited one. It exits 0 when nothing
differs from the pinned release, 1 when something does, 2 on a usage error and 3
when it could not compare.

For a new LaTeX document, start from
[atdr/latex-boilerplate](https://github.com/atdr/latex-boilerplate) ("Use this
template"), which holds the document and the local build setup, then run
`scripts/apply.sh tex` on the new repo for the checks it lacks. Files the
document already has are left alone.

Then apply the repository settings. It prints what it would change until you
pass `--apply`:

```bash
scripts/configure.sh atdr/my-package
scripts/configure.sh atdr/my-package --apply
```

Later, `scripts/configure.sh atdr/my-package --diff` changes nothing and reports
each setting that no longer matches, a gate dropped from the ruleset or a
security feature switched off included.

In a public repo, `configure.sh` also creates the Actions policy that lets
`auto-merge.yml` run on `pull_request_target`, so run it before merging the PR
that adds auto-merge. See "Adding auto-merge to a repo" in `STANDARDS.md`.

Or call a reusable workflow directly:

```yaml
jobs:
  node:
    uses: atdr/github-boilerplate/.github/workflows/reusable-node-ci.yml@v3.0.0 # x-release-please-version
    secrets:
      CODECOV_TOKEN: ${{ secrets.CODECOV_TOKEN }}
```

Dependabot's `github-actions` entry proposes each new tag as a PR.

### Which workflow calls which

A reusable workflow's file name starts with `reusable-`. These are the workflows
the template puts in a repo, and what each one calls from here. Dependabot moves
the version of a call. Any other change to these files is copied across by hand,
and `template-drift.sh` lists what is due.

| File in your repo        | Overlay | Calls                                             |
| ------------------------ | ------- | ------------------------------------------------- |
| `checks.yml`             | core    | `reusable-markdown.yml`, `reusable-standards.yml` |
| `pull-request.yml`       | core    | `reusable-commit-messages.yml`                    |
| `auto-merge.yml`         | core    | `reusable-dependabot-auto-merge.yml`              |
| `ci.yml`                 | node    | `reusable-node-ci.yml`                            |
| `publish-release.yml`    | node    | none                                              |
| `publish-prerelease.yml` | node    | none                                              |
| `ci.yml`                 | python  | `reusable-python-ci.yml`                          |
| `publish-release.yml`    | python  | none                                              |
| `compile.yml`            | tex     | none here: atdr/latex-build's `build.yml`         |

If the conventions check reports files your repo does not own, such as workflows
a platform generates, list them with a reason in
`.github/conventions-exempt.yml`. See
[STANDARDS.md](STANDARDS.md#files-a-repo-does-not-own-conventions-exempt).

## Development

See [AGENTS.md](AGENTS.md#commands).

## License

[MIT](LICENSE)
