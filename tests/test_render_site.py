# SPDX-FileCopyrightText: Copyright (C) 2026 OCUDU contributors
# SPDX-License-Identifier: BSD-3-Clause-Open-MPI

"""Tests for render_site.py: the lab and release pages built from commits.json."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import render_site as rs  # noqa: E402

LABS = {"ocudu-ci": "OCUDU CI", "valor": "VALOR", "niwc": "NIWC"}


def _lab(tests=10, passed=9, failed=1, skipped=0, uploaded_at="2026-11-20T10:00:00+00:00"):
    return {"tests": tests, "passed": passed, "failed": failed, "skipped": skipped, "uploaded_at": uploaded_at}


def _commit(sha12, labs, release=None):
    return {"sha12": sha12, "ocudu_commit": sha12 + "0" * 28, "release": release, "uploaded_at": "", "labs": labs}


def _read(out: Path, rel: str) -> str:
    return (out / rel).read_text(encoding="utf-8")


def test_pages_land_where_gitlab_pages_serves_them(tmp_path):
    """/labs -> labs/index.html, /labs/valor -> labs/valor.html, same for releases."""
    commits = [_commit("aaaaaaaaaaaa", {"ocudu-ci": _lab(), "valor": _lab()}, "26.10 (v2.1)")]

    rs.build_site({"commits": commits}, None, LABS, tmp_path)

    for rel in (
        "labs/index.html",
        "labs/ocudu-ci.html",
        "labs/valor.html",
        "releases/index.html",
        "releases/26.10.html",
    ):
        assert (tmp_path / rel).is_file(), rel
    # A labs.html beside labs/ would make Pages redirect /labs to /labs/ and 404.
    assert not (tmp_path / "labs.html").exists()
    assert not (tmp_path / "releases.html").exists()


def _all_files(root: Path) -> set[str]:
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}


def test_release_slug_is_the_short_name():
    assert rs.release_slug("26.10 (v2.1)") == "26.10"
    assert rs.release_slug("27.01.1") == "27.01.1"


def test_unsafe_names_never_become_files(tmp_path):
    """Lab ids and release names come from uploads; none may write outside labs/ or releases/."""
    out = tmp_path / "public"
    bad_labs = ["../../evil", "Valor", "valor/x", "", "a..b", "-x"]
    bad_releases = ["../evil", "..", "/abs", "a/b", "<b>x</b>", " 26.10"]
    commits = [_commit("aaaaaaaaaaaa", {lab: _lab() for lab in bad_labs + ["valor"]})]
    commits += [_commit(f"{i:012x}", {"valor": _lab()}, name) for i, name in enumerate(bad_releases, 1)]

    rs.build_site({"commits": commits}, None, LABS, out)

    assert _all_files(out) == {"labs/index.html", "labs/valor.html", "releases/index.html"}
    assert not (tmp_path / "evil.html").exists()


def test_two_releases_with_the_same_slug_keep_the_newest(tmp_path):
    """ "26.10" and "26.10 (v2.1)" both slug to 26.10; one page, for the newest upload, not a random one."""
    old = {**_commit("aaaaaaaaaaaa", {"valor": _lab()}, "26.10"), "uploaded_at": "2026-10-01T00:00:00+00:00"}
    new = {**_commit("bbbbbbbbbbbb", {"valor": _lab()}, "26.10 (v2.1)"), "uploaded_at": "2026-10-20T00:00:00+00:00"}

    rs.build_site({"commits": [new, old]}, None, LABS, tmp_path)

    page = _read(tmp_path, "releases/26.10.html")
    assert "bbbbbbbbbbbb" in page
    assert "aaaaaaaaaaaa" not in page


def _site(tmp_path, commits, errors=None):
    rs.build_site({"commits": commits}, {"errors": errors or []}, LABS, tmp_path)
    return tmp_path


class TestLabPage:
    def test_lists_every_commit_the_lab_tested_newest_first_with_change_vs_previous(self, tmp_path):
        commits = [
            _commit("aaaaaaaaaaaa", {"valor": _lab(passed=8, failed=2, uploaded_at="2026-10-01T00:00:00+00:00")}),
            _commit("bbbbbbbbbbbb", {"valor": _lab(passed=9, failed=1, uploaded_at="2026-11-01T00:00:00+00:00")}),
        ]

        page = _read(_site(tmp_path, commits), "labs/valor.html")

        assert page.index("bbbbbbbbbbbb") < page.index("aaaaaaaaaaaa")
        assert "90.0%" in page and "80.0%" in page
        assert "+10.0" in page  # 80% -> 90%

    def test_links_each_commit_to_its_page(self, tmp_path):
        page = _read(_site(tmp_path, [_commit("aaaaaaaaaaaa", {"valor": _lab()})]), "labs/valor.html")

        assert 'href="../commits/aaaaaaaaaaaa/report.html"' in page

    def test_only_shows_this_labs_results(self, tmp_path):
        commits = [_commit("aaaaaaaaaaaa", {"valor": _lab()}), _commit("bbbbbbbbbbbb", {"niwc": _lab()})]

        page = _read(_site(tmp_path, commits), "labs/valor.html")

        assert "aaaaaaaaaaaa" in page
        assert "bbbbbbbbbbbb" not in page

    def test_shows_only_this_labs_rejected_uploads(self, tmp_path):
        errors = [
            {"package": "results-valor", "version": "v1", "file": "a.xml", "errors": ["valor problem"]},
            {"package": "results-niwc", "version": "v2", "file": "b.xml", "errors": ["niwc problem"]},
        ]

        page = _read(_site(tmp_path, [_commit("aaaaaaaaaaaa", {"valor": _lab()})], errors), "labs/valor.html")

        assert "valor problem" in page
        assert "niwc problem" not in page

    def test_says_when_nothing_was_rejected(self, tmp_path):
        page = _read(_site(tmp_path, [_commit("aaaaaaaaaaaa", {"valor": _lab()})]), "labs/valor.html")

        assert "No uploads were rejected." in page

    def test_says_whether_it_is_ci_or_third_party(self, tmp_path):
        out = _site(tmp_path, [_commit("aaaaaaaaaaaa", {"valor": _lab(), "ocudu-ci": _lab()})])

        assert 'class="kind ci"' in _read(out, "labs/ocudu-ci.html")
        assert 'class="kind tp"' in _read(out, "labs/valor.html")

    def test_a_lab_where_nothing_ran_says_so_instead_of_dividing_by_zero(self, tmp_path):
        commits = [_commit("aaaaaaaaaaaa", {"valor": _lab(tests=3, passed=0, failed=0, skipped=3)})]

        page = _read(_site(tmp_path, commits), "labs/valor.html")

        assert "no results" in page


class TestLabsIndex:
    def test_ci_and_third_party_labs_are_in_separate_sections(self, tmp_path):
        out = _site(tmp_path, [_commit("aaaaaaaaaaaa", {"ocudu-ci": _lab(), "valor": _lab(), "niwc": _lab()})])

        page = _read(out, "labs/index.html")
        ci = page.split('id="ci"')[1].split("</section>")[0]
        tp = page.split('id="third-party"')[1].split("</section>")[0]

        assert 'href="ocudu-ci"' in ci and "valor" not in ci
        assert 'href="valor"' in tp and 'href="niwc"' in tp and "ocudu-ci" not in tp

    def test_a_lab_shows_its_rejected_count_linking_to_its_rejected_tab(self, tmp_path):
        errors = [{"package": "results-valor", "version": "v1", "file": "a.xml", "errors": ["x"]}] * 2

        page = _read(_site(tmp_path, [_commit("aaaaaaaaaaaa", {"valor": _lab()})], errors), "labs/index.html")

        assert 'href="valor#rejected"' in page
        assert ">2<" in page

    def test_uploads_from_unknown_labs_are_listed_as_unattributed(self, tmp_path):
        errors = [
            {"package": "results-acme", "version": "v9", "file": None, "errors": ["unknown lab 'acme'"]},
            {"package": "results-valor", "version": "v1", "file": "a.xml", "errors": ["valor problem"]},
        ]

        page = _read(_site(tmp_path, [_commit("aaaaaaaaaaaa", {"valor": _lab()})], errors), "labs/index.html")
        unattributed = page.split('id="unattributed"')[1].split("</section>")[0]

        assert "results-acme" in unattributed
        assert "valor problem" not in unattributed

    def test_a_lab_with_only_rejected_uploads_still_gets_a_page(self, tmp_path):
        errors = [{"package": "results-niwc", "version": "v1", "file": "a.xml", "errors": ["bad"]}]

        out = _site(tmp_path, [_commit("aaaaaaaaaaaa", {"valor": _lab()})], errors)

        assert "bad" in _read(out, "labs/niwc.html")
        assert 'href="niwc"' in _read(out, "labs/index.html")


class TestReleases:
    def test_index_lists_releases_newest_first_linking_to_their_page(self, tmp_path):
        commits = [
            {
                **_commit("aaaaaaaaaaaa", {"ocudu-ci": _lab()}, "26.04 (v1.0)"),
                "uploaded_at": "2026-04-20T00:00:00+00:00",
            },
            {
                **_commit("bbbbbbbbbbbb", {"ocudu-ci": _lab()}, "26.10 (v2.1)"),
                "uploaded_at": "2026-10-20T00:00:00+00:00",
            },
        ]

        page = _read(_site(tmp_path, commits), "releases/index.html")

        assert page.index("26.10 (v2.1)") < page.index("26.04 (v1.0)")
        assert 'href="26.10"' in page and 'href="26.04"' in page

    def test_index_has_a_filter(self, tmp_path):
        page = _read(_site(tmp_path, [_commit("aaaaaaaaaaaa", {"valor": _lab()}, "26.10")]), "releases/index.html")

        assert 'id="release-filter"' in page

    def test_release_page_lists_each_lab_that_tested_it_ci_first(self, tmp_path):
        commit = _commit("aaaaaaaaaaaa", {"valor": _lab(passed=8, failed=2), "ocudu-ci": _lab()}, "26.10 (v2.1)")

        page = _read(_site(tmp_path, [commit]), "releases/26.10.html")

        assert page.index('href="../labs/ocudu-ci"') < page.index('href="../labs/valor"')
        assert "80.0%" in page
        assert 'href="../commits/aaaaaaaaaaaa/report.html"' in page

    def test_no_releases_says_so(self, tmp_path):
        page = _read(_site(tmp_path, [_commit("aaaaaaaaaaaa", {"valor": _lab()})]), "releases/index.html")

        assert "No pinned release has results yet." in page


class TestSafety:
    def test_text_from_the_json_files_cannot_inject_markup(self, tmp_path):
        commits = [_commit("aaaaaaaaaaaa", {"valor": _lab()}, "26.10 <b>x</b>")]
        errors = [{"package": "results-valor", "version": "<i>v</i>", "file": '"><img src=x>', "errors": ["<u>e</u>"]}]
        names = {"valor": "<script>VALOR</script>"}

        rs.build_site({"commits": commits}, {"errors": errors}, names, tmp_path)

        for rel in ("labs/index.html", "labs/valor.html", "releases/index.html", "releases/26.10.html"):
            page = _read(tmp_path, rel)
            for raw in ("<script>VALOR", "<b>x</b>", "<i>v</i>", "<img", "<u>e</u>"):
                assert raw not in page, (rel, raw)

    def test_a_commit_id_that_is_not_12_hex_digits_is_not_linked(self, tmp_path):
        commits = [_commit("../../etc/x", {"valor": _lab()}, "26.10"), _commit("AAAAAAAAAAAA", {"valor": _lab()})]

        out = _site(tmp_path, commits)

        for rel in ("labs/valor.html", "releases/26.10.html"):
            assert "commits/" not in _read(out, rel)

    def test_a_count_that_is_not_a_number_is_an_error(self, tmp_path):
        import pytest

        with pytest.raises(ValueError):
            _site(tmp_path, [_commit("aaaaaaaaaaaa", {"valor": _lab(tests="<b>1</b>")})])


class TestCli:
    def _labs_yaml(self, tmp_path: Path) -> Path:
        path = tmp_path / "labs.yaml"
        path.write_text(
            "labs:\n  - id: ocudu-ci\n    name: OCUDU CI\n  - id: valor\n    name: VALOR\n", encoding="utf-8"
        )
        return path

    def test_writes_the_site_with_display_names_from_labs_yaml(self, tmp_path, capsys):
        import json

        commits = tmp_path / "commits.json"
        commits.write_text(json.dumps({"commits": [_commit("aaaaaaaaaaaa", {"valor": _lab()})]}), encoding="utf-8")
        out = tmp_path / "public"

        code = rs.main(["--commits", str(commits), "--labs", str(self._labs_yaml(tmp_path)), "-o", str(out)])

        assert code == 0
        assert "<h1>VALOR</h1>" in _read(out, "labs/valor.html")
        assert "written" in capsys.readouterr().out

    def test_a_bad_commits_file_is_reported_and_writes_nothing(self, tmp_path, capsys):
        commits = tmp_path / "commits.json"
        out = tmp_path / "public"
        for content in ("not json", "[]"):
            commits.write_text(content, encoding="utf-8")

            code = rs.main(["--commits", str(commits), "--labs", str(self._labs_yaml(tmp_path)), "-o", str(out)])

            assert code == 2
            assert "ERROR" in capsys.readouterr().err
            assert not out.exists()

    def test_a_bad_count_is_reported_and_writes_nothing(self, tmp_path, capsys):
        import json

        commits = tmp_path / "commits.json"
        commits.write_text(
            json.dumps({"commits": [_commit("aaaaaaaaaaaa", {"valor": _lab(tests="x")})]}), encoding="utf-8"
        )
        out = tmp_path / "public"

        code = rs.main(["--commits", str(commits), "--labs", str(self._labs_yaml(tmp_path)), "-o", str(out)])

        assert code == 2
        assert "ERROR" in capsys.readouterr().err
        assert not (out / "labs").exists()


class TestReleaseOrder:
    """Review of !101: releases are listed in releases.yaml order, newest first, not by upload time."""

    ORDER = ["26.04 (v1.0)", "26.10 (v2.1)"]  # releases.yaml lists them oldest first

    def _index(self, tmp_path, commits):
        rs.build_site({"commits": commits}, None, LABS, tmp_path, release_order=self.ORDER)
        return _read(tmp_path, "releases/index.html")

    def test_a_late_reupload_of_an_old_release_does_not_jump_ahead(self, tmp_path):
        commits = [
            {
                **_commit("aaaaaaaaaaaa", {"ocudu-ci": _lab()}, "26.04 (v1.0)"),
                "uploaded_at": "2026-12-01T00:00:00+00:00",
            },
            {
                **_commit("bbbbbbbbbbbb", {"ocudu-ci": _lab()}, "26.10 (v2.1)"),
                "uploaded_at": "2026-10-20T00:00:00+00:00",
            },
        ]

        page = self._index(tmp_path, commits)

        assert page.index("26.10 (v2.1)") < page.index("26.04 (v1.0)")

    def test_releases_not_in_releases_yaml_come_after_by_name_newest_first(self, tmp_path):
        commits = [
            _commit("aaaaaaaaaaaa", {"valor": _lab()}, "26.04 (v1.0)"),
            _commit("bbbbbbbbbbbb", {"valor": _lab()}, "26.11"),
            _commit("cccccccccccc", {"valor": _lab()}, "27.01"),
        ]

        page = self._index(tmp_path, commits)

        assert page.index("26.04 (v1.0)") < page.index(">27.01<") < page.index(">26.11<")

    def test_the_cli_reads_the_order_from_releases_yaml(self, tmp_path):
        import json

        releases = tmp_path / "releases.yaml"
        releases.write_text(
            "releases:\n"
            '  - name: "26.04 (v1.0)"\n    tag: a\n    ocudu_commit: ' + "a" * 40 + "\n"
            '  - name: "26.10 (v2.1)"\n    tag: b\n    ocudu_commit: ' + "b" * 40 + "\n",
            encoding="utf-8",
        )
        commits = tmp_path / "commits.json"
        late_old = {
            **_commit("aaaaaaaaaaaa", {"valor": _lab()}, "26.04 (v1.0)"),
            "uploaded_at": "2026-12-01T00:00:00+00:00",
        }
        new = {**_commit("bbbbbbbbbbbb", {"valor": _lab()}, "26.10 (v2.1)"), "uploaded_at": "2026-10-01T00:00:00+00:00"}
        commits.write_text(json.dumps({"commits": [late_old, new]}), encoding="utf-8")
        out = tmp_path / "public"

        code = rs.main(["--commits", str(commits), "--releases", str(releases), "-o", str(out)])

        page = _read(out, "releases/index.html")
        assert code == 0
        assert page.index("26.10 (v2.1)") < page.index("26.04 (v1.0)")


class TestSharedStylesheet:
    """Review of !101: the pages use the report's style.css and keep only their own rules."""

    def test_every_page_inlines_style_css(self, tmp_path):
        style = (Path(rs.__file__).parent / "style.css").read_text(encoding="utf-8")
        _site(tmp_path, [_commit("aaaaaaaaaaaa", {"valor": _lab()}, "26.10")])

        for rel in ("labs/index.html", "labs/valor.html", "releases/index.html", "releases/26.10.html"):
            assert style in _read(tmp_path, rel), rel

    def test_page_rules_use_the_style_css_variables_not_their_own_palette(self):
        assert "--bg:" not in rs.PAGE_CSS
        assert "#0b1120" not in rs.PAGE_CSS
        for var in ("var(--border)", "var(--text-muted)", "var(--accent)"):
            assert var in rs.PAGE_CSS

    def test_tables_use_the_report_table_classes(self, tmp_path):
        page = _read(_site(tmp_path, [_commit("aaaaaaaaaaaa", {"valor": _lab()})]), "labs/valor.html")

        assert '<div class="table-wrap">' in page and '<table class="feature-table">' in page
