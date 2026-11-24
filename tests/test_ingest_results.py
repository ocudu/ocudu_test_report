# SPDX-FileCopyrightText: Copyright (C) 2026 OCUDU contributors
# SPDX-License-Identifier: BSD-3-Clause-Open-MPI

"""Tests for ingest_results.py: choosing, checking and keeping lab uploads."""

from __future__ import annotations

import json
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import ingest_results as ir  # noqa: E402
import validate_results as vr  # noqa: E402


REPO = Path(__file__).resolve().parent.parent
SCHEMA = vr.load_yaml(REPO / "schemas" / "results.schema.yaml")
LAB_IDS = {"ocudu-ci", "valor", "niwc"}
REL = "e0db566aac6e6376ddd60e83c84f58698fcc4d70"  # 26.10 tag
DEV1 = "1111111111111111111111111111111111111111"
DEV2 = "2222222222222222222222222222222222222222"
DEV3 = "3333333333333333333333333333333333333333"
RELEASES = {REL[:12]: "26.10 (v2.1)"}


def _xml(lab: str, commit: str, *suites: str, cases: str = '<testcase name="t"/>') -> bytes:
    """A valid results file with one <testsuite> per suite name."""
    props = (
        f'<properties><property name="schema_version" value="1"/><property name="lab" value="{lab}"/>'
        f'<property name="ocudu_commit" value="{commit}"/></properties>'
    )
    body = "".join(f'<testsuite name="{s}">{props}{cases}</testsuite>' for s in suites or ("TIFG",))
    return f'<?xml version="1.0"?><testsuites>{body}</testsuites>'.encode()


def _upload(root: Path, lab: str, commit: str, timestamp: str, files: dict[str, bytes]) -> Path:
    """Create results-<lab>/<sha12>-<timestamp>/ with the given files."""
    folder = root / f"results-{lab}" / f"{commit[:12]}-{timestamp}"
    folder.mkdir(parents=True)
    for name, data in files.items():
        (folder / name).write_bytes(data)
    return folder


def _run(root: Path, recent: int = ir.DEFAULT_RECENT) -> ir.IngestResult:
    return ir.ingest(ir.LocalSource(root), LAB_IDS, SCHEMA, RELEASES, recent)


def _kept(result: ir.IngestResult) -> set[tuple[str, str, str]]:
    return {(f.upload.lab, f.upload.version, f.name) for f in result.files}


class CountingSource(ir.LocalSource):
    """A LocalSource that records which uploads were read."""

    def __init__(self, root: Path):
        super().__init__(root)
        self.read: list[str] = []

    def read_file(self, upload, name):
        self.read.append(upload.version)
        return super().read_file(upload, name)


# ---------------------------------------------------------------------------
# Package names and versions
# ---------------------------------------------------------------------------


class TestParseUpload:
    """The lab, commit and time all come from the package name and version."""

    def test_valid(self):
        upload = ir.parse_upload("results-valor", f"{REL[:12]}-20261110T020000Z")
        assert (upload.lab, upload.sha12, upload.timestamp) == ("valor", REL[:12], "20261110T020000Z")

    @pytest.mark.parametrize(
        "package, version",
        [
            ("valor", f"{REL[:12]}-20261110T020000Z"),  # no results- prefix
            ("results-", f"{REL[:12]}-20261110T020000Z"),  # no lab
            ("results-valor", REL[:12]),  # no time
            ("results-valor", f"{REL[:7]}-20261110T020000Z"),  # short sha
            ("results-valor", f"{REL[:12].upper()}-20261110T020000Z"),  # upper case
            ("results-valor", f"{REL[:12]}-2026-11-10T02:00:00Z"),  # wrong time format
            ("results-valor", f"{REL[:12]}-20261310T020000Z"),  # month 13
        ],
    )
    def test_invalid(self, package, version):
        with pytest.raises(ValueError):
            ir.parse_upload(package, version)

    NOW = datetime(2026, 11, 24, 12, 0, tzinfo=timezone.utc)

    def test_future_upload_time_rejected(self):
        with pytest.raises(ValueError, match="in the future"):
            ir.parse_upload("results-valor", f"{REL[:12]}-20991101T000000Z", now=self.NOW)

    def test_small_clock_skew_allowed(self):
        upload = ir.parse_upload("results-valor", f"{REL[:12]}-20261124T123000Z", now=self.NOW)
        assert upload.timestamp == "20261124T123000Z"

    def test_just_past_the_skew_limit_rejected(self):
        with pytest.raises(ValueError, match="in the future"):
            ir.parse_upload("results-valor", f"{REL[:12]}-20261124T130100Z", now=self.NOW)

    def test_future_upload_cannot_win_latest(self, tmp_path):
        """A bogus far-future upload is reported and doesn't take the lab's "latest" slot."""
        _upload(tmp_path, "valor", DEV1, "20261101T000000Z", {"a.xml": _xml("valor", DEV1)})
        _upload(tmp_path, "valor", DEV2, "20991101T000000Z", {"a.xml": _xml("valor", DEV2)})

        result = _run(tmp_path)

        assert [s["ocudu_commit"] for s in result.snapshots] == [DEV1]
        messages = [m for err in result.errors for m in err["errors"]]
        assert any("in the future" in m for m in messages)


# ---------------------------------------------------------------------------
# Choosing commits
# ---------------------------------------------------------------------------


def _u(lab: str, commit: str, timestamp: str) -> ir.Upload:
    return ir.Upload(lab, f"{commit[:12]}-{timestamp}", commit[:12], timestamp)


class TestSelectCommits:
    """Releases, each lab's latest, and the N most recent commits."""

    def test_release_latest_per_lab_and_recent(self):
        uploads = [
            _u("valor", REL, "20261001T000000Z"),
            _u("ocudu-ci", DEV1, "20261101T000000Z"),
            _u("ocudu-ci", DEV2, "20261102T000000Z"),
            _u("ocudu-ci", DEV3, "20261103T000000Z"),
        ]
        selected = ir.select_commits(uploads, RELEASES, recent=1)
        assert selected == {
            REL[:12]: ["release:26.10 (v2.1)", "latest:valor"],
            DEV3[:12]: ["latest:ocudu-ci", "recent"],
        }

    def test_release_without_results_is_not_selected(self):
        assert ir.select_commits([_u("ocudu-ci", DEV1, "20261101T000000Z")], RELEASES, 0) == {
            DEV1[:12]: ["latest:ocudu-ci"]
        }

    def test_recent_counts_by_newest_upload_of_any_lab(self):
        uploads = [
            _u("ocudu-ci", DEV1, "20261101T000000Z"),
            _u("ocudu-ci", DEV2, "20261102T000000Z"),
            _u("valor", DEV1, "20261105T000000Z"),  # DEV1 re-tested later by another lab
        ]
        assert "recent" in ir.select_commits(uploads, {}, recent=1)[DEV1[:12]]

    def test_no_uploads(self):
        assert ir.select_commits([], RELEASES, 5) == {}


# ---------------------------------------------------------------------------
# Ingest
# ---------------------------------------------------------------------------


class TestIngest:
    """End to end against a local folder laid out like the registry."""

    def test_only_selected_commits_are_downloaded(self, tmp_path):
        _upload(tmp_path, "ocudu-ci", DEV1, "20261101T000000Z", {"a.xml": _xml("ocudu-ci", DEV1)})
        _upload(tmp_path, "ocudu-ci", DEV2, "20261102T000000Z", {"a.xml": _xml("ocudu-ci", DEV2)})
        source = CountingSource(tmp_path)

        result = ir.ingest(source, LAB_IDS, SCHEMA, {}, recent=1)

        assert source.read == [f"{DEV2[:12]}-20261102T000000Z"]
        assert [s["ocudu_commit"] for s in result.snapshots] == [DEV2]

    def test_snapshot_contents(self, tmp_path):
        _upload(tmp_path, "valor", REL, "20261001T020000Z", {"tifg.xml": _xml("valor", REL)})
        _upload(tmp_path, "ocudu-ci", REL, "20261002T020000Z", {"e2e.xml": _xml("ocudu-ci", REL, "bands")})

        [snap] = _run(tmp_path).snapshots

        assert snap["ocudu_commit"] == REL
        assert snap["release"] == "26.10 (v2.1)"
        assert snap["uploaded_at"] == "2026-10-02T02:00:00+00:00"
        assert set(snap["labs"]) == {"valor", "ocudu-ci"}
        assert snap["labs"]["valor"]["suites"] == ["TIFG"]
        assert snap["labs"]["valor"]["files"] == [f"{REL[:12]}/valor/20261001T020000Z_tifg.xml"]

    def test_snapshots_newest_first(self, tmp_path):
        _upload(tmp_path, "ocudu-ci", DEV1, "20261101T000000Z", {"a.xml": _xml("ocudu-ci", DEV1)})
        _upload(tmp_path, "valor", DEV2, "20261102T000000Z", {"a.xml": _xml("valor", DEV2)})
        assert [s["ocudu_commit"] for s in _run(tmp_path).snapshots] == [DEV2, DEV1]

    def test_invalid_file_skipped_and_reported(self, tmp_path):
        bad = _xml("ocudu-ci", DEV1).replace(b'name="schema_version" value="1"', b'name="other" value="1"')
        _upload(tmp_path, "ocudu-ci", DEV1, "20261101T000000Z", {"good.xml": _xml("ocudu-ci", DEV1), "bad.xml": bad})

        result = _run(tmp_path)

        assert {f.name for f in result.files} == {"good.xml"}
        [err] = result.errors
        assert err["file"] == "bad.xml" and err["package"] == "results-ocudu-ci"
        assert any("schema_version" in e for e in err["errors"])

    def test_file_naming_another_lab_rejected(self, tmp_path):
        _upload(tmp_path, "valor", DEV1, "20261101T000000Z", {"a.xml": _xml("niwc", DEV1)})
        result = _run(tmp_path)
        assert not result.files
        assert any("expected lab 'valor'" in e for e in result.errors[0]["errors"])

    def test_file_commit_must_match_version(self, tmp_path):
        _upload(tmp_path, "valor", DEV1, "20261101T000000Z", {"a.xml": _xml("valor", DEV2)})
        result = _run(tmp_path)
        assert not result.files and not result.snapshots
        assert "upload version says" in result.errors[0]["errors"][0]

    def test_unknown_lab_and_bad_version_skipped_without_download(self, tmp_path):
        _upload(tmp_path, "mystery", DEV1, "20261101T000000Z", {"a.xml": _xml("valor", DEV1)})
        (tmp_path / "results-valor" / "not-a-version").mkdir(parents=True)
        source = CountingSource(tmp_path)

        result = ir.ingest(source, LAB_IDS, SCHEMA, {})

        assert source.read == []
        messages = [e for err in result.errors for e in err["errors"]]
        assert any("unknown lab 'mystery'" in m for m in messages)
        assert any("not-a-version" in m for m in messages)

    def test_non_xml_files_ignored(self, tmp_path):
        _upload(tmp_path, "valor", DEV1, "20261101T000000Z", {"a.xml": _xml("valor", DEV1), "a.xml.sig": b"signature"})
        result = _run(tmp_path)
        assert {f.name for f in result.files} == {"a.xml"} and not result.errors

    def test_newer_upload_of_a_suite_wins(self, tmp_path):
        _upload(tmp_path, "valor", DEV1, "20261101T000000Z", {"old.xml": _xml("valor", DEV1, "TIFG")})
        _upload(tmp_path, "valor", DEV1, "20261102T000000Z", {"new.xml": _xml("valor", DEV1, "TIFG")})

        result = _run(tmp_path)

        assert {f.name for f in result.files} == {"new.xml"}
        assert result.snapshots[0]["labs"]["valor"]["superseded"] == [f"{DEV1[:12]}-20261101T000000Z/old.xml"]

    def test_older_upload_keeps_suites_the_newer_one_lacks(self, tmp_path):
        _upload(tmp_path, "valor", DEV1, "20261101T000000Z", {"old.xml": _xml("valor", DEV1, "TIFG", "WG11")})
        _upload(tmp_path, "valor", DEV1, "20261102T000000Z", {"new.xml": _xml("valor", DEV1, "TIFG")})

        result = _run(tmp_path)

        old = next(f for f in result.files if f.name == "old.xml")
        assert old.suites == ["WG11"]
        assert [ts.get("name") for ts in ET.fromstring(old.data)] == ["WG11"]
        assert result.snapshots[0]["labs"]["valor"]["suites"] == ["TIFG", "WG11"]

    def test_same_suite_name_in_several_files_of_one_upload_all_kept(self, tmp_path):
        # 26.04 CI results have dozens of files whose suites are all called "pytest".
        files = {f"{n}.xml": _xml("ocudu-ci", DEV1, "pytest") for n in ("a", "b", "c")}
        _upload(tmp_path, "ocudu-ci", DEV1, "20261101T000000Z", files)
        assert len(_run(tmp_path).files) == 3

    def test_rerunning_one_job_leaves_the_others_with_the_same_suite_name(self, tmp_path):
        # Every job's suite is called "pytest", but each runs different tests.
        def job(n: str) -> bytes:
            return _xml("ocudu-ci", DEV1, "pytest", cases=f'<testcase classname="{n}" name="t"/>')

        _upload(tmp_path, "ocudu-ci", DEV1, "20261101T000000Z", {f"{n}.xml": job(n) for n in "abc"})
        _upload(tmp_path, "ocudu-ci", DEV1, "20261102T000000Z", {"a.xml": job("a")})

        result = _run(tmp_path)

        assert _kept(result) == {
            ("ocudu-ci", f"{DEV1[:12]}-20261102T000000Z", "a.xml"),
            ("ocudu-ci", f"{DEV1[:12]}-20261101T000000Z", "b.xml"),
            ("ocudu-ci", f"{DEV1[:12]}-20261101T000000Z", "c.xml"),
        }
        assert result.snapshots[0]["labs"]["ocudu-ci"]["superseded"] == [f"{DEV1[:12]}-20261101T000000Z/a.xml"]

    def test_same_suite_name_but_different_tests_is_not_superseded(self, tmp_path):
        old = _xml("valor", DEV1, "TIFG", cases='<testcase name="1.1"/>')
        new = _xml("valor", DEV1, "TIFG", cases='<testcase name="2.2"/>')
        _upload(tmp_path, "valor", DEV1, "20261101T000000Z", {"old.xml": old})
        _upload(tmp_path, "valor", DEV1, "20261102T000000Z", {"new.xml": new})
        assert {f.name for f in _run(tmp_path).files} == {"old.xml", "new.xml"}

    def test_labs_never_supersede_each_other(self, tmp_path):
        _upload(tmp_path, "valor", DEV1, "20261101T000000Z", {"a.xml": _xml("valor", DEV1, "TIFG")})
        _upload(tmp_path, "niwc", DEV1, "20261102T000000Z", {"a.xml": _xml("niwc", DEV1, "TIFG")})
        assert {f.upload.lab for f in _run(tmp_path).files} == {"valor", "niwc"}

    def test_commit_with_only_bad_files_has_no_snapshot(self, tmp_path):
        _upload(tmp_path, "valor", DEV1, "20261101T000000Z", {"a.xml": b"<oops"})
        result = _run(tmp_path)
        assert result.snapshots == [] and len(result.errors) == 1

    def test_missing_folder(self, tmp_path):
        with pytest.raises(ir.IngestError):
            _run(tmp_path / "nope")


class TestWriteOutput:
    """Files and JSON land where the report expects them."""

    def test_layout(self, tmp_path):
        src, out = tmp_path / "src", tmp_path / "out"
        _upload(src, "valor", REL, "20261001T020000Z", {"tifg.xml": _xml("valor", REL)})
        _upload(src, "valor", DEV1, "20261101T000000Z", {"bad.xml": b"<oops"})

        ir.write_output(_run(src), out)

        assert (out / REL[:12] / "valor" / "20261001T020000Z_tifg.xml").is_file()
        snapshots = json.loads((out / "snapshots.json").read_text(encoding="utf-8"))
        errors = json.loads((out / "ingest_errors.json").read_text(encoding="utf-8"))
        assert snapshots["schema_version"] == 1 and len(snapshots["snapshots"]) == 1
        assert errors["errors"][0]["file"] == "bad.xml"

    def test_unsafe_file_name_is_flattened(self):
        upload = ir.Upload("valor", f"{DEV1[:12]}-20261101T000000Z", DEV1[:12], "20261101T000000Z")
        kept = ir.KeptFile(upload, "../../etc/my file.xml", DEV1, ["TIFG"], b"")
        assert kept.output_name == "20261101T000000Z_my_file.xml"


def test_load_releases_from_repo():
    assert ir.load_releases(REPO / "releases.yaml")[REL[:12]] == "26.10 (v2.1)"


# ---------------------------------------------------------------------------
# Registry source (HTTP mocked)
# ---------------------------------------------------------------------------

API = "https://gitlab.example/api/v4"


class FakeResponse:
    def __init__(self, status_code=200, json_data=None, content=b"", next_page=""):
        self.status_code = status_code
        self._json = json_data
        self.content = content
        self.headers = {"X-Next-Page": next_page}

    def json(self):
        return self._json


class FakeSession:
    """Answers GETs from a {(url, page): response} table and records calls."""

    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def get(self, url, headers=None, params=None, timeout=None):
        self.calls.append((url, dict(params or {}), headers, timeout))
        page = (params or {}).get("page")
        response = self.routes.get((url, page), self.routes.get((url, None)))
        if isinstance(response, Exception):
            raise response
        return response or FakeResponse(404)


def _registry(routes):
    session = FakeSession(routes)
    return ir.RegistrySource(API, "42", {"PRIVATE-TOKEN": "t"}, session=session), session


PKG_URL = f"{API}/projects/42/packages"


class TestRegistrySource:
    """Listing, pagination and downloads against the GitLab API."""

    def test_list_uploads_paginates_and_filters_on_prefix(self):
        source, session = _registry(
            {
                (PKG_URL, "1"): FakeResponse(
                    json_data=[{"id": 1, "name": "results-valor", "version": "v1"}], next_page="2"
                ),
                (PKG_URL, "2"): FakeResponse(
                    json_data=[
                        {"id": 2, "name": "test-report-results-x", "version": "v2"},  # partial-match noise
                        {"id": 3, "name": "results-niwc", "version": "v3"},
                    ]
                ),
            }
        )
        assert source.list_uploads() == [("results-valor", "v1", 1), ("results-niwc", "v3", 3)]
        assert session.calls[0][1]["package_name"] == "results-"
        assert session.calls[0][2] == {"PRIVATE-TOKEN": "t"} and session.calls[0][3] == ir._HTTP_TIMEOUT

    @pytest.mark.parametrize("status", [401, 403])
    def test_listing_without_permission_mentions_gitlab_token(self, status):
        source, _ = _registry({(PKG_URL, "1"): FakeResponse(status)})
        with pytest.raises(ir.IngestError, match="GITLAB_TOKEN"):
            source.list_uploads()

    def test_listing_transport_error(self):
        source, _ = _registry({(PKG_URL, "1"): requests.ConnectionError("down")})
        with pytest.raises(ir.IngestError, match="could not reach"):
            source.list_uploads()

    def test_list_files_keeps_each_name_once(self):
        upload = ir.Upload("valor", "v1", DEV1[:12], "20261101T000000Z", ref=7)
        source, _ = _registry(
            {
                (f"{API}/projects/42/packages/7/package_files", "1"): FakeResponse(
                    json_data=[
                        {"id": 10, "file_name": "a.xml"},
                        {"id": 11, "file_name": "a.xml.sig"},
                        {"id": 12, "file_name": "a.xml"},  # re-upload
                    ]
                )
            }
        )
        assert source.list_files(upload) == ["a.xml", "a.xml.sig"]

    def test_read_file_url_and_errors(self):
        upload = ir.Upload("valor", f"{DEV1[:12]}-20261101T000000Z", DEV1[:12], "20261101T000000Z", ref=7)
        url = f"{API}/projects/42/packages/generic/results-valor/{upload.version}/my%20file.xml"
        source, _ = _registry({(url, None): FakeResponse(content=b"<x/>")})
        assert source.read_file(upload, "my file.xml") == b"<x/>"
        with pytest.raises(ir.FetchError, match="HTTP 404"):
            source.read_file(upload, "missing.xml")

    def test_end_to_end_with_a_failed_download(self):
        version = f"{DEV1[:12]}-20261101T000000Z"
        files_url = f"{API}/projects/42/packages/7/package_files"
        generic = f"{API}/projects/42/packages/generic/results-valor/{version}"
        source, _ = _registry(
            {
                (PKG_URL, "1"): FakeResponse(json_data=[{"id": 7, "name": "results-valor", "version": version}]),
                (files_url, "1"): FakeResponse(
                    json_data=[{"id": 1, "file_name": "ok.xml"}, {"id": 2, "file_name": "gone.xml"}]
                ),
                (f"{generic}/ok.xml", None): FakeResponse(content=_xml("valor", DEV1)),
                (f"{generic}/gone.xml", None): FakeResponse(500),
            }
        )
        result = ir.ingest(source, LAB_IDS, SCHEMA, {})
        assert {f.name for f in result.files} == {"ok.xml"}
        assert result.errors[0]["file"] == "gone.xml" and "HTTP 500" in result.errors[0]["errors"][0]


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


class TestMain:
    """Command-line behaviour and exit codes."""

    def test_from_dir(self, tmp_path, capsys):
        src, out = tmp_path / "src", tmp_path / "out"
        _upload(src, "valor", REL, "20261001T020000Z", {"tifg.xml": _xml("valor", REL)})
        assert ir.main(["--from-dir", str(src), "-o", str(out)]) == 0
        assert "e0db566aac6e (26.10 (v2.1)): valor" in capsys.readouterr().out
        assert (out / "snapshots.json").is_file()

    def test_listing_failure_exits_1(self, tmp_path):
        assert ir.main(["--from-dir", str(tmp_path / "nope"), "-o", str(tmp_path / "out")]) == 1

    def test_output_must_be_empty(self, tmp_path):
        out = tmp_path / "out"
        out.mkdir()
        (out / "old.txt").write_text("x")
        with pytest.raises(SystemExit) as exc:
            ir.main(["--from-dir", str(tmp_path), "-o", str(out)])
        assert exc.value.code == 2

    @pytest.mark.parametrize("args", [[], ["--from-dir", "a", "--project-id", "1"]], ids=["no source", "both sources"])
    def test_exactly_one_source(self, tmp_path, args):
        with pytest.raises(SystemExit):
            ir.main([*args, "-o", str(tmp_path / "out")])

    def test_registry_needs_a_token(self, tmp_path, monkeypatch):
        monkeypatch.delenv("GITLAB_TOKEN", raising=False)
        monkeypatch.delenv("CI_JOB_TOKEN", raising=False)
        with pytest.raises(SystemExit):
            ir.main(["--project-id", "1", "-o", str(tmp_path / "out")])
