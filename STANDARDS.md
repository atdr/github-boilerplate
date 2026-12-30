# Standards

How a repository built from this boilerplate is set up, and why. Distilled from
atdr/contrail, atdr/contrail-gh, atdr/homebridge-philipsair-platform and
atdr/buzz-me-in, with atdr/latex-build and atdr/capsule-caffeine for coverage of
other ecosystems.

Each section gives the rule, the reason, and the exceptions. Where
`scripts/check-conventions.py` enforces a rule, its rule id is in brackets; the
check runs in every repo through `reusable-standards.yml`.

## Layout

The template has a shared core and one overlay per ecosystem.

| Directory         | What it adds                                                  |
| ----------------- | ------------------------------------------------------------- |
| `template/core`   | Everything every repo gets: settings files, templates, checks |
| `template/node`   | npm CI, npm publishing, husky and commitlint, Prettier        |
| `template/python` | pytest and ruff CI, PyPI publishing, pre-commit               |
| `template/tex`    | The atdr/latex-build workflow, tex-fmt, pre-commit            |

These files are copied, so a release bump in a repo moves its workflow pins and
nothing else. `scripts/template-drift.sh <owner/repo>` compares a repo's copies
with the template at the release it pins, and lists the files that a move to the
current template needs copied. A difference is not a fault: repos are expected
to adapt their copies. It is there to find the template changes that never
arrived.

Rule of thumb for where something goes: if it depends on the language's package
manager or toolchain, it is an overlay. Otherwise it is core, and is decided
once.

## Workflows

### Reusable workflows, pinned to exact tags

CI logic lives in this repo's reusable workflows (`reusable-node-ci.yml`,
`reusable-python-ci.yml`, `reusable-markdown.yml`, `reusable-standards.yml`,
`reusable-commit-messages.yml`, `reusable-dependabot-auto-merge.yml`). A repo's
own workflow files are thin callers.

**Why:** a fix lands in one place, and reaches every repo as a Dependabot PR.
Copied workflows drift: buzz-me-in and philipsair started from the same CI and
ended up with different Node matrices, timeouts and audit handling.

**Pinning:** callers pin an exact tag (`@v1.2.3`), and Dependabot opens a PR for
each release, so every change runs through each caller's own CI before it lands
there. There is no moving `v1` tag: one would carry an unreviewed change to
every repo at once, and the template pins and the conventions fetch
(`job.workflow_sha`) are built around exact tags anyway.

**Versions** follow semver. A release is major when it can turn a caller that
passed before red, or needs the caller to change: a reusable workflow, or its
input, secret or job name, removed or renamed, a gate renamed, or a new rule in
`check-conventions.py` that a compliant repo can fail (0.4.0's Codecov rule
would be one). A new check that passes for every repo already following these
standards, or a new optional input, is minor. Each breaking change says what
callers must do in its `BREAKING CHANGE:` footer, which release-please carries
into the changelog.

**Exception:** publishing stays in the caller's own file. npm's and PyPI's
trusted publishers name the workflow file that publishes, and that has to be the
caller's.

### Naming [workflow-name]

Each workflow's top-level `name:` is its filename stem (`ci`, `checks`,
`publish-release`). The job's `name:` says what it does. Matrix jobs interpolate
the version (`node ${{ matrix.node-version }}`).

**Why:** GitHub labels a check `<workflow> / <job>` and never shows the
filename. With the name equal to the stem, every check maps back to its file
without guessing. A matrix job with a static name produces several checks with
the same label.

In this repo, a workflow that others call has a name starting with `reusable-`.
GitHub reads workflows only from the top level of `.github/workflows`, so the
file name is the only thing that can tell them from the ones run here.

### Timeouts [job-timeout]

Every job sets `timeout-minutes`: 10 by default, 5 for title and gate checks,
more only for real work (a TeX Live install, a Claude session).

**Why:** GitHub's default is six hours, and the failure that matters is a stall,
not an error. A `pip`, `npm` or `npx` fetch that hangs never fails on its own.
contrail once had an `npx` fetch that sat silent for exactly 301 seconds, often
enough to dominate the job.

**Exception:** a job that calls a reusable workflow (`uses:`) takes no timeout
of its own; the called workflow's jobs carry it.

### Permissions [workflow-permissions]

Every workflow sets top-level `permissions:`, either to `{}` where every job
states its own, or to named scopes that are each `read` or `none`
(`contents: read`, and `pull-requests: read` where a job needs it too). A write
is granted on the job that uses it, never at the top level, and neither
`write-all` nor `read-all` is accepted. A publishing job never holds a writable
`contents` token.

**Why:** the top level reaches every job without a block of its own, including
one added later by someone who never looks up there. A missing key leaves the
token to the repo's default, and `read-all` hands over scopes nobody chose. A
job's block replaces the top level whole, so moving a write down means listing
that job's reads beside it.

### `pull_request_target` never checks out the PR [pull-request-target]

A workflow that runs on `pull_request_target` never fetches or checks out the
pull request's code. A plain `actions/checkout` there gets the base branch and
is fine.

**Why:** that event runs with the repo's secrets and a token that may write,
whoever opened the PR, forks included. Once the PR's files are on disk, a build,
an install script or a test config from them runs with those too. The template's
`auto-merge.yml` runs on this event and is safe only because it checks out
nothing.

The check catches `actions/checkout` with a `ref` or `repository` from the PR
(its head, `github.head_ref`, its merge commit, `refs/pull/`), and in a `run:`
script `gh pr checkout`, `gh repo clone` and the git commands that fetch or
check out such a ref. It follows a ref passed through `env:`. It does not see
one that comes from a step's or job's output, a workflow input, or a variable
the script sets, nor a download by other means (`curl`, `gh api`, an artifact),
nor what a script, another action or a called workflow does. It ignores `if:`,
so a workflow on both events is judged as if every step ran on both: split it.
`workflow_run` has the same danger and is not checked.

### Status functions only in `if:` [status-functions]

`always()`, `cancelled()`, `success()` and `failure()` are used only in a job's
`if:` or a step's `if:`. To use the outcome anywhere else, read `job.status`,
`needs.<job>.result` or `steps.<id>.outcome`.

**Why:** in any other expression (an `env:` value, a `with:` input, a `run:`
script) GitHub rejects the whole file. No job starts, so no check reports, and
the file still parses as YAML. The words themselves are free outside `${{ }}`
and in an expression's quoted strings.

### Concurrency [concurrency]

- **CI:** cancel superseded runs on pull requests only:
  `cancel-in-progress: ${{ github.event_name == 'pull_request' }}`. On `main`
  every commit keeps its own result, so a red run points at the commit that
  broke it. That needs a group per run outside pull requests (`github.run_id`),
  not just `cancel-in-progress: false`: GitHub keeps one pending run per group,
  so in a shared group a third push drops the second push's run before it
  starts.
- **Release, publish, deploy, and scheduled jobs that write:** a fixed group
  with `cancel-in-progress: false`, so runs queue. GitHub keeps only one pending
  run per group and replaces it with a newer one, which is fine when the newer
  run covers the older (a release from `main`). Where each run is distinct (a
  prerelease of a given version, a manual run), key the group by it. A publish
  cancelled halfway can leave a tag with no package.
- **PR only workflows** (title checks) may cancel unconditionally.
- **CI that never runs on the default branch** may do as it likes, so the check
  leaves a workflow alone when its only trigger besides pull requests is a
  `push` that cannot reach that branch: `branches` leaves it out,
  `branches-ignore` covers it, or there is only a `tags` or `tags-ignore`
  filter. Any other event counts as reaching it, and so does a filter the check
  cannot read. The check does not judge a publish started by a tag push, so the
  rule above for releases is yours to keep there. `reusable-standards.yml`
  passes the default branch's name in `DEFAULT_BRANCH`; run by hand, the check
  assumes `main`.

### Gates [gate-needs]

Each caller workflow ends in one gate job (`ci gate`, `checks gate`,
`pull-request gate`) that `needs:` every other job and fails unless each one
succeeded or was skipped. Branch protection requires the gates and nothing else.
The gate lists the results it accepts, not the ones it rejects: GitHub reports a
job that never got a runner as `abandoned`, which its docs do not list.

**Why:** the Node matrix follows LTS, so its job names change when a line enters
or leaves LTS. Requiring those names would break the ruleset each time, and
requiring jobs inside another repository's reusable workflow ties the ruleset to
names it does not control.

**A cancelled run blocks the merge.** A gate runs `if: ${{ !cancelled() }}`, not
`always()`. When a run is cancelled before its gate starts, GitHub reports the
gate itself as `cancelled`, not `skipped`. That matters because a skipped
required check passes and a cancelled one does not. GitHub does not document
which of the two it reports, so this rests on past runs: of 147 cancelled runs
across atdr's repositories, 125 gates were `cancelled`, one was `failure`, none
was `skipped`, and the other 21 runs had no gate job.

`always()` would be weaker. Its gate still runs after a cancel, and there a
step's `cancelled()` is false, so it has only the other jobs' results to go on.
A cancel that lands between two dependent jobs can leave just `success` and
`skipped` there, which passes. It would also report a superseded run as a
failure rather than as cancelled.

**A gate's name is unique per commit**, not only across the repo's workflows. A
workflow that runs on both `push` and `pull_request` reports twice on one
commit, and if its push run defers to the pull request run, that push gate goes
green within seconds under the required name, having tested nothing. An `if:` on
the event does not help, since a skipped required check passes. Name the job by
event instead:

```yaml
name: ${{ github.event_name == 'pull_request' && 'ci gate' || 'ci gate (not the pull request run)' }}
```

`configure.sh` reads that form, on one line and exactly as written apart from
the two names, and requires the first name. It stops at any other expression in
a job's name when it cannot find the gate, rather than guess what the check is
called. The template's workflows run on `push` for `main` only, so they keep the
plain name.

**Leaving a job out of `needs:`** is for a job that only reports, such as
coverage or a sticky PR comment, and must never block a merge. Record each one
in a comment directly above the gate's `needs:`, one line per job, with its job
id and the reason:

```yaml
# gate-exempt: coverage: reports only, codecov.yml keeps it informational
needs: [plan, test]
```

A job that skips by change scope is not a reason: list it, since the gate
accepts `skipped`. What the gate must still guarantee is that it fails when the
job deciding what runs did not succeed, because every job after it then reports
`skipped`. So the deciding job is always listed and never has an `if:` that can
skip it, and no job that a listed job `needs:` is ever exempt.

The check looks for a job named `<filename stem> gate`, plain or in the form by
event above, and compares its `needs:` with the workflow's other jobs. An
exemption with no reason fails, as does one for a job that does not exist, that
`needs:` lists anyway, or that a listed job needs. It does not see a gate under
any other name, and it cannot tell whether the deciding job has an `if:` that
skips it, or whether a reason is a good one.

### Required checks must actually run

Absence of a check is not a passing check. A run held for approval (the release
PR's, see below) produces no check runs, and `gh pr checks` then exits 0. Before
merging, confirm each gate reported.

### Workflows are linted for security [workflow-lint]

`ci.yml` runs actionlint for validity and zizmor for security mistakes, over
this repo's workflows and the template's, so `ci gate` fails on a new finding.
`zizmor.yml` holds the policy. It runs offline, so a run needs neither a token
nor the API. Fix a finding, or ignore it as narrowly as zizmor allows, with its
reason beside it: an inline `# zizmor: ignore[audit] reason`, or an entry in
`zizmor.yml` for a template file, where a comment would be copied into callers.
Never disable an audit. Actions in jobs holding a write or OIDC token are pinned
by SHA and the rest by major tag; zizmor accepts either, and the guard test
enforces which.

## Testing and coverage

- **Versions:** Node follows every line currently in LTS, read from the Node
  release schedule at run time. Python takes an explicit list matching
  `requires-python`. The default list in `reusable-python-ci.yml`, and the
  template's, are every CPython line that is released and not at end of life.
  They are kept by hand, and this repo's `python-versions.yml` compares the
  default with
  [the official release data](https://peps.python.org/api/release-cycle.json)
  once a month, so a stale list fails a scheduled run, which GitHub reports by
  email, rather than an unrelated PR. GitHub disables a schedule in a public
  repo after 60 days without activity. A test holds the template to the default.
  Adding a line to the default can turn a caller that relies on it red, so it is
  a major release (Versions, above); a caller opts out by passing its own
  `python-versions`. Lint, coverage and audit run on one version,
  `python-version`, which stays at 3.13 when a line ships because nothing they
  do depends on the newest one.
- **Lockfiles:** an application, which runs its own code (a scheduled scrape, a
  deploy), pins its dependencies with a lockfile, so a new upstream release only
  reaches it through a tested Dependabot PR and a release. A library does not:
  its users resolve their own versions. In Python, a `uv.lock` makes
  `reusable-python-ci` install with `uv sync --locked`, and Dependabot then uses
  the `uv` ecosystem [dependabot-uv].
- **Coverage reports, it does not gate** [codecov]. A separate job re-runs the
  suite under coverage on one version. The coverage run itself must pass; the
  Codecov upload is `continue-on-error`. Both statuses in `codecov.yml` report
  their real result. `patch` targets 100%, so a PR adding untested lines shows a
  red patch status, and `project` sets a small `threshold` so rounding stays
  green. They are never `informational`, which always passes and hides exactly
  that. What keeps them from blocking a merge is the ruleset, which requires the
  gates and nothing else.
- **Test results go to Codecov too** [codecov]. Where coverage is on, the test
  jobs in `reusable-node-ci` and `reusable-python-ci` also send JUnit XML to
  Codecov Test Analytics, from every version in the matrix, since those are the
  runs that block a merge. Codecov calls a test flaky by comparing a failure
  with that test's history on `main`, so the history has to be there before the
  first flaky failure. The upload runs when tests fail and is
  `continue-on-error`, so it never changes a job's result. `test-results: false`
  turns it off. No script in a Node repo needs changing: the workflow sets the
  reporter through `NODE_OPTIONS`, and only `node --test` reads it. Bundle
  Analysis is not used, because nothing here ships a bundle.
- **Coverage scope lives in project config** (`pyproject.toml`, the `coverage`
  npm script), not on the CI command line, so running it locally measures what
  CI measures.
- **Audits run in their own job.** An advisory reflects the database at a point
  in time, not the diff, so it must not look like the PR broke something.
  Production dependencies block. Development dependencies report an `::error`
  annotation on a green job: louder than a warning, and unlike
  `continue-on-error` it explains itself.

## Config guard tests

A rule written only in prose drifts. Every rule above that a machine can check
is checked: generic ones by `reusable-standards.yml`, repo-specific ones by the
repo's own test suite (philipsair's test that fails when a runtime dependency
appears while Dependabot's prefix still says `chore`, for example).

### Files a repo does not own [conventions-exempt]

A platform may generate and overwrite some of a repo's workflows, or a tool may
compile a file from another source. Nobody in the repo may edit those, so the
repo lists them in `.github/conventions-exempt.yml`:

```yaml
- path: .github/workflows/platform-*.yml
  reason: the platform generates these and overwrites edits
- path: .github/workflows/triage.lock.yml
  reason: compiled from triage.md
  rules: [job-timeout, workflow-name]
```

- **`path`** is matched against the whole path from the repo root, with case
  counting. `*` and `?` stop at a slash, `**` crosses it, and a final `/` means
  everything under that folder. A folder's name without the slash matches
  nothing inside it.
- **`reason`** is required.
- **`rules`** lists the rule ids to switch off. Without it, all of them are.

A finding about a missing file, or one reported against the repo root (`.`), is
exempt under the name of the file it is about: `CLAUDE.md`, `.gitattributes`,
`.prettierignore`, `.github/dependabot.yml`. For the release-please pair, either
name works.

The check prints every entry with its reason and what it skipped, and says when
an entry has nothing to skip, without failing. A faulty entry (no reason, an
unknown rule or key) fails the check and exempts nothing. The file cannot exempt
problems in itself.

**Why:** in one repo, files nobody there may edit made up about 70% of the
findings, which hid the ones worth fixing. An exemption is for a file the repo
does not own, not for a rule it would rather not follow.

### Files the check cannot read [yaml]

A workflow, Dependabot, pre-commit, Codecov or YAML commitlint file that does
not parse, or whose top level is not a mapping, is a finding of its own. None of
the other rules look inside it, and every other file is still checked.

**Why:** the tool that owns the file would reject it too, often without a check
that says so. The check used to stop with a traceback at the first such file and
report nothing about the rest. It is not a schema check: an entry of the wrong
type further down is passed over, and actionlint or the tool itself reports it.

## Commits, PRs and releases

### One commit type list [commit-types]

`feat fix perf refactor test docs chore ci`, everywhere: the PR title check, the
check of each commit and the local hooks. They all run the shared commitlint
config, `commitlint/config.js`, which a repo's own config extends:

```yaml
extends:
  - '@atdr/github-boilerplate/commitlint'
```

`check-conventions.py` holds the same list and fails any config that neither
extends the shared one nor sets the same types. It reads every file commitlint
finds by itself: `commitlint.config.*`, `.commitlintrc` and `.commitlintrc.*`,
and a `commitlint` key in `package.json` or `package.yaml`. The shared config
counts only in one that holds data, such as `.commitlintrc.yaml`, since CI does
not run a config that holds code. The rule has to be an error: one set to warn
(level 1) lets a wrong type through, so it reads as not set. So does a list
built in code, or inherited from any other config.

**Why:** philipsair and buzz-me-in both left out `perf`, which release-please
shows in the changelog. `config-conventional`'s own default allows `build`,
`style` and `revert`, so a config must set `type-enum` explicitly.

### Commit scopes

A scope is optional. It names the part of the project touched, such as a module,
a command or a tool, and is left out when a change spans several parts. It does
not repeat the type (`ci(ci)`).

- **`/` is a path:** `importers/flighty` is the Flighty part of `importers`. Use
  the child when only it is affected, and the parent for work its children
  share.
- **A part gets children only once it has several interchangeable versions**,
  such as importers. Otherwise no scope sits inside another, and the summary
  names anything smaller.

Each repo lists its own in `.commitlintrc.yaml`, and adds a new one in the PR
that first uses it. Around ten is plenty, not counting children:

```yaml
extends:
  - '@atdr/github-boilerplate/commitlint'
rules:
  atdr/scope-enum: [2, always, [sync, importers, importers/flighty]]
```

| Scope                                      | PR title  | Commit on the branch | Local hook |
| ------------------------------------------ | --------- | -------------------- | ---------- |
| none, `main`, `deps` or `deps-dev`         | passes    | passes               | passes     |
| listed, or several listed ones with commas | passes    | passes               | passes     |
| any, on a `ci` or `docs` commit            | passes    | passes               | passes     |
| any other                                  | **fails** | warns                | **fails**  |

`deps` is for a dependency users install and `deps-dev` for tooling; `main` is
what release-please puts on release PRs. A title fails because it becomes the
commit on `main`, and fixing it is one edit. A pushed commit only warns, since
fixing it means rewriting the branch, and the squash drops it anyway. A repo
that lists no scopes has none checked.

The rule is ours, not commitlint's `scope-enum`: a repo that sets a rule
replaces the shared value, so it would have to repeat the common scopes.

**Why:** left open, scopes multiply. One repo's last 100 commits used 19 besides
those three, and 11 of them appeared once, which tells a reader little.

### Linted twice

- **PR title:** on a squash merge the title becomes the commit on `main`, which
  release-please reads. An unconventional title silently drops the change from
  the changelog. Only the type, the scope and an empty summary are checked,
  since the style rules reject titles Dependabot writes.
- **Every commit**, body included, with all of the shared rules.
- **In CI**, `reusable-commit-messages.yml` runs both with the commitlint this
  repo pins, taking it and the shared config from the caller's pinned commit. It
  reads a repo's own config for its scopes alone, so that cannot loosen the
  rest, and never one that holds code, which would be the pull request's.
- **Locally**, the same config runs on each commit: husky in Node repos, which
  install this repo as a dev dependency (`@atdr/github-boilerplate`), and
  pre-commit's `commit-msg` stage elsewhere, with this repo as the hook repo.
  Dependabot bumps these apart from the workflow pins, so the two can differ for
  a few days.
- Node repos set `allow-git=root` in `.npmrc`, since npm 12 installs nothing
  from git by default. It allows only what the repo's own `package.json` lists.
- Dependabot's commits are exempt: their bodies embed URLs too long to wrap.
- The title check uses `pull_request`, not `pull_request_target`. Events caused
  by `GITHUB_TOKEN` start no `pull_request_target` run, so the check never
  reports on the release PR, which then cannot merge.

### release-please

- Runs on push to `main` and daily. Inline `release-type` until the repo needs a
  `release-please-config.json` (extra-files, pre-1.0 bump rules, several
  packages). That file and `.release-please-manifest.json` come as a pair
  [release-please].
- Publishing is a later job in the same workflow, gated on `release_created`. A
  release made with `GITHUB_TOKEN` starts no `on: release` workflow.
- The release PR's own runs are created but held for "Approve and run". Approve
  them, or the required gates never report.
- Never bump a version or edit `CHANGELOG.md` by hand.
- npm prereleases publish from a manual `publish-prerelease.yml`: the bump is
  runner-local, the dist-tag is never `latest`, and the commit gets a
  `prerelease/X.Y.Z-beta.N` tag, never a GitHub Release (release-please would
  read it as the last release).

### Publishing [publish-build]

OIDC trusted publishing to npm and PyPI. No stored tokens. Each publish job runs
in an environment (`npm-release`, `pypi-release`) limited to `main`, and sets
the environment's `url` to the version it published, so each deployment on the
environment's page links to its release on the registry.

No dependency install or build runs in a job that can publish: one that holds
`id-token`, `contents`, `packages`, `deployments`, `pages` or `attestations` as
`write`. The first mints a registry credential, and the rest let the job's own
token push a commit, replace a release's files, push a package, deploy a site or
sign an artifact as built here. A `build` job with `contents: read` builds and
uploads the result as an artifact (the `dist/` from `uv build`, or the tarball
from `npm ci` then `npm pack`), and the publish job downloads it and only
publishes, with no checkout. A dependency's install script or a build backend
then never runs where it could publish something itself. `npm publish <tarball>`
runs no package scripts, and `npm pack` runs `prepack` and `prepare` but never
`prepublishOnly`, so a package's build belongs in `prepack`; a package that
builds only in `prepublishOnly` publishes without that build's output until it
moves. The Node template publishes one package from the repo root; a repo of npm
workspaces packs several tarballs, and the publish job refuses them. It also
refuses a tarball with any entry outside `package/` or more than one manifest,
and one whose `publishConfig` sets anything but `access`, `tag` or `provenance`,
since npm would apply a registry or TLS setting from it to the OIDC exchange.
The trusted publisher still sees the same workflow file and environment, since
both jobs are in the caller's file and only the publish job names the
environment. A failed publish job reruns from the same artifact, but only within
GitHub's 30 day rerun window, and only while the artifact is kept (90 days by
default, less if the repo sets it lower). After that, the version can only be
published by hand.

One workflow does not meet this yet: atdr/latex-build, which `template/tex`
calls, compiles the document in the job that releases its PDF. The compile step
is not given the token and the checkout does not leave it behind, which is
weaker than a job without it. The check below does not see it, since the compile
runs from a script. atdr/latex-build#123 tracks the fix.

`reusable-standards.yml` fails a job that holds one of those, its own or the
workflow's, and installs or builds: `npm ci`, `install`, `pack`, `run` or
`test`, `pip install`, `python -m build`, `python setup.py`, `uv sync`, `build`,
`pip`, `add`, `lock` or `tool`, `uvx`, or a `uv run` without `--no-sync` or with
`--with`. It reads each step as the shell would: a command after `sudo`, `env`,
`timeout` or a shell keyword counts, and so does one after the tool's own
options (`npm --prefix . ci`) or inside a `$(...)`, while text in quotes,
comments and heredoc bodies does not. A repo still on the single job layout goes
red on the bump that brings the rule, since the publish workflows are copies a
bump never updates. It knows those commands only: a build behind `make`, a
script or an action gets past it.

Where a service has no OIDC (Cloudflare), the token is an environment secret
limited to `main`, and the deploy job cannot write to the repo. An optional
deploy is switched on by a repository variable, because a job-level `if:` can
read `vars` but not `secrets`.

The workflow is `publish-release.yml` in both overlays. In the Python one it was
`release-please.yml`, with an environment called `pypi`, until 3.0.0. PyPI's
trusted publisher names both, so a repo that already publishes moves in this
order:

1. Merge the rename, and leave the release PR unmerged until step 4. PyPI would
   refuse that release, leaving a tag with no package.
2. Run `configure.sh --apply`, which creates `pypi-release` limited to `main`.
3. On pypi.org, add a second trusted publisher for `publish-release.yml` and
   `pypi-release`. Not before step 2: while the environment does not exist, a
   workflow on any branch that names it creates it with no limits, and PyPI
   would let that workflow publish.
4. Merge the release PR. Once the version is on PyPI, remove the old publisher
   and the `pypi` environment.

`configure.sh` still looks after `pypi` in a repo that has not moved.

### Releasing without a registry

A repo that publishes to no registry names its workflow `release-please.yml`,
since that is all it is. It keeps the same shape: release-please on push to
`main` and daily, then jobs gated on `release_created`.

- **Anything that installs or builds** runs in a job with `contents: read`,
  checks out the release's tag rather than the tip of `main`, which may have
  moved on since, and uploads its result as an artifact.
- **One small job holds the write access** and does a single thing with it:
  attach the files, move a major tag, or deploy. It has no checkout and installs
  nothing.
- **It is a job of its own, even for a single API call**, so that a failure can
  be rerun. "Re-run failed jobs" keeps release-please's outputs and runs only
  the job that failed. A step inside release-please's job is lost instead: the
  rerun finds the release already made, reports none created, and skips the
  step.
- **Running it twice does no harm**: `gh release upload --clobber`, or a tag
  that is created or moved as needed.

atdr/capsule-caffeine is the example: one job builds a file, and another
attaches it. atdr/latex-build moves its `v1` tag, but still in a step of
release-please's job, so a move that fails has to be made by hand. Each is
written in its own repo: a job like these becomes a reusable workflow once a
second repo needs the same one.

## Dependabot

- **Always a `github-actions` entry** [dependabot], in `.github/dependabot.yml`
  or `.github/dependabot.yaml`. If both exist, the `.yml` file is checked.
  Major-tag pins (`@v7`) absorb minor and patch releases but never cross a
  major. It also bumps the exact-tag pins on this repo's reusable workflows.
  Those pins are grouped: Dependabot counts each workflow file as its own
  dependency, and ungrouped one release would open a PR per file.

- **Commit SHAs where the token can write, major tags elsewhere.** A job that
  holds `id-token: write` or any write scope, its own or the workflow's, pins
  every third party action as `@<sha> # vX.Y.Z`. A major tag takes a new release
  the minute it is published, with no PR and so no cooldown, and whoever moves
  the tag (as in the tj-actions/changed-files compromise) runs code in every
  repo at once. In a publish job that code can publish a package, and with a
  write token it can push or merge. A job that can only read gives it little to
  take, so CI keeps `@v7` and its fewer PRs. An exact tag costs the same PRs as
  a SHA and can still be moved.

  - **Dependabot moves the SHA and its comment together**, provided the comment
    ends in the exact version of the release the SHA belongs to.
  - **One action, one form of pin per repo, once any job pins it by SHA.**
    Dependabot merges every use in a directory into one dependency at the lowest
    version, and `v7` counts as `7`, so beside a major tag the SHA gets no minor
    or patch PR.
  - **A job that feeds one counts too.** A `build` job's token only reads, but
    the publish job downloads its artifact and sends it, so it pins by SHA as
    well.
  - **atdr's own workflows are exempt**: reusable workflows here keep their
    exact tags, and `atdr/latex-build` its major tag. There is no third party to
    guard against, and latex-build pins what it runs by SHA itself.
  - **`pypa/gh-action-pypi-publish` runs a container image** tagged with the ref
    it is pinned to. Each release publishes one tagged with its commit, so a SHA
    works, but the pin covers the action's files, not the image behind the tag.

  `tests/test_action_pins.py` holds this repo and the template to it. In this
  repo Dependabot reads each template workflow directory too, and a bump there
  is a `fix`; callers' copies are bumped by their own `/` entry.

- **Prefixes are chosen for release-please** [dependabot-prefix]. A runtime
  dependency bump changes what users install, so it is `fix` and cuts a release.
  Development bumps are `chore` and release-silent. Actions bumps are `ci`. A
  package with no runtime dependencies uses `chore(deps-dev)` for both:
  Dependabot misfiles some transitive dev dependencies as production, and a
  `fix` there would cut a release nobody needs. The scopes are the ones under
  Commit scopes, the split Dependabot makes itself with `include: scope`. An
  entry that joins a multi-ecosystem group takes its prefixes from the group,
  the only place Dependabot accepts them.

- **Group development minor and patch updates.** Production updates stay
  ungrouped, one reviewable PR each.

- **mdformat's hook pins get their own entry** in Python and TeX repos. A
  boilerplate bump moves the mdformat CI installs but not the copy in
  `.pre-commit-config.yaml`, so a `pre-commit` entry limited to `*mdformat*`,
  and to this repo's own commit hook, moves that one. The two can differ until
  the next boilerplate release reaches the repo, which shows up only if both
  versions format a file differently. A check that failed on any difference
  would block every boilerplate PR carrying an mdformat bump until someone
  edited the hook by hand.

- **Patch and minor bumps auto-merge.** `auto-merge.yml` switches on GitHub's
  auto-merge for them, so each lands once every required check passes; majors
  wait for review, and a grouped PR that gains a major after auto-merge was on
  has it switched off again. Every ecosystem has a three day cooldown first, so
  a compromised release can be pulled before it merges itself. Auto-merge is on
  only where the ruleset requires at least one gate, and only for PRs into the
  default branch, the one branch the ruleset covers: with nothing required it
  merges at once. `configure.sh` switches it on after the ruleset is in place. A
  merge made this way is pushed by `GITHUB_TOKEN`, which starts no `push`
  workflow, so CI on `main` and deploys next run on the following push.
  release-please also runs daily, so its release PR opens within a day of the
  bump. GitHub disables scheduled workflows in a public repo with no activity
  for 60 days. CodeQL's default setup is not a workflow and still scans `main`
  within minutes of the merge.

- **Auto-merge runs on `pull_request_target`, allowed by a policy.** On
  `pull_request` the job would run the PR's own copy of `auto-merge.yml`, and a
  Dependabot PR edits that file's reusable-workflow pin, so a bump, majors
  included, would run unreviewed code with write access. `pull_request_target`
  runs the copy on the default branch. GitHub blocks that event on public repos
  by default, which from December 2026 ended every run in `startup_failure` with
  no job and no log, so each repo carries an Actions policy allowing
  `pull_request_target` for `.github/workflows/auto-merge.yml` alone.

- **CodeQL is not a gate.** Default setup analyzes some Dependabot PRs and skips
  others, reporting a neutral "configurations not found" with no analysis, and a
  ruleset that requires code scanning results blocks a merge whose results never
  arrive. A dependency bump changes manifests and lock files, not the source
  CodeQL reads. Dependabot alerts and the cooldown cover it, plus the dependency
  audit, which blocks `ci gate` on a production advisory: `reusable-node-ci`'s
  `npm audit` and `reusable-python-ci`'s `pip-audit` (see the table below). Any
  CodeQL alert still surfaces from the scan of `main`.

- **Adding auto-merge to a repo: settings first.** Run `configure.sh --apply`
  before merging the PR that adds `auto-merge.yml`. That merge changes
  `dependabot.yml`'s pins, Dependabot opens PRs within seconds, and a job that
  finds the repo setting still off leaves its PR for review, with nothing to run
  it again. The setting does nothing until the workflow asks for it. A public
  repo also needs the Actions policy in
  `settings/actions-policy-auto-merge.json` before that merge, or the first runs
  end in `startup_failure`. `configure.sh --apply` creates it in every public
  repo, so running it before the merge covers that.

- **A fork needs version updates switched on by hand.** Dependabot runs no
  version updates in a fork until someone clicks Enable Dependabot under
  Insights, Dependency graph, Dependabot. No API turns it on or reports it, so
  `configure.sh --diff` cannot catch it, and a valid `dependabot.yml` sits
  unused: atdr.uk kept its v1.1.0 pins through three releases this way. When
  setting up a fork, enable it, then click Check for updates to confirm a job
  runs.

- **Every entry sets a `cooldown`** [dependabot-cooldown], `default-days: 3` in
  the template. Auto-merge rests on it: a compromised release is usually found
  and pulled within days, and without the wait it would have merged itself by
  then. Dependabot now waits three days by default, but that is GitHub's to
  change, so the file says it. A cooldown that only has an `exclude` counts,
  since it shows the wait was considered; an empty one does not, nor one that
  sets the default, minor or patch days to 0, which switches the wait off. The
  check does not judge how long the wait is, or what `include` and `exclude`
  leave out of it. Security updates have no cooldown.

- **Never group security updates** [dependabot-security-group]. In philipsair a
  security group filtered a high advisory out of its own job and still reported
  success, so the alert sat open with nothing to show for it.

## Copilot auto-merge (pilot)

In this repo only, and not yet a reusable workflow: an owner PR that Copilot
approved merges itself once every gate the ruleset requires passes.
`copilot-auto-merge.yml` merges it, and the ruleset refuses the merge until the
gates are green and every review thread is resolved, so a Copilot review with
comments blocks it. The ruleset asks Copilot for a review on each PR and on
every push to it.

- **Whose PRs.** Only the owner's, from a branch in this repo: never a fork,
  never Dependabot (its own auto-merge above covers it), and never a
  release-please PR, so the release stays a human checkpoint before any caller
  picks a change up. A draft is left alone, which is how to hold one back.
- **Only the commit Copilot approved.** The merge goes ahead only while
  Copilot's latest review is an approval of the PR's current head, and once
  GitHub reports the PR mergeable. It names that commit (`--match-head-commit`),
  so GitHub refuses it if a push has moved the head. Not GitHub's auto-merge:
  that stays on across pushes, so a push Copilot never saw could merge if its
  checks passed before anything switched it off.
- **No `pull_request_review` trigger.** GitHub holds a run started by Copilot's
  review for manual approval before any job is read, reportedly starts none for
  an approval without inline comments, and would run the PR's own copy of the
  workflow with a write token. Instead a sweep merges what is ready, started by
  `workflow_run` whenever `ci`, `checks` or `pull-request` finishes, so the last
  of them to finish finds the PR ready. Not when Copilot's review finishes:
  GitHub holds every run Copilot starts for approval, so none starts a sweep.
  Since the review usually lands after CI, the sweep waits while Copilot's
  review check run on the head of a PR it would merge has not appeared or not
  completed, looking at every open PR again every 30 seconds for up to 10
  minutes. Marking a draft ready asks for a review too, often long after CI
  finished, so in this repo `pull-request` also runs then (`ready_for_review`),
  and the sweep it starts waits for that review. The wait never merges anything
  by itself: the merge still needs an approval of the head. A slower review
  falls to an hourly schedule, which also backs the sweep up for what no run
  announces, such as a thread resolved later; GitHub's schedules are best
  effort, and a ten minute one ran once in twelve hours. Making Copilot's
  approval a required gate instead is recorded in atdr/github-boilerplate#111.
  Both triggers run the copy on the default branch, so a PR, including the one
  that changes the workflow, never runs its own version, and it has no
  `workflow_dispatch`, since a manual run can pick a PR branch's copy. Nothing
  from a PR is checked out or run.
- **The branch is deleted after the merge.** GitHub deletes a head branch on
  merge only when a person merges, never for a merge made with `GITHUB_TOKEN`,
  so the sweep deletes it itself, last and apart from the merge, so a failed
  delete never skips the `ci` and `checks` dispatches below. It keeps a branch
  an open PR targets, as a stacked one does, since deleting it would close that
  PR.
- **CI on `main` still runs.** A merge made with `GITHUB_TOKEN` starts no `push`
  workflow, so after each merge the sweep dispatches `ci` and `checks` on the
  default branch, which that token may do. A dispatch runs on the branch tip, so
  if another merge lands before either dispatch the sweep fails with a warning
  naming the commit left without runs of its own; the tip's runs still cover the
  combined result.
- **Risk accepted.** A change can be written by an agent, approved by Copilot
  and merged with no human reading it. The release PR is then the only
  checkpoint before the change reaches caller repos. On its first five PRs here
  Copilot approved every one with no comments, so it is a light filter.

**Extend it** to other repos, as a reusable workflow, once it has merged at
least ten PRs here with no change reverted or fixed afterwards for something a
reviewer should have caught, and with no push after an approval ever seen to
merge. **End it** on the first change that reaches a release PR broken in a way
a reading would have caught, or if Copilot reviews stop arriving reliably:
delete the workflow and drop the ruleset's Copilot review rule.

## Repository settings

Tracked as data in `settings/` and applied by `scripts/configure.sh`;
`configure.sh <repo> --diff` reports where a repo has drifted from them, every
row of the table below included, and exits 1 if it has. A setting it cannot read
stops it with an error rather than counting as off, so it needs admin access.

Actions may create PRs only in a repo that runs release-please, which opens its
release PR with `GITHUB_TOKEN`. New repos default this off, and release-please
then fails after pushing its branch. Everywhere else it stays off, so no
workflow can open or approve a PR it was not built to.

| Setting                             | Value                      |
| ----------------------------------- | -------------------------- |
| Merge methods                       | Squash only                |
| Squash commit title / message       | PR title / commit messages |
| Delete branch on merge              | On                         |
| Auto-merge                          | Where a gate is required   |
| Default workflow token              | Read                       |
| Actions may create PRs              | Only with release-please   |
| Dependabot alerts, security updates | On                         |
| Secret scanning, push protection    | On (public repos)          |
| Private vulnerability reporting     | On (public repos)          |
| CodeQL default setup                | On (public repos)          |
| Ruleset `main`                      | See below (public repos)   |
| Ruleset `release tags`              | See below (public repos)   |
| Actions policy for `auto-merge.yml` | See below (public repos)   |

The ruleset (`settings/ruleset-main.json`) blocks deletion and force pushes,
requires linear history, a PR with resolved conversations and squash merge, and
the gates. No bypass actors, so it binds admins too. Zero required approvals:
these are solo repos. Where the repo runs the Copilot auto-merge pilot, it also
asks Copilot to review each PR and every push to it, which reaches only authors
with Copilot code review, so not Dependabot or release-please. Elsewhere the
rule is dropped, since nothing acts on those reviews. A Copilot approval counts
toward required approvals only where a Copilot setting allows it, and even then
a count of one would leave those two waiting for an approval that never comes.

Two Copilot settings are switched by hand, under Settings, Copilot, Code review.
No API sets or reports them, so `configure.sh` prints a reminder and `--diff`
cannot catch either:

- **Allow Copilot to approve pull requests: on**, wherever Copilot reviews PRs.
  Without it a review with nothing to say is only a comment, and the auto-merge
  pilot, which acts on an approval, never merges. Elsewhere it only makes a
  clean review easy to see. The sign that it is on is a Copilot review marked as
  an approval.
- **Allow Copilot approvals to count toward merge requirements: off.** No repo
  here requires an approval, so it would gain nothing, and it could let
  Copilot's approval stand in for one the ruleset asks of a person.

The exception is a repo whose owner commits straight to the default branch on
purpose, such as a link list where each change is one validated line and a PR
adds ceremony without safety. It commits `.github/admin-bypass`, a file whose
comment says why, and the ruleset then lets the repository admin role bypass it.
Everyone else, Dependabot included, still merges through a gated PR, so the repo
keeps its gates for the changes that need them. The file, not a flag to
`configure.sh`, records the choice, so rerunning `--apply` keeps it.

Only the gates a repo's workflows report are required: a required check that
never reports blocks every merge. A repo that keeps its own workflows instead of
the boilerplate's, such as a template whose workflows must also run in the repos
made from it, gets the rest of the ruleset with no required checks.

The gates need not have run against the latest `main`. Requiring that makes
every open PR, release-please's included, merge `main` in and rerun CI each time
another PR lands, and in a solo repo two PRs rarely collide in a way the gates
would catch. CI on `main` after the merge still does. "Update branch" stays
available for when it is wanted.

`--diff` compares the live ruleset with the one `--apply` would send for that
repo and names each gate, rule, parameter or bypass actor that differs. It
compares only the parameters `settings/ruleset-main.json` sets, because GitHub
adds its own to a rule and each new one would otherwise read as drift in every
repo. So a parameter changed by hand that the file does not set goes unreported;
a rule the file does not have is reported.

**CodeQL runs from default setup, not a workflow.** GitHub reports a repo with
its own CodeQL workflow (advanced setup) as `not-configured`, the same as one
with no scanning, so `--diff` reports drift and names the workflow, or says that
it found none, since it cannot see one called from another repo. Know what
`--apply` does there before running it: default setup disables that workflow and
blocks its uploads. A repo that needs advanced setup is not covered by these
settings.

**Dependabot can pause itself**, after 90 days with one of its PRs open and
nobody acting on any. Security updates then stay enabled but open no PRs, so
`--diff` reports them as paused. Merging or closing a Dependabot PR resumes
them; `--apply` may not, since they already count as enabled.

**Release tags cannot move.** Callers pin the reusable workflows to an exact tag
such as `v1.1.0`, and `reusable-standards.yml` fetches its checker at that
commit, so a moved or deleted tag would change what every caller runs. The
`release tags` ruleset (`settings/ruleset-tags.json`) blocks updating, force
pushing and deleting any tag matching `v*.*.*`. Creating one stays open, since
release-please creates it with `GITHUB_TOKEN`. The pattern is not `v*`:
atdr/latex-build moves its floating `v1` tag on every release, and `build-*` and
`prerelease/*` tags must stay free. It has no bypass actors, even in a repo that
commits `.github/admin-bypass`: committing to the default branch never needs a
release tag moved, and a botched release gets a new version instead.

It is a ruleset rather than GitHub's immutable releases, which lock a release's
assets once it is published. Some repos upload to an existing release
(latex-build with `gh release upload --clobber`, capsule-caffeine from its
release workflows), and the badge would serve nobody: no third party pins these
tags, and the npm and PyPI packages already carry registry provenance.

**The ruleset replaces classic branch protection.** GitHub enforces both, so
protection left over from before a repo adopted the gates still requires the
check names its old workflows reported, and blocks every merge once those checks
are gone. `--diff` reports it as drift. `--apply` warns and prints the command
that removes it, but leaves it in place, since it can hold settings the ruleset
does not.

**`auto-merge.yml` may run on `pull_request_target`.** GitHub blocks that event
in public repos unless an Actions policy allows it, so every public repo gets
the policy in `settings/actions-policy-auto-merge.json`, which allows that event
for that one workflow (see Auto-merge above for why it is that event). A repo
gets it before it has `auto-merge.yml`, so the policy is in place when the PR
adding it merges; it does nothing where the file is absent. `configure.sh` finds
it by name, creates it where it is missing and otherwise updates it in place;
`--diff` reports it missing, or where its enforcement, workflow paths or rules
differ. A private repo gets none, since the block does not apply there, and
neither does a repo whose `auto-merge.yml` runs on any other event, such as
`pull_request`, alone or beside `pull_request_target`, where a policy allowing
only `pull_request_target` would stop those runs; `configure.sh` removes the
policy there, and `--diff` reports it as present. It reads the events from the
workflow's top level `on:`, and stops where it cannot read them for certain
rather than guess.

**The publishing environments' branch policy is the only guard.** The publish
workflows add no branch check of their own, so `npm-release` and `pypi-release`
must allow exactly one branch policy, `branch:main`. `--diff` reports either one
as drift where it is missing, open to any branch or protected branches, or
allows anything besides `main`; `npm-prerelease`, dispatched from any branch on
purpose, only where it is missing. `--apply` deletes every other branch policy
on the two, naming each one, since a branch added in the UI could otherwise mint
the publishing token.

**Private repos on GitHub Free** get no rulesets, branch protection, secret
scanning or private vulnerability reporting. `configure.sh` skips them rather
than failing.

## Files every repo has

- **`AGENTS.md`, with `CLAUDE.md` a symlink to it** [agents-md]. One file every
  tool reads. Stable instructions only: commands, architecture, conventions,
  gotchas. No status, TODOs or changelog. A repo that cannot hold symlinks (one
  with Windows checkouts, say) makes `CLAUDE.md` a real file whose only line is
  `@AGENTS.md`, which Claude Code imports.
- **`.gitattributes`** with `* text=auto` [gitattributes]. More attributes may
  share the line (`* text=auto eol=lf`), as long as none undoes it, as `-text`
  or `binary` after it would.
- **`SECURITY.md`** pointing at private vulnerability reporting, and asking
  reporters not to paste real secrets.
- **`.github/pull_request_template.md`**: What changed, Why, Checks, Test plan.
- **Issue forms** in YAML, with blank issues off.
- **`FUNDING.yml`**.
- **README** badges in this order: package, last commit, CI, coverage. All from
  shields.io with `style=flat-square`, lowercase labels except `CI`, and the CI
  badge on `branch=main` so a failing PR does not turn it red. Then install,
  quick start, configuration, development, contributing, license.

None of them keeps an unfilled `__OWNER__` or `__REPO__` [placeholders]. Since
`apply.sh` fills both in, one left behind means a file was copied from
`template/` by hand.

## Repository profile

A visitor meets a public repo before its README: in search, Explore, Trending,
awesome lists and link unfurls they see only the About box and the social
preview. Every public repo fills in all of it. Private repos are not listed
anywhere, so they skip this section.

- **Description.** One sentence on what the user gets, not how it is built,
  ending in one emoji for the subject. Search and Explore cut it off at about
  100 characters, so the words someone would search for come first; a list of
  supported models or a second sentence goes in the README instead. A fork
  rewrites upstream's description rather than keeping it, since a fork is
  usually published for a reason upstream's text does not mention.
- **Topics.** Five to ten, lowercase and hyphenated. Always the ecosystem topic
  that its users browse by (`homebridge-plugin`, `homekit`, `github-actions`)
  and the language. A word already in the repo name adds nothing, since search
  matches the name anyway.
- **Homepage.** The package's registry page where one is published (npm, PyPI),
  else the docs site, else empty. Never the repo's own URL.
- **Social preview and README banner.** One design in two sizes: a 1280x640 card
  uploaded as the social preview, and a 1280x320 banner cut from it at the top
  of the README, so the two read as one thing. The tagline on both says what the
  description says, in different words. The card carries the name, the tagline,
  the install command and one hero visual, and nothing else, and never shows the
  owner's real data.

The card's sources are committed, so anyone can change a word and render it
again:

| Path                                            | What it is                        |
| ----------------------------------------------- | --------------------------------- |
| `.github/social/src/social-preview.html`        | The card                          |
| `.github/social/src/social-preview-banner.html` | The banner, derived from the card |
| `.github/social/src/card-base.css`              | Shared canvas and type scale      |
| `.github/social/src/` (other files)             | Images the card uses              |
| `.github/social/social-preview.png`             | Rendered card, under 1MB          |
| `.github/social/social-preview-banner.png`      | Rendered banner                   |

The README opens with the banner, above the title, as a Markdown image with an
absolute URL. Not an HTML `<img>`: markdownlint rejects inline HTML (MD033), and
the image already fills the column, so there is nothing for HTML to add.

```markdown
![__REPO__: the tagline](https://raw.githubusercontent.com/__OWNER__/__REPO__/main/.github/social/social-preview-banner.png)
```

A relative path would work on GitHub, but npm and PyPI render the same README
and resolve it against their own sites, where the image does not exist. The alt
text is the name and tagline, which is what the image says.

GitHub has no API for the social preview, so it is uploaded by hand under
Settings, General, Social preview. Description, topics and homepage are set with
`gh repo edit`. Those three are not tracked as files: GitHub's About box already
holds them, and a copy in the repo would drift from it.

`configure.sh <repo> --diff` notes each part a public repo is missing: no
description, a topic count outside five to ten, no homepage while it publishes a
package, or the repo's own URL as homepage, no custom social preview, and a
README without the banner. These are `note:` lines, not drift, and never fail
`--diff`, since `--apply` could fix none of them.

## Markdown

markdownlint-cli2 and mdformat, both run by `reusable-markdown.yml`. mdformat
owns Markdown formatting: a Node repo lists `*.md` in `.prettierignore`, because
Prettier formats it differently and the two would undo each other
[markdown-formatter]. Prose wraps at 80 columns; tables and code blocks are
exempt. mdformat rewraps paragraphs, so editing a sentence never means
rewrapping by hand. `CHANGELOG.md` (generated) and `CLAUDE.md` (a symlink) are
excluded.

This applies to committed `.md` files only. Prose posted to GitHub (issues, PRs,
comments) is never hard wrapped: GitHub renders each newline as a line break.

## Ecosystem specifics

| Topic       | Node                            | Python                             | TeX                                  |
| ----------- | ------------------------------- | ---------------------------------- | ------------------------------------ |
| Local hooks | husky                           | pre-commit                         | pre-commit                           |
| Formatter   | Prettier, `printWidth: 100`     | ruff format                        | tex-fmt                              |
| Audit       | `npm audit`, prod blocking      | `pip-audit`, runtime blocking      | n/a                                  |
| Release     | release-please `node`, npm OIDC | release-please `python`, PyPI OIDC | build releases from atdr/latex-build |
