# SPDX-FileCopyrightText: Copyright (C) 2026 OCUDU contributors
# SPDX-License-Identifier: BSD-3-Clause-Open-MPI

"""Tests for the lab columns of the report: which lab each test came from and how it is shown."""

from __future__ import annotations

import hashlib
import re
import sys
from pathlib import Path

import pytest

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


class TestHiddenElements:
    """Review of !106: `el.hidden = true` is ignored by any element the stylesheet gives a `display`."""

    def test_style_css_makes_hidden_win_over_every_display_rule(self):
        css = (Path(xr.__file__).parent / "style.css").read_text(encoding="utf-8")

        assert re.search(r"\[hidden\]\s*\{\s*display:\s*none\s*!important\s*;?\s*\}", css)

    def test_the_elements_the_filters_hide_do_set_a_display(self):
        """The reason the rule is needed: these would stay visible with `hidden` alone."""
        css = (Path(xr.__file__).parent / "style.css").read_text(encoding="utf-8")

        for selector in (".tc-row", ".lab-status"):
            blocks = re.findall(rf"^{re.escape(selector)}\s*\{{([^}}]*)\}}", css, re.M)
            assert any("display" in block for block in blocks), selector


class TestChipMatchesFilter:
    """Review of !106: a lab's chip must say what the feature shows once you filter to that lab."""

    @staticmethod
    def _cases(failed: int, passed: int, skipped: int) -> str:
        return (
            "".join(_feature_case(f"f{i}", FAIL) for i in range(failed))
            + "".join(_feature_case(f"p{i}") for i in range(passed))
            + "".join(_feature_case(f"s{i}", SKIP) for i in range(skipped))
        )

    @pytest.mark.parametrize(
        "failed, passed, skipped",
        [(1, 3, 0), (3, 1, 0), (2, 2, 0), (1, 0, 1), (0, 4, 0), (0, 0, 2), (2, 0, 0)],
    )
    def test_the_chip_uses_the_same_rule_as_the_feature_status(self, tmp_path, failed, passed, skipped):
        page = _feature_page(tmp_path, niwc=self._cases(failed, passed, skipped), valor=_feature_case("v"))

        chip = re.search(r'<span class="lab-status (\w+)" data-lab="niwc"', _feature_row(page)).group(1)

        assert chip == xr._feature_status(failed, passed, skipped)

    def test_one_failure_among_many_passes_is_partial_not_failed(self, tmp_path):
        """niwc with 1 failed and 3 passed: the chip says partial, as the feature does when filtered to niwc."""
        page = _feature_page(tmp_path, niwc=self._cases(1, 3, 0), valor=_feature_case("v"))

        assert 'class="lab-status partial" data-lab="niwc"' in _feature_row(page)

    def test_every_chip_state_has_a_style(self):
        css = (Path(xr.__file__).parent / "style.css").read_text(encoding="utf-8")

        for state in ("passed", "partial", "failed", "skipped", "untested"):
            assert f".lab-status.{state}" in css, state


class TestAnchorsAgree:
    """Review of !106: the id on the page and the `anchor` in results.json must come from the same lab."""

    @staticmethod
    def _ci_dir(tmp_path: Path, lab: str) -> list:
        """A results folder in the CI layout (<suite>/<file>.xml) whose XML names `lab`."""
        suite_dir = tmp_path / "E2E_Functional"
        suite_dir.mkdir()
        (suite_dir / "t.xml").write_text(_xml(lab, _case("a") + _case("b", FAIL)), encoding="utf-8")
        return xr.parse_dir(tmp_path)

    @pytest.mark.parametrize("lab", ["ocudu-ci", "valor"])
    def test_every_anchor_in_results_json_is_an_id_on_both_pages(self, tmp_path, lab):
        suites = self._ci_dir(tmp_path, lab)

        anchors = {t["anchor"] for s in xr._build_results_json(suites)["suites"] for t in s["tests"]}
        ids_all = set(re.findall(r'id="(tc-[0-9a-f]+)"', xr.render_all_html(suites)))
        ids_report = set(re.findall(r'id="(tc-[0-9a-f]+)"', xr.render_html(suites, features=FEATURES)))

        assert len(anchors) == 2
        assert anchors <= ids_all
        assert ids_report <= anchors or not ids_report  # the report page only shows tests of a feature

    def test_the_suite_takes_the_lab_its_files_name(self, tmp_path):
        (suite,) = self._ci_dir(tmp_path, "valor")

        assert suite.lab == "valor"
        assert {tc.lab for tc in suite.testcases} == {"valor"}

    def test_results_json_names_the_same_lab_as_the_page(self, tmp_path):
        suites = self._ci_dir(tmp_path, "valor")

        (suite,) = xr._build_results_json(suites)["suites"]

        assert suite["lab"] == "valor"
        assert all(t["key"].startswith("valor/") for t in suite["tests"])
