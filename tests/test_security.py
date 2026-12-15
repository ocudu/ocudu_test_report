# SPDX-FileCopyrightText: Copyright (C) 2021-2026 Software Radio Systems Limited
# SPDX-FileCopyrightText: Copyright (C) 2026 OCUDU contributors
# SPDX-License-Identifier: BSD-3-Clause-Open-MPI

"""Security regression tests: markup injection and unsafe archive paths.

Test logs, URLs and archives can come from third-party labs, so none of them
may turn into live HTML or write outside the output directory.
"""

from __future__ import annotations

import io
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import fetch_run  # noqa: E402  # isort: skip
import render_comparison  # noqa: E402  # isort: skip
import xunit_report  # noqa: E402  # isort: skip

PAYLOAD = "<img src=x onerror=alert(1)>"


class TestLogsAreEscaped:
    def test_ansi_to_html_escapes_markup(self):
        out = xunit_report._ansi_to_html(PAYLOAD)
        assert "<img" not in out
        assert "&lt;img" in out

    def test_colours_still_render(self):
        out = xunit_report._ansi_to_html("\x1b[31mERROR\x1b[0m")
        assert "<span" in out and "ERROR" in out

    def test_external_log_preview_is_escaped(self, tmp_path):
        out = xunit_report._render_external_log(PAYLOAD, "s", "c", "n", "out", "system-out", tmp_path)
        assert "<img" not in out

    def test_external_log_sidecar_is_escaped(self, tmp_path):
        text = "\n".join([PAYLOAD] * 500)
        xunit_report._render_external_log(text, "s", "c", "n", "out", "system-out", tmp_path)
        sidecars = list(tmp_path.glob("*.html"))
        assert sidecars
        assert "<img" not in sidecars[0].read_text(encoding="utf-8")


class TestGitlabLink:
    @pytest.mark.parametrize(
        "url",
        [
            "javascript:alert(1)",
            "JavaScript:alert(1)",
            "data:text/html,<script>1</script>",
            "//evil.example/x",
            "/relative",
        ],
    )
    def test_non_http_urls_are_dropped(self, url):
        assert xunit_report._gitlab_link(url) == ""

    def test_empty_url_is_dropped(self):
        assert xunit_report._gitlab_link("") == ""

    @pytest.mark.parametrize("url", ["https://gitlab.com/a/b", "http://gitlab.example/a"])
    def test_http_urls_kept_with_noopener(self, url):
        out = xunit_report._gitlab_link(url)
        assert f'href="{url}"' in out
        assert 'rel="noopener noreferrer"' in out

    def test_url_is_attribute_escaped(self):
        out = xunit_report._gitlab_link('https://x.example/"onmouseover="alert(1)')
        assert '"onmouseover=' not in out


class TestComparisonPill:
    def test_status_is_escaped_in_text_and_class(self):
        entry = {
            "key": "t",
            "status_base": '"><script>alert(1)</script>',
            "status_head": "passed",
            "duration_base": 1.0,
            "duration_head": 1.0,
            "labels": [],
        }
        out = render_comparison._render_entry_row(entry)
        assert "<script>" not in out


def _zip_bytes(names: list[str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name in names:
            zf.writestr(name, b"x")
    return buf.getvalue()


class TestExtractRunPaths:
    def test_parent_traversal_is_skipped(self, tmp_path):
        out = tmp_path / "a" / "out"
        extracted = fetch_run.extract_run(_zip_bytes(["public/../../evil.txt", "../up.txt", "public/ok.txt"]), out)
        assert extracted == ["ok.txt"]
        assert (out / "ok.txt").exists()
        assert not (tmp_path / "a" / "evil.txt").exists()
        assert not (tmp_path / "a" / "up.txt").exists()
        assert not (tmp_path / "evil.txt").exists()

    def test_absolute_member_is_skipped(self, tmp_path):
        out = tmp_path / "out"
        target = tmp_path / "abs.txt"
        extracted = fetch_run.extract_run(_zip_bytes([str(target).replace("\\", "/")]), out)
        assert extracted == []
        assert not target.exists()

    def test_nested_paths_still_extract(self, tmp_path):
        out = tmp_path / "out"
        extracted = fetch_run.extract_run(_zip_bytes(["public/logs/a/b.html"]), out)
        assert extracted == ["logs/a/b.html"]
        assert (out / "logs" / "a" / "b.html").exists()
