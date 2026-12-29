# github-boilerplate

The standard setup for atdr's repositories: reusable GitHub Actions workflows
that repos pin by tag, a template (shared core plus Node, Python and TeX
overlays) copied into new and existing repos, and the scripts that apply both.
`STANDARDS.md` is the reasoning; everything else is the implementation.

## Commands

```bash
python3.13 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt -r scripts/requirements-conventions.txt \
  -r scripts/requirements-markdown.txt
pytest -q                                   # guards, incl. applying each overlay
python scripts/check-conventions.py .       # this repo against its own rules
actionlint .github/workflows/*.yml template/*/.github/workflows/*.yml
zizmor --offline --config zizmor.yml .github/workflows/*.yml template/*/.github/workflows/*.yml
ruff check . && ruff format --check .
npm ci && npm test                          # the shared commitlint config
shellcheck scripts/*.sh && shellcheck --shell=sh template/node/.husky/*
npx markdownlint-cli2 && mdformat --check .

scripts/apply.sh <node|python|tex|core> <target-dir> [--force|--diff]
scripts/apply.sh --self   # after editing a template/core workflow or self.patch
scripts/template-drift.sh <dir|owner/repo> [--overlay <name>] [--at <ref>] [--diff]  # read only
scripts/configure.sh <owner/repo> [--apply|--diff]   # dry run by default
```

## Architecture

- `.github/workflows/` holds three kinds of workflow, told apart by file name
  because GitHub reads no subdirectories:
  - **Reusable** (`reusable-*`, `on: workflow_call`): run in callers' repos.
    README.md (Which workflow calls which) maps each to the template file that
    calls it.
  - **Generated** (`checks`, `pull-request`, `auto-merge`): this repo's copies
    of `template/core`'s, calling the reusable ones by path (`uses: ./...`), so
    a change is exercised here before any caller can pin it. Never edit them:
    change the template, or `scripts/self.patch` for what only this repo needs,
    then run `scripts/apply.sh --self`. A test fails when they differ.
  - **This repo's own** (`ci`, `release-please`, `copilot-auto-merge`,
    `python-versions`): edited here, copied nowhere.
- `copilot-auto-merge` is a pilot for this repo alone and calls nothing
  (STANDARDS.md, Copilot auto-merge). `python-versions` runs monthly, not on
  pull requests, and fails when `reusable-python-ci`'s default version list is
  out of date (STANDARDS.md, Testing and coverage).
- `template/core` is copied into every repo, then `template/<overlay>` on top;
  an overlay file replaces the core file at the same path.
- `scripts/check-conventions.py` enforces the checkable rules in `STANDARDS.md`.
  `reusable-standards.yml` fetches it from this repo at the caller's pinned
  commit (`job.workflow_sha`) rather than copying it into each repo.
- `package.json` makes this repo an npm package, `@atdr/github-boilerplate`,
  that is never published: Node repos install it from GitHub by tag, and
  pre-commit does through `.pre-commit-hooks.yaml`. It holds shared tool
  configs, one export each, and `files` keeps everything else out.
  `commitlint/config.js` is the first. `commitlint/ci.js` is what
  `reusable-commit-messages.yml` runs, from the caller's pinned commit.
- `settings/` holds the repository settings as data: merge types and the Actions
  token (`repository.json`, `actions-workflow.json`), security features, the
  branch ruleset, the release tag ruleset and the Actions policy that lets
  `auto-merge.yml` run on `pull_request_target`. `configure.sh` sends them,
  requiring each gate only where the repo has the workflow that reports it
  (`scripts/ruleset.jq`); `--diff` reports drift from all of them, comparing the
  main ruleset only on the parameters we set (`scripts/ruleset-drift.jq`).

## Conventions

- **Git workflow:** GitHub Flow, `<type>/<description>` branches, squash PRs.
- **Commits and PR titles:** Conventional Commits with types
  `feat fix perf refactor test docs chore ci`. The list lives in
  `commitlint/config.js` and `check-conventions.py`; `tests/` fails if they
  disagree. The scope is optional and has to be one in `.commitlintrc.yaml`: a
  script people run (`configure` covers `settings/` too), the template or one
  overlay of it, or a reusable workflow by its file name without `reusable-`.
  `template/node` and `template/python` include `reusable-node-ci.yml` and
  `reusable-python-ci.yml`, which only those overlays call. `commit-messages`
  includes `commitlint/` and the pre-commit hook, `standards` includes
  `STANDARDS.md` and its check, and `auto-merge` is Dependabot's and the Copilot
  pilot.
- **Versioning:** release-please, semver. A breaking change bumps the major
  version, a `feat` the minor, a `fix` the patch; STANDARDS.md (Versions, under
  the reusable workflows) says what counts as breaking. A change to a reusable
  workflow or to `template/` changes what callers get, so it is `feat` or `fix`,
  never `chore`.
- **Template pins:** every `atdr/github-boilerplate/...@v0.0.0` line in
  `template/` and README.md ends in `# x-release-please-version` and its file is
  listed in `release-please-config.json`'s `extra-files`, so the release PR
  rewrites the pins to the version it releases. `apply.sh` strips the marker. A
  test checks both halves. The `rev:` of the template's commit hook is a pin
  too, and `package.json`'s version moves with the release.
- **Copied files need porting:** a template change other than a pin reaches
  existing repos only when someone copies it across, and a release bump in those
  repos does not bring it. Whenever a change touches `template/`, warn the user
  prominently in the session, not in the PR body, naming each repo that will
  need it ported and any local divergence that rules out a plain copy. Start
  from the dependency graph's dependents
  (`https://github.com/atdr/github-boilerplate/network/dependents`, HTML only,
  no API) and run `scripts/template-drift.sh <owner/repo>` on each from the
  changed checkout. Its "Moving to this checkout" section lists what the repo
  needs since the release it pins: `copy` and `add` take a plain copy, `merge`
  has local edits it would overwrite, `remove` is gone from the template, `done`
  is already there, and `absent` is a file the repo does without. The graph
  lists public repos only, so say so.
- **Skeletons:** the files a repo is meant to rewrite are listed in both
  `apply.sh` and `template-drift.sh`; a test fails if they disagree.
- **Placeholders:** `__OWNER__` and `__REPO__` in template files, filled by
  `apply.sh`.
- **Scripts** target bash 3.2 (macOS's `/bin/bash`): no `mapfile`, no
  associative arrays.
- Writing: no em dashes; prefer restructuring to hyphenated compounds.

## Gotchas

- PyYAML parses a workflow's bare `on:` key as boolean `True`. Read it as
  `workflow.get("on", workflow.get(True))`.
- A gate's required check name is its job `name:`, and must be unique on each
  commit, so across all workflows in a repo (`ci gate`, `checks gate`,
  `pull-request gate`) and across events (STANDARDS.md, Gates).
- A gate keeps `if: ${{ !cancelled() }}`, never `always()`: a cancelled run's
  gate then reports `cancelled`, which blocks the merge (STANDARDS.md, Gates).
- `.mdformat.toml`'s `exclude` needs Python 3.13 or later.
- `apply.sh` still falls back to pinning callers to `@main`, with a warning,
  when the manifest says `0.0.0`. That only happens in a fork or fresh copy
  before its first release.
