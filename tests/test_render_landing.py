# SPDX-FileCopyrightText: Copyright (C) 2026 OCUDU contributors
# SPDX-License-Identifier: BSD-3-Clause-Open-MPI

"""Tests for render_landing.py: the front page of the report."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import render_landing as rl  # noqa: E402

NAMES = {"ocudu-ci": "OCUDU CI", "valor": "VALOR", "niwc": "NIWC"}


def _lab(tests=10, passed=9, failed=1, skipped=0, uploaded_at="2026-11-20T10:00:00+00:00"):
    return {"tests": tests, "passed": passed, "failed": failed, "skipped": skipped, "uploaded_at": uploaded_at}


def _commit(sha12, labs, release=None, uploaded_at="2026-11-20T10:00:00+00:00"):
    return {
        "sha12": sha12,
        "ocudu_commit": sha12 + "0" * 28,
        "release": release,
        "uploaded_at": uploaded_at,
        "labs": labs,
    }


def _render(commits, names=NAMES):
    return rl.render_landing({"commits": commits, "generated_at": "2026-12-03T09:00:00+00:00"}, names)


def _tile(page: str, href: str) -> str:
    """The text of the destination tile that links to `href`."""
    match = re.search(rf'<a class="tile" href="{re.escape(href)}">(.*?)</a>', page, re.S)
    assert match, href
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", match.group(1))).strip()


def _search_items(page: str) -> list[dict]:
    raw = re.search(r'<script type="application/json" id="search-data">(.*?)</script>', page, re.S).group(1)
    return json.loads(raw)


class TestTiles:
    def test_six_tiles_point_at_the_stable_section_urls(self):
        page = _render([_commit("aaaaaaaaaaaa", {"ocudu-ci": _lab(), "valor": _lab()}, "26.10 (v2.1)")])

        hrefs = re.findall(r'<a class="tile" href="([^"]+)"', page)

        assert hrefs == ["ocudu-ci", "labs/", "releases/", "ocudu-ci#features", "ocudu-ci#tifg", "ocudu-ci#history"]

    def test_ci_tile_shows_the_latest_ci_pass_rate_and_commit(self):
        commits = [
            _commit("aaaaaaaaaaaa", {"ocudu-ci": _lab(passed=8, failed=2, uploaded_at="2026-11-01T00:00:00+00:00")}),
            _commit("bbbbbbbbbbbb", {"ocudu-ci": _lab(passed=10, failed=0, uploaded_at="2026-11-28T00:00:00+00:00")}),
        ]

        assert "100.0% on bbbbbbbbbbbb" in _tile(_render(commits), "ocudu-ci")

    def test_ci_tile_has_no_status_when_ci_results_are_not_ingested_yet(self):
        tile = _tile(_render([_commit("aaaaaaaaaaaa", {"valor": _lab()})]), "ocudu-ci")

        assert "%" not in tile

    def test_labs_tile_counts_third_party_labs_that_need_attention(self):
        """Below 80% on the latest upload, or more than 2 points down on the one before."""
        commits = [
            _commit("aaaaaaaaaaaa", {"valor": _lab(passed=95, failed=5, uploaded_at="2026-10-01T00:00:00+00:00")}),
            _commit("bbbbbbbbbbbb", {"valor": _lab(passed=90, failed=10, uploaded_at="2026-11-01T00:00:00+00:00")}),
            _commit("cccccccccccc", {"niwc": _lab(passed=7, failed=3), "lab-a": _lab(passed=99, failed=1)}),
            _commit("dddddddddddd", {"ocudu-ci": _lab(passed=1, failed=9)}),
        ]

        tile = _tile(_render(commits), "labs/")

        assert "3 third-party labs" in tile
        assert "2 need attention" in tile  # valor dropped 5 points, niwc is at 70%; CI doesn't count

    def test_labs_tile_says_when_all_labs_are_steady(self):
        assert "all steady" in _tile(_render([_commit("aaaaaaaaaaaa", {"valor": _lab()})]), "labs/")

    def test_releases_tile_names_the_newest_release(self):
        commits = [
            _commit("aaaaaaaaaaaa", {"valor": _lab()}, "26.04 (v1.0)", "2026-04-20T00:00:00+00:00"),
            _commit("bbbbbbbbbbbb", {"valor": _lab()}, "26.10 (v2.1)", "2026-10-20T00:00:00+00:00"),
        ]

        assert "latest 26.10 (v2.1)" in _tile(_render(commits), "releases/")

    def test_releases_tile_without_releases(self):
        assert "none yet" in _tile(_render([_commit("aaaaaaaaaaaa", {"valor": _lab()})]), "releases/")


class TestSearch:
    def test_indexes_labs_releases_commits_and_pages(self):
        page = _render([_commit("aaaaaaaaaaaa", {"ocudu-ci": _lab(), "valor": _lab()}, "26.10 (v2.1)")])

        items = {(i["type"], i["label"]): i["href"] for i in _search_items(page)}

        assert items[("CI", "OCUDU CI")] == "labs/ocudu-ci"
        assert items[("Lab", "VALOR")] == "labs/valor"
        assert items[("Release", "26.10 (v2.1)")] == "releases/26.10"
        assert items[("Commit", "aaaaaaaaaaaa")] == "commits/aaaaaaaaaaaa/report.html"
        assert items[("Page", "OCUDU CI report")] == "ocudu-ci"
        assert items[("Page", "History")] == "ocudu-ci#history"

    def test_unsafe_ids_are_left_out_of_search(self):
        commits = [_commit("../../x/y/z0", {"../evil": _lab(), "valor": _lab()}, "../../r")]

        hrefs = [i["href"] for i in _search_items(_render(commits))]

        assert not any(".." in h for h in hrefs)
        assert "labs/valor" in hrefs

    def test_search_data_cannot_close_the_script_element(self):
        page = _render([_commit("aaaaaaaaaaaa", {"valor": _lab()})], {"valor": "</script><img src=x onerror=1>"})

        assert "</script><img" not in page
        assert any(i["label"] == "</script><img src=x onerror=1>" for i in _search_items(page))


class TestPage:
    def test_says_what_it_covers(self):
        page = _render([_commit("aaaaaaaaaaaa", {"ocudu-ci": _lab(), "valor": _lab(), "niwc": _lab()})])

        assert "1 commit \u00b7 1 CI + 2 third-party labs \u00b7 updated 2026-12-03" in page

    def test_old_bookmarks_are_forwarded_to_the_ci_report(self):
        """/#history and /#latest/all were the old front page; they now live at /ocudu-ci."""
        page = _render([])

        assert "location.replace('ocudu-ci' + location.hash)" in page

    def test_text_is_escaped(self):
        page = _render([_commit("aaaaaaaaaaaa", {"valor": _lab()}, "<b>26.10</b>")], {"valor": "<i>V</i>"})

        assert "<b>26.10</b>" not in page and "<i>V</i>" not in page

    def test_a_count_that_is_not_a_number_is_an_error(self):
        with pytest.raises(ValueError):
            _render([_commit("aaaaaaaaaaaa", {"valor": _lab(passed="<b>1</b>")})])


class TestCli:
    def test_writes_index_html(self, tmp_path, capsys):
        commits = tmp_path / "commits.json"
        commits.write_text(json.dumps({"commits": [_commit("aaaaaaaaaaaa", {"valor": _lab()})]}), encoding="utf-8")
        out = tmp_path / "public" / "index.html"

        code = rl.main(["--commits", str(commits), "-o", str(out)])

        assert code == 0
        assert "OCUDU Test Reports" in out.read_text(encoding="utf-8")
        assert "written" in capsys.readouterr().out

    def test_without_ingested_results_it_still_writes_the_page(self, tmp_path):
        """Until CI ingests lab results there is no commits.json; the front page must still build."""
        out = tmp_path / "index.html"

        assert rl.main(["-o", str(out)]) == 0
        assert "0 commits" in out.read_text(encoding="utf-8")

    @pytest.mark.parametrize("content", ["not json", "[]"])
    def test_a_bad_commits_file_is_reported(self, tmp_path, capsys, content):
        commits = tmp_path / "commits.json"
        commits.write_text(content, encoding="utf-8")

        assert rl.main(["--commits", str(commits), "-o", str(tmp_path / "index.html")]) == 2
        assert "ERROR" in capsys.readouterr().err


class TestReleaseOrder:
    """Same rule as the releases page (review of !101): releases.yaml order, not upload time."""

    ORDER = ["26.04 (v1.0)", "26.10 (v2.1)"]

    def test_the_latest_release_is_the_newest_in_releases_yaml_not_the_last_upload(self):
        commits = [
            _commit("aaaaaaaaaaaa", {"valor": _lab()}, "26.04 (v1.0)", "2026-12-01T00:00:00+00:00"),
            _commit("bbbbbbbbbbbb", {"valor": _lab()}, "26.10 (v2.1)", "2026-10-01T00:00:00+00:00"),
        ]

        page = rl.render_landing({"commits": commits}, NAMES, release_order=self.ORDER)

        assert "latest 26.10 (v2.1)" in _tile(page, "releases/")

    def test_search_lists_releases_in_the_same_order(self):
        commits = [
            _commit("aaaaaaaaaaaa", {"valor": _lab()}, "26.04 (v1.0)", "2026-12-01T00:00:00+00:00"),
            _commit("bbbbbbbbbbbb", {"valor": _lab()}, "26.10 (v2.1)", "2026-10-01T00:00:00+00:00"),
        ]

        page = rl.render_landing({"commits": commits}, NAMES, release_order=self.ORDER)

        labels = [i["label"] for i in _search_items(page) if i["type"] == "Release"]
        assert labels == ["26.10 (v2.1)", "26.04 (v1.0)"]

    def test_the_cli_reads_the_order_from_releases_yaml(self, tmp_path):
        releases = tmp_path / "releases.yaml"
        releases.write_text(
            'releases:\n  - name: "26.04 (v1.0)"\n    tag: a\n    ocudu_commit: ' + "a" * 40 + "\n"
            '  - name: "26.10 (v2.1)"\n    tag: b\n    ocudu_commit: ' + "b" * 40 + "\n",
            encoding="utf-8",
        )
        commits = tmp_path / "commits.json"
        late_old = _commit("aaaaaaaaaaaa", {"valor": _lab()}, "26.04 (v1.0)", "2026-12-01T00:00:00+00:00")
        new = _commit("bbbbbbbbbbbb", {"valor": _lab()}, "26.10 (v2.1)", "2026-10-01T00:00:00+00:00")
        commits.write_text(json.dumps({"commits": [late_old, new]}), encoding="utf-8")
        out = tmp_path / "index.html"

        assert rl.main(["--commits", str(commits), "--releases", str(releases), "-o", str(out)]) == 0
        assert "latest 26.10 (v2.1)" in _tile(out.read_text(encoding="utf-8"), "releases/")


class TestSharedStylesheet:
    """Same treatment as the lab pages (review of !101): the report's style.css plus only the page's own rules."""

    def test_the_page_inlines_style_css(self):
        style = (Path(rl.__file__).parent / "style.css").read_text(encoding="utf-8")

        assert style in _render([_commit("aaaaaaaaaaaa", {"valor": _lab()})])

    def test_page_rules_use_the_style_css_variables_not_their_own_palette(self):
        assert "--bg:" not in rl.PAGE_CSS
        assert "#0b1120" not in rl.PAGE_CSS
        for var in ("var(--border)", "var(--text-muted)", "var(--accent)"):
            assert var in rl.PAGE_CSS
