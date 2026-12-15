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


def _multi(lab: str, commit: str, suites: dict[str, str]) -> str:
    """One results file holding a <testsuite> per entry of `suites` (name -> testcases)."""
    props = (
        f'<properties><property name="schema_version" value="1"/><property name="lab" value="{lab}"/>'
        f'<property name="ocudu_commit" value="{commit}"/></properties>'
    )
    body = "".join(f'<testsuite name="{name}">{props}{cases}</testsuite>' for name, cases in suites.items())
    return f'<?xml version="1.0"?><testsuites>{body}</testsuites>'


def test_each_testsuite_in_a_file_stays_its_own_suite(tmp_path):
    """Review of !97: a file with TIFG (6.2 passes) and WG11 (6.2 fails) lost the WG11 suite."""
    pass_62 = '<testcase classname="c" name="6.2"/>'
    fail_62 = '<testcase classname="c" name="6.2"><failure message="boom"/></testcase>'
    _put(tmp_path, SHA[:12], "valor", "t1_a.xml", _multi("valor", SHA, {"TIFG": pass_62, "WG11": fail_62}))

    suites = {s.name: s for s in xr.parse_ingested_dir(tmp_path)[SHA[:12]]}

    assert sorted(suites) == ["valor / TIFG", "valor / WG11"]
    assert [tc.status for tc in suites["valor / TIFG"].testcases] == [xr.Status.PASSED]
    assert [tc.status for tc in suites["valor / WG11"].testcases] == [xr.Status.FAILED]
    assert suites["valor / TIFG"].kind == "TIFG"
    assert suites["valor / WG11"].kind == "WG11"


def test_each_testsuite_is_labelled_from_its_own_test_plan(tmp_path):
    """A TIFG test must not pick up WG11 feature labels, or the other way round."""
    case = '<testcase classname="c" name="5.3"/>'
    _put(tmp_path, SHA[:12], "valor", "t1_a.xml", _multi("valor", SHA, {"TIFG": case, "WG11": case}))

    suites = {s.name: s for s in xr.parse_ingested_dir(tmp_path)[SHA[:12]]}
    tifg_map = xr._load_feature_map(xr._THIRD_PARTY_TEST_PLANS["TIFG"])
    wg11_map = xr._load_feature_map(xr._THIRD_PARTY_TEST_PLANS["WG11"])

    assert suites["valor / TIFG"].testcases[0].labels == tifg_map.get("5.3", [])
    assert suites["valor / WG11"].testcases[0].labels == wg11_map.get("5.3", [])
    assert tifg_map.get("5.3")  # TIFG 5.3 maps to features, so the check above is not trivially empty


def test_same_testsuite_name_across_files_of_one_lab_is_still_merged(tmp_path):
    _put(tmp_path, SHA[:12], "valor", "t1_a.xml", _multi("valor", SHA, {"TIFG": PASS}))
    _put(tmp_path, SHA[:12], "valor", "t2_b.xml", _multi("valor", SHA, {"TIFG": FAIL, "WG11": PASS}))

    suites = {s.name: s for s in xr.parse_ingested_dir(tmp_path)[SHA[:12]]}

    assert sorted(suites) == ["valor / TIFG", "valor / WG11"]
    assert suites["valor / TIFG"].total == 2


def _page_title(html_text: str) -> str:
    return html_text.split("<title>", 1)[1].split("</title>", 1)[0]


def test_commit_pages_say_which_commit_release_and_labs_they_show(tmp_path):
    """Review of !97: the page title was a bare "Results" and nothing linked to the commit."""
    ingested, out = tmp_path / "ingested", tmp_path / "public"
    _put(ingested, SHA[:12], "valor", "t1_a.xml", _xml("valor", SHA, "TIFG", PASS))
    _put(ingested, SHA[:12], "niwc", "t1_b.xml", _xml("niwc", SHA, "TIFG", PASS))
    snapshots = {"snapshots": [{"ocudu_commit": SHA, "release": "26.10 (v2.1)", "uploaded_at": "", "labs": {}}]}
    (ingested / "snapshots.json").write_text(json.dumps(snapshots), encoding="utf-8")

    xr.write_commit_pages(ingested, out, {})

    for name in ("report.html", "all.html"):
        page = (out / "commits" / SHA[:12] / name).read_text(encoding="utf-8")
        assert _page_title(page) == f"26.10 (v2.1) \u00b7 {SHA[:12]} \u00b7 niwc, valor"
        assert f"href='https://gitlab.com/ocudu/ocudu/-/commit/{SHA}'" in page


def test_a_commit_without_a_release_is_titled_by_its_id(tmp_path):
    ingested, out = tmp_path / "ingested", tmp_path / "public"
    _put(ingested, OTHER[:12], "valor", "t1_a.xml", _xml("valor", OTHER, "TIFG", PASS))

    xr.write_commit_pages(ingested, out, {})

    page = (out / "commits" / OTHER[:12] / "report.html").read_text(encoding="utf-8")
    assert _page_title(page) == f"{OTHER[:12]} \u00b7 valor"


def test_a_commit_that_is_not_a_full_sha_is_not_linked(tmp_path):
    ingested, out = tmp_path / "ingested", tmp_path / "public"
    text = _xml("valor", SHA, "TIFG", PASS).replace(SHA, "not-a-sha")
    _put(ingested, SHA[:12], "valor", "t1_a.xml", text)

    xr.write_commit_pages(ingested, out, {})

    page = (out / "commits" / SHA[:12] / "report.html").read_text(encoding="utf-8")
    assert "/-/commit/" not in page


def test_page_title_text_is_escaped(tmp_path):
    ingested, out = tmp_path / "ingested", tmp_path / "public"
    _put(ingested, SHA[:12], "valor", "t1_a.xml", _xml("valor", SHA, "TIFG", PASS))
    snapshots = {"snapshots": [{"ocudu_commit": SHA, "release": "<b>26.10</b>", "uploaded_at": "", "labs": {}}]}
    (ingested / "snapshots.json").write_text(json.dumps(snapshots), encoding="utf-8")

    xr.write_commit_pages(ingested, out, {})

    page = (out / "commits" / SHA[:12] / "report.html").read_text(encoding="utf-8")
    assert "<b>26.10</b>" not in page
    assert "&lt;b&gt;26.10&lt;/b&gt;" in page


def test_the_ci_report_keeps_its_results_title():
    """render_html's default title is unchanged, so the existing report is byte for byte the same."""
    page = xr.render_html([], features={})

    assert _page_title(page) == "Results"
