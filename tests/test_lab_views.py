# SPDX-FileCopyrightText: Copyright (C) 2026 OCUDU contributors
# SPDX-License-Identifier: BSD-3-Clause-Open-MPI

"""Tests for the lab columns of the report: which lab each test came from and how it is shown."""

from __future__ import annotations

import hashlib
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import xunit_report as xr  # noqa: E402

SHA = "e0db566aac6e6376ddd60e83c84f58698fcc4d70"


def _xml(lab: str, cases: str, suite: str = "TIFG") -> str:
    props = (
        f'<properties><property name="lab" value="{lab}"/><property name="ocudu_commit" value="{SHA}"/></properties>'
    )
    return f'<?xml version="1.0"?><testsuites><testsuite name="{suite}">{props}{cases}</testsuite></testsuites>'


def _case(name: str, outcome: str = "") -> str:
    return f'<testcase classname="c" name="{name}">{outcome}</testcase>'


def _put(root: Path, lab: str, text: str) -> None:
    path = root / SHA[:12] / lab / "t.xml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _suites(tmp_path: Path, **labs: str) -> list:
    """Ingested suites for one commit; each keyword is a lab and its <testcase> elements."""
    for lab, cases in labs.items():
        _put(tmp_path, lab, _xml(lab, cases))
    return xr.parse_ingested_dir(tmp_path)[SHA[:12]]


class TestTestCaseLab:
    def test_parse_xml_gives_each_test_the_lab_of_its_suite(self, tmp_path):
        path = tmp_path / "a.xml"
        path.write_text(_xml("valor", _case("a")), encoding="utf-8")

        (tc,) = xr.parse_xml("s", path).testcases

        assert tc.lab == "valor"

    def test_ingested_tests_fall_back_to_the_folder_name_for_the_lab(self, tmp_path):
        _put(tmp_path, "niwc", _xml("", _case("a")))

        (suite,) = xr.parse_ingested_dir(tmp_path)[SHA[:12]]

        assert suite.testcases[0].lab == "niwc"


class TestAnchors:
    def test_default_lab_anchor_is_unchanged_so_existing_deep_links_keep_working(self):
        expected = "tc-" + hashlib.sha256(b"c.a").hexdigest()[:12]

        assert xr._anchor_id("c", "a") == expected
        assert xr._anchor_id("c", "a", xr.DEFAULT_LAB) == expected
        assert xr._anchor_id("c", "a", "") == expected

    def test_other_labs_get_their_own_anchor_for_the_same_test(self):
        anchors = {xr._anchor_id("c", "a", lab) for lab in ("", "valor", "niwc")}

        assert len(anchors) == 3

    def test_the_same_test_from_two_labs_never_shares_an_html_id(self, tmp_path):
        suites = _suites(tmp_path, valor=_case("a"), niwc=_case("a"))

        page = xr.render_all_html(suites)

        ids = re.findall(r'<(?:details|div) id="(tc-[0-9a-f]+)"', page)
        assert len(ids) == 2
        assert len(set(ids)) == 2

    def test_results_json_uses_the_same_anchor_as_the_page(self, tmp_path):
        suites = _suites(tmp_path, valor=_case("a"))

        page = xr.render_all_html(suites)
        (test,) = xr._build_results_json(suites)["suites"][0]["tests"]

        assert f'id="{test["anchor"]}"' in page


def _feature_case(name: str, outcome: str = "") -> str:
    """A test that belongs to feature F1 (via a `markers` property)."""
    props = '<properties><property name="markers" value="F1"/></properties>'
    return f'<testcase classname="c" name="{name}">{props}{outcome}</testcase>'


FAIL = '<failure message="boom"/>'
SKIP = '<skipped message="later"/>'
FEATURES = {"F1": xr.FeatureDef("first feature", labels={"F1"}, release="26.10")}


def _feature_page(tmp_path: Path, **labs: str) -> str:
    return xr.render_html(_suites(tmp_path, **labs), features=FEATURES)


def _panel(page: str, wrap_id: str) -> str:
    """The checkbox panel of one dropdown."""
    return page.split(f'id="{wrap_id}"')[1].split("</div></div>")[0]


class TestLabDropdown:
    def test_a_single_lab_page_has_no_lab_controls(self, tmp_path):
        page = _feature_page(tmp_path, valor=_feature_case("a"))

        assert 'id="ms-lab"' not in page
        assert 'class="lab-chip"' not in page

    def test_the_dropdown_lists_exactly_the_labs_present(self, tmp_path):
        page = _feature_page(tmp_path, valor=_feature_case("a"), niwc=_feature_case("b"))

        values = re.findall(r'<input type="checkbox" value="([^"]+)" checked>', _panel(page, "ms-lab"))

        assert values == ["niwc", "valor"]

    def test_every_test_row_says_which_lab_it_came_from(self, tmp_path):
        page = _feature_page(tmp_path, valor=_feature_case("a"), niwc=_feature_case("b", FAIL))

        rows = re.findall(r'<(?:details|div) id="tc-[0-9a-f]+"[^>]*data-lab="([^"]+)"', page)

        assert sorted(rows) == ["niwc", "valor"]

    def test_rows_show_a_lab_chip_once_there_is_more_than_one_lab(self, tmp_path):
        page = _feature_page(tmp_path, valor=_feature_case("a"), niwc=_feature_case("b"))

        assert page.count('class="lab-chip"') == 2

    def test_lab_names_are_escaped(self, tmp_path):
        evil = "<i>x</i>"
        suites = [
            xr.Suite("s1", [xr.TestCase("a", "c", 0, xr.Status.PASSED, labels=["F1"], lab=evil)], lab=evil),
            xr.Suite("s2", [xr.TestCase("b", "c", 0, xr.Status.PASSED, labels=["F1"], lab="valor")], lab="valor"),
        ]

        page = xr.render_html(suites, features=FEATURES)

        assert "<i>x</i>" not in page
        assert "&lt;i&gt;x&lt;/i&gt;" in page

    def test_the_all_tests_page_filters_suites_by_lab_too(self, tmp_path):
        suites = _suites(tmp_path, valor=_case("a"), niwc=_case("b"))

        page = xr.render_all_html(suites)

        assert re.findall(r'<tr class="suite-row" data-suite="[^"]+" data-lab="([^"]+)"', page) == ["niwc", "valor"]
        assert re.findall(r'<input type="checkbox" value="([^"]+)" checked>', _panel(page, "ms-lab")) == [
            "niwc",
            "valor",
        ]

    def test_the_all_tests_page_of_one_lab_has_no_lab_dropdown(self, tmp_path):
        page = xr.render_all_html(_suites(tmp_path, valor=_case("a")))

        assert 'id="ms-lab"' not in page


def _feature_row(page: str, fid: str = "F1") -> str:
    return page.split(f'data-fid="{fid}"')[1].split("</tr>")[0]


class TestPerLabStatus:
    def test_each_lab_gets_its_own_status_next_to_the_feature_status(self, tmp_path):
        page = _feature_page(tmp_path, valor=_feature_case("a"), niwc=_feature_case("b", FAIL))

        row = _feature_row(page)

        assert re.findall(r'<span class="lab-status (\w+)" data-lab="(\w+)"', row) == [
            ("failed", "niwc"),
            ("passed", "valor"),
        ]

    def test_a_lab_with_only_skipped_tests_shows_skipped(self, tmp_path):
        page = _feature_page(tmp_path, valor=_feature_case("a", SKIP), niwc=_feature_case("b"))

        assert re.findall(r'<span class="lab-status (\w+)" data-lab="valor"', _feature_row(page)) == ["skipped"]

    def test_the_chip_says_how_many_tests_ran(self, tmp_path):
        page = _feature_page(tmp_path, valor=_feature_case("a") + _feature_case("b", FAIL), niwc=_feature_case("c"))

        assert 'title="valor: 1 passed, 1 failed, 0 skipped"' in _feature_row(page)

    def test_a_lab_that_did_not_test_the_feature_gets_no_chip(self, tmp_path):
        page = _feature_page(tmp_path, valor=_feature_case("a"), niwc=_case("unrelated"))

        row = _feature_row(page)

        assert 'data-lab="valor"' in row
        assert 'data-lab="niwc"' not in row

    def test_a_single_lab_report_has_no_per_lab_chips(self, tmp_path):
        page = _feature_page(tmp_path, valor=_feature_case("a", FAIL))

        assert '<span class="lab-status' not in page


class TestPageScripts:
    def test_both_pages_carry_the_lab_filter_rules_ahead_of_their_own_script(self, tmp_path):
        suites = _suites(tmp_path, valor=_feature_case("a"), niwc=_feature_case("b"))

        for page, own_script in (
            (xr.render_html(suites, features=FEATURES), "STATUS_ORDER"),
            (xr.render_all_html(suites), "FAILURE_STATUSES"),
        ):
            assert "const LabFilter" in page
            assert page.index("const LabFilter") < page.index(own_script)
