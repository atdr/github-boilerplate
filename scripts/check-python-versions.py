#!/usr/bin/env python3
"""Fail when reusable-python-ci's default version list no longer matches the supported
CPython lines, as published at peps.python.org.

Run monthly by .github/workflows/python-versions.yml, never on a pull request:
the answer changes with the date, so an unrelated change would turn red.
"""

from __future__ import annotations

import argparse
import datetime
import json
import sys
import time
import urllib.request
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
RELEASE_CYCLE = "https://peps.python.org/api/release-cycle.json"
WORKFLOW = ".github/workflows/reusable-python-ci.yml"
TEMPLATE = "template/python/.github/workflows/ci.yml"
# The statuses the release data uses. A new one stops the check, rather than
# being read as released or not by guesswork.
RELEASED = {"bugfix", "security", "end-of-life"}
UNRELEASED = {"planned", "feature", "prerelease"}


class CheckError(Exception):
    """The check could not be carried out, which must never read as a pass."""


def default_versions(root: Path = ROOT) -> list[str]:
    workflow = yaml.safe_load((root / WORKFLOW).read_text(encoding="utf-8"))
    # PyYAML reads the bare `on:` key as True.
    triggers = workflow.get("on", workflow.get(True))
    return json.loads(triggers["workflow_call"]["inputs"]["python-versions"]["default"])


def download(url: str = RELEASE_CYCLE, attempts: int = 3, pause: float = 10) -> str:
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(url, timeout=30) as response:
                return response.read().decode("utf-8")
        except OSError as error:
            if attempt == attempts:
                raise CheckError(f"could not download {url}: {error}") from error
            time.sleep(pause)
    raise CheckError(f"no attempt made to download {url}")


def last_supported_day(end_of_life: str) -> datetime.date:
    """The data gives a day (2026-10-01) or, for a date still ahead, only a
    month (2027-10). A month counts as supported until it is over."""
    if len(end_of_life) == len("2027-10"):
        first = datetime.date.fromisoformat(f"{end_of_life}-01")
        next_month = (first + datetime.timedelta(days=31)).replace(day=1)
        return next_month - datetime.timedelta(days=1)
    return datetime.date.fromisoformat(end_of_life) - datetime.timedelta(days=1)


def released_lines(data: str, today: datetime.date) -> dict[str, bool]:
    """Every CPython line released by `today`, and whether it is still
    supported then."""
    lines = {}
    try:
        for version, line in json.loads(data).items():
            status = line["status"]
            if status in UNRELEASED:
                continue
            if status not in RELEASED:
                raise CheckError(f"Python {version} has an unknown status {status!r}")
            if datetime.date.fromisoformat(line["first_release"]) > today:
                continue
            lines[version] = status != "end-of-life" and today <= last_supported_day(
                line["end_of_life"]
            )
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise CheckError(f"the release data is not in the expected shape: {error!r}") from error
    if not any(lines.values()):
        raise CheckError("the release data names no supported Python line")
    return lines


def problems(listed: list[str], lines: dict[str, bool]) -> list[str]:
    def order(version: str) -> list[int]:
        return [int(part) for part in version.split(".")]

    supported = sorted((v for v, current in lines.items() if current), key=order)
    found = [
        f"Python {version} is released and supported, but not listed"
        for version in supported
        if version not in listed
    ]
    for version in listed:
        if version not in lines:
            found.append(f"Python {version} is listed, but is not a released line")
        elif not lines[version]:
            found.append(f"Python {version} is listed, but has reached end of life")
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--date",
        type=datetime.date.fromisoformat,
        default=datetime.datetime.now(datetime.UTC).date(),
        help="judge support as of this day (default: today, UTC)",
    )
    parser.add_argument("--data", type=Path, help="read the release data from a file")
    args = parser.parse_args(argv)

    try:
        data = args.data.read_text(encoding="utf-8") if args.data else download()
        lines = released_lines(data, args.date)
        listed = default_versions()
        found = problems(listed, lines)
    except (CheckError, OSError) as error:
        print(f"::error::Python versions not checked: {error}", file=sys.stderr)
        return 2

    print(f"Listed on {args.date}: {', '.join(listed)}", flush=True)
    if not found:
        print("The list matches the supported CPython lines.")
        return 0
    for problem in found:
        print(f"::error::{problem}", file=sys.stderr)
    print(
        f"Edit the `python-versions` list in both {WORKFLOW} (the default) and {TEMPLATE}. "
        "STANDARDS.md (Testing and coverage) says what kind of release that is.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
