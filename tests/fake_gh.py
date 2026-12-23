"""A stand-in `gh` for running scripts/configure.sh with no network.

`FakeRepo` holds one repo's live state as data (`repo.state`), and the `gh` it
puts on PATH answers `gh api` from it in the shapes GitHub uses. Writes
change the state, so an --apply is visible to the --diff that follows it.

Anything it does not model (an endpoint, a method, a flag, a body key) is
recorded and fails the test, even where configure.sh would swallow the error.
"""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import sys
import traceback
from fnmatch import fnmatchcase
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
SETTINGS = ROOT / "settings"
SCRIPT = ROOT / "scripts" / "configure.sh"
SLUG = "example/repo"
BASE = f"repos/{SLUG}"
STAMP = "2026-01-01T00:00:00.000+00:00"
GITHUB_ACTIONS_APP = 15368


def setting(name: str) -> dict:
    return json.loads((SETTINGS / name).read_text())


def template_files(*overlays: str) -> dict[str, str]:
    """The .github files an overlay gives a repo, a later overlay winning."""
    files = {}
    for overlay in overlays:
        top = ROOT / "template" / overlay
        for path in sorted((top / ".github").rglob("*")):
            if path.is_file():
                files[path.relative_to(top).as_posix()] = path.read_text()
    return files


def tracked_main_ruleset(
    gates: tuple[str, ...], admin_bypass: bool = False, copilot_review: bool = False
) -> dict:
    """The main ruleset configure.sh sends for these gates (`ci`, `checks`, ...)."""
    result = subprocess.run(
        [
            "jq",
            "--arg",
            "gates",
            "".join(f"{stem} gate\n" for stem in gates),
            "--arg",
            "admin_bypass",
            json.dumps(admin_bypass),
            "--arg",
            "copilot_review",
            json.dumps(copilot_review),
            "-f",
            str(ROOT / "scripts/ruleset.jq"),
            str(SETTINGS / "ruleset-main.json"),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(result.stdout)


def new_repository_state() -> dict:
    """A public repo as GitHub creates it: nothing this repo tracks is set."""
    return {
        "repository": {
            "visibility": "public",
            "default_branch": "main",
            "allow_squash_merge": True,
            "allow_merge_commit": True,
            "allow_rebase_merge": True,
            "squash_merge_commit_title": "COMMIT_OR_PR_TITLE",
            "squash_merge_commit_message": "COMMIT_MESSAGES",
            "delete_branch_on_merge": False,
            "allow_update_branch": False,
            "allow_auto_merge": False,
            "description": None,
            "homepage": None,
            "topics": [],
            "security_and_analysis": {
                "secret_scanning": {"status": "disabled"},
                "secret_scanning_push_protection": {"status": "disabled"},
            },
        },
        "social_preview": False,
        "actions_workflow": {
            "default_workflow_permissions": "write",
            "can_approve_pull_request_reviews": False,
        },
        "security": {
            "vulnerability_alerts": False,
            "automated_security_fixes": False,
            # Set by Dependabot itself, after 90 days of PRs nobody touched.
            "security_updates_paused": False,
            "private_vulnerability_reporting": False,
            "code_scanning": "not-configured",
        },
        "files": {},
        "rulesets": [],
        # Organization rulesets, listed unless a caller asks for the repo's own.
        "parent_rulesets": [],
        "policies": [],
        # name: {"policy": deployment_branch_policy, "branches": [{id, name, type}]}
        "environments": {},
        # None, or the status checks classic branch protection requires.
        "protection": None,
        "failures": [],
    }


class FakeRepo:
    """One repo behind a fake gh, and the runs of configure.sh against it.

    By default the live state is in step with settings/ for the shape given:
    `files` is what the default branch holds (path to text), `gates` the gate
    stems its workflows report, `release_please` whether they run it and
    `environments` the publishing environments they name. `.github/admin-bypass`
    and copilot-auto-merge.yml are read off `files`. With `in_step=False` the
    repo is as GitHub creates it. Change `state` freely between runs.
    """

    def __init__(
        self,
        root: Path,
        *,
        visibility: str = "public",
        files: dict[str, str] | None = None,
        gates: tuple[str, ...] = (),
        release_please: bool = False,
        environments: tuple[str, ...] = (),
        in_step: bool = True,
    ):
        self.dir = root / "gh"
        bin_dir = self.dir / "bin"
        bin_dir.mkdir(parents=True)
        gh = bin_dir / "gh"
        # Imported rather than run as a script, so its bytecode is cached: one
        # run of configure.sh starts this many times over.
        load = f"import sys; sys.path.append({str(ROOT / 'tests')!r}); import fake_gh"
        gh.write_text(
            f'#!/bin/sh\nexec "{sys.executable}" -I -S -c "{load}; sys.exit(fake_gh.main())" "$@"\n'
        )
        gh.chmod(0o755)
        (bin_dir / "jq").symlink_to(shutil.which("jq"))
        self.state = new_repository_state()
        self.state["files"] = dict(files or {})
        self.state["repository"]["visibility"] = visibility
        self.log: list[dict] = []
        if in_step:
            self._bring_into_step(gates, release_please, environments)

    def _bring_into_step(self, gates, release_please, environments):
        state = self.state
        public = state["repository"]["visibility"] == "public"
        state["repository"].update(setting("repository.json"))
        state["repository"]["allow_auto_merge"] = public and bool(gates)
        state["actions_workflow"] = setting("actions-workflow.json")
        if release_please:
            state["actions_workflow"].update(setting("actions-workflow-release-please.json"))
        state["security"].update(vulnerability_alerts=True, automated_security_fixes=True)
        for name in environments:
            main = name != "npm-prerelease"
            state["environments"][name] = {
                "policy": {"protected_branches": False, "custom_branch_policies": True}
                if main
                else None,
                "branches": [{"id": 1, "name": "main", "type": "branch"}] if main else [],
            }
        if not public:
            return
        state["repository"].update(
            security_and_analysis=setting("security-public.json")["security_and_analysis"],
            description="An example",
            topics=["a", "b", "c", "d", "e"],
            homepage="https://example.com",
        )
        state["social_preview"] = True
        state["files"].setdefault("README.md", "![](.github/social/social-preview-banner.png)\n")
        state["security"].update(private_vulnerability_reporting=True, code_scanning="configured")
        main = tracked_main_ruleset(
            gates,
            admin_bypass=".github/admin-bypass" in state["files"],
            copilot_review=".github/workflows/copilot-auto-merge.yml" in state["files"],
        )
        state["rulesets"] = [{"id": 1, **main}, {"id": 2, **setting("ruleset-tags.json")}]
        state["policies"] = [{"id": 1, **setting("actions-policy-auto-merge.json")}]

    def fail(self, method: str, endpoint: str, status: int = 500) -> None:
        """Make matching calls fail. `endpoint` is a glob below repos/example/repo/."""
        self.state["failures"].append([method, endpoint, status])

    def configure(self, *args: str) -> subprocess.CompletedProcess:
        state_path, log_path = self.dir / "state.json", self.dir / "calls"
        errors = self.dir / "errors"
        state_path.write_text(json.dumps(self.state))
        log_path.write_text("")
        result = subprocess.run(
            ["/bin/bash", str(SCRIPT), SLUG, *args],
            env={
                "PATH": f"{self.dir / 'bin'}:/usr/bin:/bin",
                "HOME": str(self.dir),
                "FAKE_GH_DIR": str(self.dir),
            },
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
        )
        assert not errors.exists(), errors.read_text() + result.stderr
        self.state = json.loads(state_path.read_text())
        self.log = [json.loads(line) for line in log_path.read_text().splitlines()]
        return result

    @property
    def calls(self) -> list[str]:
        """The last run's gh calls, each as its arguments joined by spaces."""
        return [" ".join(entry["argv"]) for entry in self.log]

    @property
    def writes(self) -> list[dict]:
        """The last run's writing calls: {argv, method, endpoint, body}."""
        return [e for e in self.log if e["method"] != "GET" and e["endpoint"] != "graphql"]


# Everything below runs inside the `gh` process.


class Unmodelled(Exception):
    pass


class HTTPError(Exception):
    def __init__(self, status: int, message: str):
        self.status, self.message = status, message


def not_found(message: str = "Not Found"):
    raise HTTPError(404, message)


def parse(argv: list[str]) -> dict:
    if argv[:1] != ["api"]:
        raise Unmodelled("only `gh api` is modelled")
    call = {"method": None, "endpoint": None, "jq": None, "silent": False, "fields": {}}
    call["input"] = None
    args = iter(argv[1:])
    for arg in args:
        if arg == "-X":
            call["method"] = next(args)
        elif arg == "--jq":
            call["jq"] = next(args)
        elif arg == "--input":
            call["input"] = next(args)
        elif arg == "-f":
            key, value = next(args).split("=", 1)
            call["fields"][key] = value
        elif arg == "-F":
            # gh types these: true, false, null and integers are not strings.
            key, value = next(args).split("=", 1)
            typed = value in ("true", "false", "null") or value.lstrip("-").isdigit()
            call["fields"][key] = json.loads(value) if typed else value
        elif arg == "--silent":
            call["silent"] = True
        elif arg == "--paginate":
            pass
        elif arg.startswith("-") or call["endpoint"] is not None:
            raise Unmodelled(f"argument {arg!r}")
        else:
            call["endpoint"] = arg
    if call["endpoint"] is None:
        raise Unmodelled("no endpoint")
    if call["method"] is None:
        sends = call["fields"] or call["input"]
        call["method"] = "POST" if sends else "GET"
    return call


def only_keys(body: dict, allowed) -> dict:
    extra = sorted(set(body) - set(allowed))
    if extra or not body:
        raise Unmodelled(f"body keys {extra or 'none'}")
    return body


def contents_entry(path: str, kind: str = "file") -> dict:
    return {"name": path.rsplit("/", 1)[-1], "path": path, "type": kind, "sha": "0" * 40}


def encoded(path: str, text: str) -> dict:
    # Wrapped at 60 columns or so, as GitHub sends it.
    content = base64.encodebytes(text.encode()).decode()
    return {**contents_entry(path), "encoding": "base64", "content": content}


class Server:
    def __init__(self, state: dict):
        self.state = state
        self.repository = state["repository"]
        self.public = self.repository["visibility"] == "public"
        self.files = state["files"]
        self.security = state["security"]

    def need_public(self):
        if not self.public:
            raise HTTPError(
                403,
                "Upgrade to GitHub Pro or make this repository public to enable this feature.",
            )

    def next_id(self, items: list[dict]) -> int:
        return max([item["id"] for item in items], default=0) + 1

    def get_repo(self) -> dict:
        owner, name = SLUG.split("/")
        repository = dict(
            self.repository,
            name=name,
            full_name=SLUG,
            owner={"login": owner},
            private=not self.public,
        )
        if not self.public:
            repository["security_and_analysis"] = None
        else:
            fixes = "enabled" if self.security["automated_security_fixes"] else "disabled"
            repository["security_and_analysis"] = dict(
                repository["security_and_analysis"],
                dependabot_security_updates={"status": fixes},
            )
        return repository

    def patch_repo(self, body: dict):
        allowed = [*setting("repository.json"), "allow_auto_merge", "security_and_analysis"]
        only_keys(body, allowed)
        body = dict(body)
        analysis = body.pop("security_and_analysis", None)
        if analysis is not None:
            if not self.public:
                raise Unmodelled("security_and_analysis in a private repo")
            only_keys(analysis, setting("security-public.json")["security_and_analysis"])
            self.repository["security_and_analysis"].update(analysis)
        self.repository.update(body)

    def ruleset_summary(self, ruleset: dict) -> dict:
        number = ruleset["id"]
        return {
            "id": number,
            "name": ruleset["name"],
            "target": ruleset.get("target", "branch"),
            "source_type": "Repository",
            "source": SLUG,
            "enforcement": ruleset.get("enforcement", "active"),
            "node_id": f"RRS_{number}",
            "_links": {"self": {"href": f"https://api.github.com/{BASE}/rulesets/{number}"}},
            "created_at": STAMP,
            "updated_at": STAMP,
        }

    def read_ruleset(self, ruleset: dict) -> dict:
        # What GitHub adds on reading, including parameters nobody sent. It
        # leaves bypass_actors out for a caller who can't edit the ruleset, so
        # a state with none stays without.
        full = {**self.ruleset_summary(ruleset), "current_user_can_bypass": "never", **ruleset}
        full = json.loads(json.dumps(full))
        for rule in full.get("rules", []):
            if rule["type"] == "pull_request" and "parameters" in rule:
                rule["parameters"].setdefault("required_reviewers", [])
                rule["parameters"].setdefault(
                    "require_extra_approval_for_unattributed_changes", True
                )
        return full

    def read_policy(self, policy: dict, detail: bool) -> dict:
        number = policy["id"]
        full = {
            "id": number,
            "name": policy["name"],
            "target": "actions",
            "source_type": "Repository",
            "source": SLUG,
            "enforcement": policy["enforcement"],
            "node_id": f"ACT_{number}",
            "_links": {
                "self": {"href": f"https://api.github.com/{BASE}/actions/policies/{number}"}
            },
            "created_at": STAMP,
            "updated_at": STAMP,
        }
        if detail:
            full.update(conditions=policy["conditions"], rules=policy["rules"])
        return full

    def handle(self, method: str, endpoint: str, body, fields: dict):
        """The response as a value, None for one with no body."""
        if endpoint == "graphql":
            return self.graphql(method, fields)
        if endpoint != BASE and not endpoint.startswith(BASE + "/"):
            raise Unmodelled(f"endpoint {endpoint}")
        path, _, query = endpoint[len(BASE) :].lstrip("/").partition("?")
        for failing_method, pattern, status in self.state["failures"]:
            if failing_method in (method, "*") and fnmatchcase(path, pattern):
                raise HTTPError(status, "Server Error")
        if query and (path, query) != ("rulesets", "includes_parents=false"):
            raise Unmodelled(f"query {query!r} on {path!r}")
        for pattern, name in ROUTES:
            match = re.fullmatch(pattern, path)
            if match:
                handler = getattr(self, f"{method.lower()}_{name}", None)
                if handler is None:
                    break
                extra = {"own_only": bool(query)} if (method, name) == ("GET", "rulesets") else {}
                if method in ("POST", "PUT", "PATCH") and body is None:
                    body = fields or None
                if body is not None:
                    extra["body"] = body
                return handler(*match.groups(), **extra)
        raise Unmodelled(f"{method} {endpoint}")

    def graphql(self, method: str, fields: dict):
        owner, name = SLUG.split("/")
        if (
            method != "POST"
            or set(fields) != {"owner", "name", "query"}
            or (fields["owner"], fields["name"]) != (owner, name)
            or "usesCustomOpenGraphImage" not in fields["query"]
        ):
            raise Unmodelled(f"graphql {fields}")
        preview = {"usesCustomOpenGraphImage": self.state["social_preview"]}
        return {"data": {"repository": preview}}

    def get_contents(self, path):
        if path in self.files:
            return encoded(path, self.files[path])
        inside = [f[len(path) + 1 :] for f in self.files if f.startswith(path + "/")]
        if not inside:
            not_found()
        entries = {p.split("/")[0]: "dir" if "/" in p else "file" for p in inside}
        return [contents_entry(f"{path}/{n}", kind) for n, kind in sorted(entries.items())]

    def get_readme(self):
        if "README.md" not in self.files:
            not_found()
        return encoded("README.md", self.files["README.md"])

    def get_workflow_permissions(self):
        return self.state["actions_workflow"]

    def put_workflow_permissions(self, body):
        only_keys(body, setting("actions-workflow.json"))
        self.state["actions_workflow"].update(body)

    def get_vulnerability_alerts(self):
        if not self.security["vulnerability_alerts"]:
            not_found("Vulnerability alerts are disabled.")

    def put_vulnerability_alerts(self):
        self.security["vulnerability_alerts"] = True

    def get_automated_fixes(self):
        return {
            "enabled": self.security["vulnerability_alerts"]
            and self.security["automated_security_fixes"],
            "paused": self.security["security_updates_paused"],
        }

    def put_automated_fixes(self):
        self.security["automated_security_fixes"] = True

    def get_reporting(self):
        if not self.public:
            not_found()
        return {"enabled": self.security["private_vulnerability_reporting"]}

    def put_reporting(self):
        if not self.public:
            raise Unmodelled("private vulnerability reporting in a private repo")
        self.security["private_vulnerability_reporting"] = True

    def get_code_scanning(self):
        if not self.public:
            raise HTTPError(403, "Code scanning is not enabled for this repository.")
        state = self.security["code_scanning"]
        return {
            "state": state,
            "languages": ["actions"],
            "query_suite": "default",
            "threat_model": "remote",
            "updated_at": STAMP if state == "configured" else None,
            "schedule": "weekly" if state == "configured" else None,
        }

    def patch_code_scanning(self, body):
        only_keys(body, ["state"])
        if not self.public:
            raise Unmodelled("code scanning in a private repo")
        self.security["code_scanning"] = body["state"]

    def get_rulesets(self, own_only):
        self.need_public()
        parents = [] if own_only else self.state["parent_rulesets"]
        return [self.ruleset_summary(r) for r in self.state["rulesets"] + parents]

    def post_rulesets(self, body):
        self.need_public()
        only_keys(body, setting("ruleset-main.json"))
        rulesets = self.state["rulesets"]
        rulesets.append({**body, "id": self.next_id(rulesets)})

    def find(self, key: str, number: str) -> dict:
        for item in self.state[key]:
            if str(item["id"]) == number:
                return item
        not_found()

    def get_ruleset(self, number):
        self.need_public()
        return self.read_ruleset(self.find("rulesets", number))

    def put_ruleset(self, number, body):
        self.need_public()
        only_keys(body, setting("ruleset-main.json"))
        ruleset = self.find("rulesets", number)
        ruleset.clear()
        ruleset.update(body, id=int(number))

    def get_policies(self):
        policies = [self.read_policy(p, detail=False) for p in self.state["policies"]]
        return {"total_count": len(policies), "policies": policies}

    def post_policies(self, body):
        only_keys(body, setting("actions-policy-auto-merge.json"))
        policies = self.state["policies"]
        policies.append({**body, "id": self.next_id(policies)})

    def get_policy(self, number):
        return self.read_policy(self.find("policies", number), detail=True)

    def put_policy(self, number, body):
        only_keys(body, setting("actions-policy-auto-merge.json"))
        self.find("policies", number).update(body)

    def delete_policy(self, number):
        self.state["policies"].remove(self.find("policies", number))

    def get_protection(self, branch):
        self.need_public()
        default = quote(self.repository["default_branch"], safe="/")
        if branch != default:
            raise Unmodelled(f"protection of {branch!r}, not the default branch {default!r}")
        contexts = self.state["protection"]
        if contexts is None:
            not_found("Branch not protected")
        return {
            "required_status_checks": {
                "strict": False,
                "contexts": contexts,
                "checks": [{"context": c, "app_id": GITHUB_ACTIONS_APP} for c in contexts],
            },
            "enforce_admins": {"enabled": False},
        }

    def environment(self, name: str) -> dict:
        if name not in self.state["environments"]:
            not_found()
        return self.state["environments"][name]

    def get_environment(self, name):
        policy = self.environment(name)["policy"]
        return {"name": name, "protection_rules": [], "deployment_branch_policy": policy}

    def put_environment(self, name, body=None):
        env = self.state["environments"].setdefault(name, {"policy": None, "branches": []})
        if body is not None:
            env["policy"] = only_keys(body, ["deployment_branch_policy"])[
                "deployment_branch_policy"
            ]

    def custom_environment(self, name: str) -> dict:
        env = self.environment(name)
        if not (env["policy"] or {}).get("custom_branch_policies"):
            not_found()
        return env

    def get_branch_policies(self, name):
        branches = self.custom_environment(name)["branches"]
        return {"total_count": len(branches), "branch_policies": branches}

    def post_branch_policies(self, name, body):
        only_keys(body, ["name", "type"])
        branches = self.custom_environment(name)["branches"]
        branches.append({"id": self.next_id(branches), **body})

    def delete_branch_policy(self, name, number):
        branches = self.custom_environment(name)["branches"]
        kept = [b for b in branches if str(b["id"]) != number]
        if len(kept) == len(branches):
            not_found()
        branches[:] = kept


ROUTES = [
    (r"", "repo"),
    (r"contents/(.+)", "contents"),
    (r"readme", "readme"),
    (r"actions/permissions/workflow", "workflow_permissions"),
    (r"vulnerability-alerts", "vulnerability_alerts"),
    (r"automated-security-fixes", "automated_fixes"),
    (r"private-vulnerability-reporting", "reporting"),
    (r"code-scanning/default-setup", "code_scanning"),
    (r"rulesets", "rulesets"),
    (r"rulesets/(\d+)", "ruleset"),
    (r"actions/policies", "policies"),
    (r"actions/policies/(\d+)", "policy"),
    (r"branches/(.+)/protection", "protection"),
    (r"environments/([^/]+)", "environment"),
    (r"environments/([^/]+)/deployment-branch-policies", "branch_policies"),
    (r"environments/([^/]+)/deployment-branch-policies/(\d+)", "branch_policy"),
]


def emit(value, jq: str | None, silent: bool) -> None:
    if silent or value is None:
        return
    text = json.dumps(value)
    if jq is None:
        print(text)
        return
    filtered = subprocess.run(
        ["jq", "-rc", jq], input=text, text=True, capture_output=True, check=True
    )
    sys.stdout.write(filtered.stdout)


def serve(argv: list[str], directory: Path) -> int:
    call = parse(argv)
    body = None
    if call["input"] is not None:
        source = call["input"]
        body = json.loads(sys.stdin.read() if source == "-" else Path(source).read_text())
    method, endpoint = call["method"], call["endpoint"]
    entry = {"argv": argv, "method": method, "endpoint": endpoint}
    entry["body"] = body if body is not None else (call["fields"] or None)
    with open(directory / "calls", "a") as log:
        log.write(json.dumps(entry) + "\n")
    state_path = directory / "state.json"
    state = json.loads(state_path.read_text())
    try:
        value = Server(state).handle(method, endpoint, body, call["fields"])
    except HTTPError as error:
        # gh prints the error body to stdout, --jq or not, unless --silent.
        if not call["silent"]:
            print(json.dumps({"message": error.message, "status": str(error.status)}))
        print(f"gh: {error.message} (HTTP {error.status})", file=sys.stderr)
        return 1
    if method != "GET":
        state_path.write_text(json.dumps(state))
    emit(value, call["jq"], call["silent"])
    return 0


def main() -> int:
    directory = Path(os.environ["FAKE_GH_DIR"])
    try:
        return serve(sys.argv[1:], directory)
    except Exception as error:
        detail = str(error) if isinstance(error, Unmodelled) else traceback.format_exc()
        message = f"fake gh: gh {' '.join(sys.argv[1:])}: {detail}\n"
        with open(directory / "errors", "a") as log:
            log.write(message)
        sys.stderr.write(message)
        return 99
