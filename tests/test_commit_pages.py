# SPDX-FileCopyrightText: Copyright (C) 2026 OCUDU contributors
# SPDX-License-Identifier: BSD-3-Clause-Open-MPI

"""Tests for the per-commit pages written from ingest output."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import xunit_report as xr  # noqa: E402

SHA = "e0db566aac6e6376ddd60e83c84f58698fcc4d70"
OTHER = "1111111111111111111111111111111111111111"


def _xml(lab: str, commit: str, suite: str, cases: str) -> str:
    props = (
        f'<properties><property name="schema_version" value="1"/><property name="lab" value="{lab}"/>'
        f'<property name="ocudu_commit" value="{commit}"/></properties>'
    )
    return f'<?xml version="1.0"?><testsuites><testsuite name="{suite}">{props}{cases}</testsuite></testsuites>'


PASS = '<testcase classname="c" name="a"/>'
FAIL = '<testcase classname="c" name="b"><failure message="boom"/></testcase>'


def _put(root: Path, sha12: str, lab: str, name: str, text: str) -> None:
    path = root / sha12 / lab / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_same_suite_name_from_two_labs_stays_two_suites(tmp_path):
    """TIFG from valor and niwc must not be blended: the suite name carries the lab."""
    _put(tmp_path, SHA[:12], "valor", "t1_a.xml", _xml("valor", SHA, "TIFG", PASS))
    _put(tmp_path, SHA[:12], "niwc", "t1_b.xml", _xml("niwc", SHA, "TIFG", FAIL))

    suites = xr.parse_ingested_dir(tmp_path)[SHA[:12]]

    assert sorted(s.name for s in suites) == ["niwc / TIFG", "valor / TIFG"]
    assert {s.lab for s in suites} == {"valor", "niwc"}
    assert all(tc.suite_name == s.name for s in suites for tc in s.testcases)


def test_files_of_one_lab_and_suite_are_merged(tmp_path):
    _put(tmp_path, SHA[:12], "valor", "t1_a.xml", _xml("valor", SHA, "TIFG", PASS))
    _put(tmp_path, SHA[:12], "valor", "t2_b.xml", _xml("valor", SHA, "TIFG", FAIL))

    (suite,) = xr.parse_ingested_dir(tmp_path)[SHA[:12]]

    assert suite.total == 2
    assert suite.failed == 1


def test_lab_falls_back_to_the_folder_name(tmp_path):
    text = _xml("valor", SHA, "TIFG", PASS).replace('<property name="lab" value="valor"/>', "")
    _put(tmp_path, SHA[:12], "valor", "t1_a.xml", text)

    (suite,) = xr.parse_ingested_dir(tmp_path)[SHA[:12]]

    assert suite.lab == "valor"


def test_write_commit_pages_writes_pages_and_summary(tmp_path):
    ingested, out = tmp_path / "ingested", tmp_path / "public"
    _put(ingested, SHA[:12], "valor", "t1_a.xml", _xml("valor", SHA, "TIFG", PASS + FAIL))
    _put(ingested, OTHER[:12], "niwc", "t1_b.xml", _xml("niwc", OTHER, "TIFG", PASS))
    snapshots = {
        "snapshots": [
            {
                "ocudu_commit": SHA,
                "release": "26.10",
                "uploaded_at": "2026-11-01T00:00:00+00:00",
                "labs": {"valor": {"uploaded_at": "2026-11-01T00:00:00+00:00"}},
            }
        ]
    }
    (ingested / "snapshots.json").write_text(json.dumps(snapshots), encoding="utf-8")

    count = xr.write_commit_pages(ingested, out, {})

    assert count == 2
    for sha12 in (SHA[:12], OTHER[:12]):
        for name in ("report.html", "all.html", "results.json"):
            assert (out / "commits" / sha12 / name).exists()
    results = json.loads((out / "commits" / SHA[:12] / "results.json").read_text(encoding="utf-8"))
    assert results["schema_version"] == 2
    assert results["suites"][0]["tests"][0]["key"].startswith("valor/valor / TIFG/")

    index = json.loads((out / "commits.json").read_text(encoding="utf-8"))
    first, second = index["commits"]  # newest upload first; the one without a snapshot sorts last
    assert first["sha12"] == SHA[:12]
    assert first["release"] == "26.10"
    assert first["labs"]["valor"] == {
        "tests": 2,
        "passed": 1,
        "failed": 1,
        "skipped": 0,
        "uploaded_at": "2026-11-01T00:00:00+00:00",
    }
    assert second["release"] is None
    assert second["ocudu_commit"] == OTHER


def test_external_logs_go_beside_each_commit_page(tmp_path):
    ingested, out = tmp_path / "ingested", tmp_path / "public"
    _put(ingested, SHA[:12], "valor", "t1_a.xml", _xml("valor", SHA, "TIFG", PASS))

    xr.write_commit_pages(ingested, out, {}, log_mode="external")

    assert (out / "commits" / SHA[:12] / "logs").is_dir()
