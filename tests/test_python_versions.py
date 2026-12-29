"""The monthly check that reusable-python-ci's default version list matches the supported
CPython lines, run offline against a fixture, and the guard that the template
lists the same versions."""

from __future__ import annotations

import datetime
import importlib.util
import json
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location(
    "check_python_versions", ROOT / "scripts" / "check-python-versions.py"
)
check = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check)


def line(status: str, first_release: str, end_of_life: str) -> dict:
    return {"status": status, "first_release": first_release, "end_of_life": end_of_life}


# The shape of https://peps.python.org/api/release-cycle.json, less the fields
# the check does not read. A date still ahead is given as a month only.
RELEASE_CYCLE = json.dumps(
    {
        "3.16": line("feature", "2027-10-06", "2032-10"),
        "3.15": line("bugfix", "2026-10-09", "2031-10"),
        "3.14": line("bugfix", "2025-10-07", "2030-10"),
        "3.13": line("security", "2024-10-07", "2029-10"),
        "3.12": line("security", "2023-10-02", "2028-10"),
        "3.11": line("security", "2022-10-24", "2027-10"),
        "3.10": line("end-of-life", "2021-10-04", "2026-10-01"),
    }
)
SUPPORTED = ["3.11", "3.12", "3.13", "3.14", "3.15"]
TODAY = datetime.date(2026, 12, 23)


def findings(listed: list[str], today: datetime.date = TODAY) -> list[str]:
    return check.problems(listed, check.released_lines(RELEASE_CYCLE, today))


def test_the_supported_lines_pass():
    assert findings(SUPPORTED) == []


def test_a_released_line_that_is_missing_is_named():
    assert findings(SUPPORTED[:-1]) == ["Python 3.15 is released and supported, but not listed"]


@pytest.mark.parametrize("day, missing", [("2026-10-08", False), ("2026-10-09", True)])
def test_a_line_is_wanted_from_its_release_day(day, missing):
    found = findings(SUPPORTED[:-1], datetime.date.fromisoformat(day))
    assert any("3.15" in problem for problem in found) is missing


def test_an_unreleased_line_is_not_wanted_however_late_the_date():
    assert not any("3.16" in problem for problem in findings(SUPPORTED, datetime.date(2028, 1, 1)))


def test_a_line_past_end_of_life_is_named():
    assert findings(["3.10", *SUPPORTED]) == ["Python 3.10 is listed, but has reached end of life"]


@pytest.mark.parametrize("day, ended", [("2027-10-31", False), ("2027-11-01", True)])
def test_an_end_of_life_given_as_a_month_ends_with_the_month(day, ended):
    found = findings(SUPPORTED, datetime.date.fromisoformat(day))
    assert (found == ["Python 3.11 is listed, but has reached end of life"]) is ended


@pytest.mark.parametrize("version", ["3.16", "4.0"])
def test_a_listed_line_with_no_release_is_named(version):
    assert findings([*SUPPORTED, version]) == [
        f"Python {version} is listed, but is not a released line"
    ]


@pytest.mark.parametrize(
    "data",
    [
        "",
        "<html>not JSON</html>",
        "{}",
        "[]",
        json.dumps({"3.15": {"status": "bugfix"}}),
        json.dumps({"3.15": line("retired", "2026-10-09", "2031-10")}),
        json.dumps({"3.15": line("bugfix", "2026-10-09", "some day")}),
    ],
)
def test_data_it_cannot_read_fails_the_check(data, tmp_path, capsys):
    path = tmp_path / "release-cycle.json"
    path.write_text(data)
    assert check.main(["--data", str(path), "--date", "2026-12-23"]) == 2
    assert "not checked" in capsys.readouterr().err


def test_a_failed_download_fails_the_check(monkeypatch, capsys):
    def refuse(url, timeout):
        raise OSError("network is down")

    monkeypatch.setattr(check.urllib.request, "urlopen", refuse)
    monkeypatch.setattr(check.time, "sleep", lambda seconds: None)
    assert check.main([]) == 2
    assert "could not download" in capsys.readouterr().err


@pytest.mark.parametrize("listed, status", [(SUPPORTED, 0), (SUPPORTED[:-1], 1)])
def test_main_reports_the_result_and_the_files_to_edit(
    listed, status, tmp_path, monkeypatch, capsys
):
    path = tmp_path / "release-cycle.json"
    path.write_text(RELEASE_CYCLE)
    monkeypatch.setattr(check, "default_versions", lambda: listed)
    assert check.main(["--data", str(path), "--date", "2026-12-23"]) == status
    errors = capsys.readouterr().err
    assert (check.WORKFLOW in errors and check.TEMPLATE in errors) is bool(status)


def test_the_template_lists_the_default_versions():
    template = yaml.safe_load((ROOT / check.TEMPLATE).read_text())
    listed = json.loads(template["jobs"]["python"]["with"]["python-versions"])
    assert listed == check.default_versions()
