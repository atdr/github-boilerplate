# Changelog

## [3.0.0](https://github.com/atdr/github-boilerplate/compare/v2.1.0...v3.0.0) (2027-01-02)


### ⚠ BREAKING CHANGES

* **standards:** the standards check fails a job that installs or builds while it holds contents, packages, deployments, pages or attestations as write. Install and build in a job that can only read, and hand over the result.
* **commit-messages:** `reusable-commit-messages.yml` no longer takes a `types` input. The conventions check already failed any repo that set it.
* the reusable workflows are renamed, and the old names are gone. Dependabot changes only the version, so change the path in each `uses:` line as well: `conventional.yml` is now `reusable-commit-messages.yml`, `conventions.yml` is `reusable-standards.yml`, and `markdown.yml`, `node-ci.yml`, `python-ci.yml` and `dependabot-auto-merge.yml` keep their names after a `reusable-` prefix. The names of the required gates do not change.

### Features

* **commit-messages:** share one commitlint config, and check scopes ([#148](https://github.com/atdr/github-boilerplate/issues/148)) ([3a73f5d](https://github.com/atdr/github-boilerplate/commit/3a73f5d7a89251561d998729c7c6686822e05e30))
* name the reusable workflows for what they are ([#146](https://github.com/atdr/github-boilerplate/issues/146)) ([d448d29](https://github.com/atdr/github-boilerplate/commit/d448d292eb13939634e700842b064b07e8261e0e))
* **standards:** keep installs and builds out of every job that can publish ([#151](https://github.com/atdr/github-boilerplate/issues/151)) ([330f0d9](https://github.com/atdr/github-boilerplate/commit/330f0d914bc0ee61cf687ce1b88ac1591a27d3ff))
* **template/python:** publish from publish-release.yml and a pypi-release environment ([#153](https://github.com/atdr/github-boilerplate/issues/153)) ([5c77c92](https://github.com/atdr/github-boilerplate/commit/5c77c92d718b85dd2a445fd718f951965f9238c9))


### Bug Fixes

* **auto-merge:** retry GitHub calls that fail once ([#149](https://github.com/atdr/github-boilerplate/issues/149)) ([e8aa43e](https://github.com/atdr/github-boilerplate/commit/e8aa43e7b9804b99c051c7f4ddae7fb227d04323))
* **commit-messages:** read a repo's scopes with js-yaml 4 or 5 ([#152](https://github.com/atdr/github-boilerplate/issues/152)) ([8d15194](https://github.com/atdr/github-boilerplate/commit/8d151948986b783bf069eab17022d3bca9e5a075))

## [2.1.0](https://github.com/atdr/github-boilerplate/compare/v2.0.0...v2.1.0) (2026-12-28)


### Features

* **configure:** remind the owner of the Copilot approval settings no API can set ([#141](https://github.com/atdr/github-boilerplate/issues/141)) ([ad63a2a](https://github.com/atdr/github-boilerplate/commit/ad63a2a2d6d696ae3bf3427de2a53d426f3de545))
* send test results to Codecov Test Analytics ([#138](https://github.com/atdr/github-boilerplate/issues/138)) ([4d6b434](https://github.com/atdr/github-boilerplate/commit/4d6b434f32da24c2d28b2b66b29e79e3b45df6de))


### Bug Fixes

* **template:** define commit scopes, and use deps-dev where every dependency is tooling ([#136](https://github.com/atdr/github-boilerplate/issues/136)) ([8002df4](https://github.com/atdr/github-boilerplate/commit/8002df4889ec2a34d9338c12ed78038a9104411e))
* **template:** use the deps-dev scope for development dependency bumps ([#134](https://github.com/atdr/github-boilerplate/issues/134)) ([04a0dc1](https://github.com/atdr/github-boilerplate/commit/04a0dc1dc8ce43cf3721e8b7c4a075d5fcec23ec))

## [2.0.0](https://github.com/atdr/github-boilerplate/compare/v1.7.0...v2.0.0) (2026-12-28)


### ⚠ BREAKING CHANGES

* **conventions:** the conventions check has new and tighter rules that a passing repo can fail. Before taking this release, change what applies. (1) `dependabot-cooldown`: give every entry in dependabot.yml a `cooldown`, such as `default-days: 3`, and set no default, minor or patch days to 0. (2) `gate-needs`: list every other job in the `needs` of the job named `<workflow> gate`, or record one that only reports as `# gate-exempt: <job id>: <reason>` directly above `needs`. (3) `workflow-permissions`: set top level `permissions` to `{}` or to named scopes at `read` or `none`, and move each write to the job that uses it, together with the reads that job needs. (4) `pull-request-target`: move any step that fetches a pull request's code out of a workflow triggered by `pull_request_target`. (5) `status-functions`: call `always()`, `cancelled()`, `success()` and `failure()` only in a job's or step's `if`. (6) `commit-types`: set commitlint's `type-enum` rule at level 2, in whichever config file commitlint reads. A file the repo does not own can be listed in .github/conventions-exempt.yml instead.
* **python-ci:** a caller relying on the default `python-versions` list now also tests 3.15, and can pass its own `python-versions` to opt out.

### Features

* **conventions:** enforce cooldowns, gate needs, read only permissions and safe triggers ([84ed24c](https://github.com/atdr/github-boilerplate/commit/84ed24c3b44c4b5955051fc24a0ac88d6fe1ece8))
* **python-ci:** test Python 3.15 by default ([a31eb59](https://github.com/atdr/github-boilerplate/commit/a31eb597f74a5a0cb2707c41891ecee27b2b73a6))
* **template:** let Dependabot bump the mdformat hook pins in Python and TeX repos ([#133](https://github.com/atdr/github-boilerplate/issues/133)) ([a566db0](https://github.com/atdr/github-boilerplate/commit/a566db02f4b83cb7da07d93f3e407ca384ed79a2))


### Bug Fixes

* **conventions:** accept multi-ecosystem Dependabot groups, and group the mdformat pins ([#131](https://github.com/atdr/github-boilerplate/issues/131)) ([c0f84c5](https://github.com/atdr/github-boilerplate/commit/c0f84c52193c5f3a41ef7316e140ad2a4239218b))
* **deps:** Bump mdformat-frontmatter ([14a4a61](https://github.com/atdr/github-boilerplate/commit/14a4a610fe3ea04ca69d21c542f77f29279f3b69))
* **deps:** Bump the "caller-pins" group with 2 updates across multiple ecosystems ([#132](https://github.com/atdr/github-boilerplate/issues/132)) ([14a4a61](https://github.com/atdr/github-boilerplate/commit/14a4a610fe3ea04ca69d21c542f77f29279f3b69))

## [1.7.0](https://github.com/atdr/github-boilerplate/compare/v1.6.0...v1.7.0) (2026-12-23)


### Features

* **configure:** report main ruleset and security feature drift in --diff ([#124](https://github.com/atdr/github-boilerplate/issues/124)) ([3ea930b](https://github.com/atdr/github-boilerplate/commit/3ea930b90352e7fbaa0904df75476e3dbf36f91d))
* **conventions:** let a repo exempt files it does not own, and relax four literal rules ([#122](https://github.com/atdr/github-boilerplate/issues/122)) ([5575916](https://github.com/atdr/github-boilerplate/commit/557591613e624bd1eaf10b0017855ae22c12bc55))
* **scripts:** report how a repo's copies differ from the template it pins ([#123](https://github.com/atdr/github-boilerplate/issues/123)) ([0125072](https://github.com/atdr/github-boilerplate/commit/01250728e51b00211234dbdf80d1ccf1d8bf8205))

## [1.6.0](https://github.com/atdr/github-boilerplate/compare/v1.5.0...v1.6.0) (2026-12-21)


### Features

* **configure:** read a gate named by event, and document the gate's cancel, name and exempt rules ([#117](https://github.com/atdr/github-boilerplate/issues/117)) ([92f2f76](https://github.com/atdr/github-boilerplate/commit/92f2f767e2b90f126940c60e0413956c2df64c1f))
* **template:** pin actions by commit SHA in jobs that can write, publish or feed a publish ([#115](https://github.com/atdr/github-boilerplate/issues/115)) ([506f37f](https://github.com/atdr/github-boilerplate/commit/506f37f01e919d79cb2fd1c9cde392b5e3e246b7))


### Bug Fixes

* **gate:** fail on any result other than success or skipped ([#118](https://github.com/atdr/github-boilerplate/issues/118)) ([f5ff76e](https://github.com/atdr/github-boilerplate/commit/f5ff76ec010bab631e8367ab22105109f595fc5b))

## [1.5.0](https://github.com/atdr/github-boilerplate/compare/v1.4.0...v1.5.0) (2026-12-21)


### Features

* **configure:** create the auto-merge Actions policy on public repos ([#107](https://github.com/atdr/github-boilerplate/issues/107)) ([3e08dc3](https://github.com/atdr/github-boilerplate/commit/3e08dc3491fae28f33119021db160635ab21b717))
* **configure:** note missing repository profile parts in --diff ([#91](https://github.com/atdr/github-boilerplate/issues/91)) ([ea5b08a](https://github.com/atdr/github-boilerplate/commit/ea5b08ad448fecb2debe3a07eb66b889ec90e2ea))
* **configure:** protect release tags with a tag ruleset ([#85](https://github.com/atdr/github-boilerplate/issues/85)) ([151f392](https://github.com/atdr/github-boilerplate/commit/151f392ea2a053b27075ae6d3c209d45c8180d05))
* **conventions:** fail a job that builds where it can mint a credential ([#101](https://github.com/atdr/github-boilerplate/issues/101)) ([c2f7dea](https://github.com/atdr/github-boilerplate/commit/c2f7dea78e6eb31cb416338b9439503a87af0f57))


### Bug Fixes

* **deps:** Bump astral-sh/setup-uv in / ([#92](https://github.com/atdr/github-boilerplate/issues/92)) ([623292e](https://github.com/atdr/github-boilerplate/commit/623292ec3963bbf13888b23b0e93e01391456bb7))
* **deps:** Bump pyyaml from 6.0.4 to 6.0.5 in /scripts ([#106](https://github.com/atdr/github-boilerplate/issues/106)) ([c49713f](https://github.com/atdr/github-boilerplate/commit/c49713f6bf5fe3e26890d9cbfd36110c567a1d85))
* **template:** build Python distributions with uv ([#109](https://github.com/atdr/github-boilerplate/issues/109)) ([0df6310](https://github.com/atdr/github-boilerplate/commit/0df63109261c00136ea68a1b98cb5dc6ae6b1a49))
* **template:** explain three choices in the Python release workflow ([#108](https://github.com/atdr/github-boilerplate/issues/108)) ([28226fc](https://github.com/atdr/github-boilerplate/commit/28226fcb924410d803e4295cc7314edca7269e1d))
* **template:** give npm publish a ./ path to the tarball ([#103](https://github.com/atdr/github-boilerplate/issues/103)) ([b074da1](https://github.com/atdr/github-boilerplate/commit/b074da11a581691428b858bfa665c45ec8f2bd91))
* **template:** run auto-merge on pull_request_target again ([#102](https://github.com/atdr/github-boilerplate/issues/102)) ([a80d52a](https://github.com/atdr/github-boilerplate/commit/a80d52abb68e412621ee079922e36403cba69058))
* **template:** run auto-merge on pull_request, not pull_request_target ([#93](https://github.com/atdr/github-boilerplate/issues/93)) ([0a93eb1](https://github.com/atdr/github-boilerplate/commit/0a93eb1df882d8adc5ca150d153da873954aa527))

## [1.4.0](https://github.com/atdr/github-boilerplate/compare/v1.3.0...v1.4.0) (2026-11-29)


### Features

* **template:** build in one job and publish from another ([#80](https://github.com/atdr/github-boilerplate/issues/80)) ([e132f80](https://github.com/atdr/github-boilerplate/commit/e132f802efbe408338d80758d69a9cd5ccd6f55d))


### Bug Fixes

* **configure:** check and enforce the publishing environments' branch policy ([#81](https://github.com/atdr/github-boilerplate/issues/81)) ([80df2ea](https://github.com/atdr/github-boilerplate/commit/80df2ea8b68191ff6ced2195b2397be1d4d57ea7))
* **deps:** Bump astral-sh/setup-uv in / ([#83](https://github.com/atdr/github-boilerplate/issues/83)) ([9fe6785](https://github.com/atdr/github-boilerplate/commit/9fe678522a830ccf2b4fdb06a882c8b47759b53e))
* **deps:** Bump pyyaml from 6.0.3 to 6.0.4 in /scripts ([#87](https://github.com/atdr/github-boilerplate/issues/87)) ([748ed67](https://github.com/atdr/github-boilerplate/commit/748ed67e10da5459bce20863d8096cee2c03707c))
* **template:** write prerelease examples as X.Y.Z-beta.N ([#84](https://github.com/atdr/github-boilerplate/issues/84)) ([51720e6](https://github.com/atdr/github-boilerplate/commit/51720e6f44db610aa701fadaa7c0b854d609979f))

## [1.3.0](https://github.com/atdr/github-boilerplate/compare/v1.2.0...v1.3.0) (2026-11-17)


### Features

* **auto-merge:** pilot auto-merge for owner PRs that Copilot approved ([#79](https://github.com/atdr/github-boilerplate/issues/79)) ([ea2f711](https://github.com/atdr/github-boilerplate/commit/ea2f711aaa2c89ba4ebbb877f7eebb76a0473748))
* **python-ci:** audit runtime dependencies with pip-audit ([#74](https://github.com/atdr/github-boilerplate/issues/74)) ([eb14453](https://github.com/atdr/github-boilerplate/commit/eb14453197334509766424f71ec1ea5f0bbb5578))
* **template:** run the release workflows on a daily schedule ([#72](https://github.com/atdr/github-boilerplate/issues/72)) ([6c3bac4](https://github.com/atdr/github-boilerplate/commit/6c3bac4039e51158ca6cb79d85c29c9b95e2e776))


### Bug Fixes

* **configure:** require a gate only where its job exists ([#73](https://github.com/atdr/github-boilerplate/issues/73)) ([070d8e6](https://github.com/atdr/github-boilerplate/commit/070d8e6065579afed09b0c3106d1a7d3ae27dd1f))

## [1.2.0](https://github.com/atdr/github-boilerplate/compare/v1.1.0...v1.2.0) (2026-11-16)


### Features

* **template:** link each publish deployment to its registry page ([#48](https://github.com/atdr/github-boilerplate/issues/48)) ([1736a5f](https://github.com/atdr/github-boilerplate/commit/1736a5ff9687d9d22c655115ca23fe2b37281228))


### Bug Fixes

* **apply:** guard the empty copied array under bash 3.2 ([#70](https://github.com/atdr/github-boilerplate/issues/70)) ([7f77f25](https://github.com/atdr/github-boilerplate/commit/7f77f25da90a0a9527181b3819010170bb1a0a13))
* **auto-merge:** switch auto-merge off when a bump stops qualifying ([#69](https://github.com/atdr/github-boilerplate/issues/69)) ([8f84107](https://github.com/atdr/github-boilerplate/commit/8f841077334d4ac3a2c64105b19826cc82744cb5))
* **configure:** reject arguments after the mode ([#66](https://github.com/atdr/github-boilerplate/issues/66)) ([7308b6d](https://github.com/atdr/github-boilerplate/commit/7308b6d92844afec375a7afcf033c2ff9228475f))
* **template:** keep .env.example trackable outside Node ([#68](https://github.com/atdr/github-boilerplate/issues/68)) ([b026b9c](https://github.com/atdr/github-boilerplate/commit/b026b9cdd2e47219b85aa63a622ccb8bc6c4f335))
* **template:** match pre-commit mdformat pins to the CI pins ([#67](https://github.com/atdr/github-boilerplate/issues/67)) ([41b226e](https://github.com/atdr/github-boilerplate/commit/41b226e2e5206eba8398636d551e947ec070e8e3))

## [1.1.0](https://github.com/atdr/github-boilerplate/compare/v1.0.0...v1.1.0) (2026-11-15)


### Features

* auto-merge Dependabot's patch and minor bumps ([#44](https://github.com/atdr/github-boilerplate/issues/44)) ([875b55f](https://github.com/atdr/github-boilerplate/commit/875b55f625b91e8fa79e95dfc21f1d56c45d4c71))

## [1.0.0](https://github.com/atdr/github-boilerplate/compare/v0.4.0...v1.0.0) (2026-11-15)


### Features

* **configure:** let a repo opt its admin out of the ruleset ([#40](https://github.com/atdr/github-boilerplate/issues/40)) ([e5bcc32](https://github.com/atdr/github-boilerplate/commit/e5bcc32e79a791daac1021682b2062723598ae21))


### Miscellaneous Chores

* release 1.0.0 ([#43](https://github.com/atdr/github-boilerplate/issues/43)) ([5951b2e](https://github.com/atdr/github-boilerplate/commit/5951b2e7d2a817213939275adf286d5e2351f3e7))

## [0.4.0](https://github.com/atdr/github-boilerplate/compare/v0.3.2...v0.4.0) (2026-11-08)


### ⚠ BREAKING CHANGES

* **conventions:** the conventions check fails on a codecov.yml that sets `informational: true` on either status or has no `threshold` on `project`. Update codecov.yml to match template/python/codecov.yml when taking this release.

### Features

* **conventions:** require Codecov statuses that can fail ([#38](https://github.com/atdr/github-boilerplate/issues/38)) ([868f834](https://github.com/atdr/github-boilerplate/commit/868f834b09a9e40c3e8d8ad2767d59e83db84f58))


### Bug Fixes

* **configure:** report classic branch protection the ruleset leaves ([#37](https://github.com/atdr/github-boilerplate/issues/37)) ([c9e4119](https://github.com/atdr/github-boilerplate/commit/c9e41198a244bcf6560cb88d7ad7207cd4eb090d))
* **tex:** note the package list fallback branch in compile.yml ([#33](https://github.com/atdr/github-boilerplate/issues/33)) ([18d5878](https://github.com/atdr/github-boilerplate/commit/18d587825df7572ded5bac891a4c279e35ec5497))

## [0.3.2](https://github.com/atdr/github-boilerplate/compare/v0.3.1...v0.3.2) (2026-11-07)


### Bug Fixes

* **deps:** Bump astral-sh/setup-uv in / ([#31](https://github.com/atdr/github-boilerplate/issues/31)) ([395d25d](https://github.com/atdr/github-boilerplate/commit/395d25d034910b686de796d33ac59d8b42a47b41))
* **deps:** Bump mdformat-frontmatter from 2.1.2 to 2.2.0 in /scripts ([#28](https://github.com/atdr/github-boilerplate/issues/28)) ([571b38a](https://github.com/atdr/github-boilerplate/commit/571b38abfdee6d529dfd14e157f7e78c542624b6))
* **template:** state a security policy that holds without release-please ([#27](https://github.com/atdr/github-boilerplate/issues/27)) ([189ad4a](https://github.com/atdr/github-boilerplate/commit/189ad4ac695bf792656daf07baf52eafe713759f))

## [0.3.1](https://github.com/atdr/github-boilerplate/compare/v0.3.0...v0.3.1) (2026-10-31)


### Bug Fixes

* **template:** leave .bib files to the reference manager, as CI does ([#24](https://github.com/atdr/github-boilerplate/issues/24)) ([67cf2f0](https://github.com/atdr/github-boilerplate/commit/67cf2f0c0a46de161fdba10afd50fccca8fd2f11))
* **template:** ship codecov.yml only with the Node and Python overlays ([#25](https://github.com/atdr/github-boilerplate/issues/25)) ([8cbce9b](https://github.com/atdr/github-boilerplate/commit/8cbce9b4e77a561de5585ed5e83ab0668a77e791))

## [0.3.0](https://github.com/atdr/github-boilerplate/compare/v0.2.3...v0.3.0) (2026-10-31)


### Features

* **scripts:** require only the gates a repo's workflows report ([#20](https://github.com/atdr/github-boilerplate/issues/20)) ([656799e](https://github.com/atdr/github-boilerplate/commit/656799eb9d6bb9b38f5131f988f1c700694b610f))
* **scripts:** show how a repo's copies differ from the template ([#22](https://github.com/atdr/github-boilerplate/issues/22)) ([cef2ab2](https://github.com/atdr/github-boilerplate/commit/cef2ab2a30cf4157a9baf3c81155dee29ddfdef5))


### Bug Fixes

* **deps:** Bump DavidAnson/markdownlint-cli2-action in / ([#19](https://github.com/atdr/github-boilerplate/issues/19)) ([3254a4b](https://github.com/atdr/github-boilerplate/commit/3254a4b79f1abc1849a8286d33e9416c8c1038ff))
* **template:** keep manual TeX runs, and run mdformat's hook on Python 3.13 ([#23](https://github.com/atdr/github-boilerplate/issues/23)) ([15ce352](https://github.com/atdr/github-boilerplate/commit/15ce35278bf0b47dd9a8bc4ecd74cfa1a63828c2))

## [0.2.3](https://github.com/atdr/github-boilerplate/compare/v0.2.2...v0.2.3) (2026-10-29)


### Bug Fixes

* **template:** give CI runs on main a concurrency group each ([#16](https://github.com/atdr/github-boilerplate/issues/16)) ([92f73f9](https://github.com/atdr/github-boilerplate/commit/92f73f9abc8c32047177467f24add4a1aab8953b))
* **template:** let atdr's own actions skip Dependabot's cooldown ([#18](https://github.com/atdr/github-boilerplate/issues/18)) ([62abab6](https://github.com/atdr/github-boilerplate/commit/62abab6355daf2394a86face921a04df6c00fa89))

## [0.2.2](https://github.com/atdr/github-boilerplate/compare/v0.2.1...v0.2.2) (2026-10-29)


### Bug Fixes

* **workflows:** keep GitHub alert markers on their own line under mdformat ([#15](https://github.com/atdr/github-boilerplate/issues/15)) ([85a9fbe](https://github.com/atdr/github-boilerplate/commit/85a9fbe8484eb95a2d1fc1da512f00c450554f34))
* **workflows:** keep Markdown footnotes intact under mdformat ([#13](https://github.com/atdr/github-boilerplate/issues/13)) ([0cbbe49](https://github.com/atdr/github-boilerplate/commit/0cbbe4910c1b1d52a6f2b61a266092cd4ed7efc0))

## [0.2.1](https://github.com/atdr/github-boilerplate/compare/v0.2.0...v0.2.1) (2026-10-27)


### Bug Fixes

* **scripts:** create only the environments a repo's workflows name ([#9](https://github.com/atdr/github-boilerplate/issues/9)) ([52056cb](https://github.com/atdr/github-boilerplate/commit/52056cbb7a86a1aa72e5a6daae5a50952312eb47))
* **settings:** stop requiring PRs to be up to date with main ([#12](https://github.com/atdr/github-boilerplate/issues/12)) ([1427053](https://github.com/atdr/github-boilerplate/commit/14270535485cfce8e79b7aaf37369cc36694ee51))

## [0.2.0](https://github.com/atdr/github-boilerplate/compare/v0.1.0...v0.2.0) (2026-10-25)


### Features

* **workflows:** install uv projects from their lockfile in python-ci ([#8](https://github.com/atdr/github-boilerplate/issues/8)) ([3428401](https://github.com/atdr/github-boilerplate/commit/34284015f57b5b60b39be487266378ecdfa17720))


### Bug Fixes

* **template:** make the template coexist with Node repos' formatters ([#6](https://github.com/atdr/github-boilerplate/issues/6)) ([2102381](https://github.com/atdr/github-boilerplate/commit/2102381b81e347b518880d04dff1982d4e07d287))

## 0.1.0 (2026-10-25)


### Features

* scaffold reusable workflows, template and apply scripts ([#1](https://github.com/atdr/github-boilerplate/issues/1)) ([1797872](https://github.com/atdr/github-boilerplate/commit/17978725291ae8acd9f826275ee082514313d155))


### Bug Fixes

* **dependabot:** one PR per action bump, and group Python dev updates ([#5](https://github.com/atdr/github-boilerplate/issues/5)) ([0b776a0](https://github.com/atdr/github-boilerplate/commit/0b776a078ee34d20f4109a1af8e3f5d7752ab0a2))
* **release:** bump template pins and track repository settings ([#2](https://github.com/atdr/github-boilerplate/issues/2)) ([f4b456b](https://github.com/atdr/github-boilerplate/commit/f4b456b638f2434bc2370a5e290f38acfe722b65))
* **release:** start at 0.1.0 instead of release-please's 1.0.0 ([#4](https://github.com/atdr/github-boilerplate/issues/4)) ([cb14ee0](https://github.com/atdr/github-boilerplate/commit/cb14ee0bfc08880289149cc4c87f41aaa094a970))
