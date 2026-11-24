#!/usr/bin/env python3

# SPDX-FileCopyrightText: Copyright (C) 2026 OCUDU contributors
# SPDX-License-Identifier: BSD-3-Clause-Open-MPI

"""Collect lab results from the package registry for the report.

Labs push JUnit XML results to this project's Generic Package Registry
(issue #8): one package per lab, named ``results-<lab>``, and one version per
upload, named ``<ocudu_sha12>-<YYYYMMDDTHHMMSSZ>``. This script works out
which uploads the report needs, downloads only those, checks them, and writes
them out for the report to render.

1. List the uploads. Only package names and versions are read here, so
   nothing is downloaded yet.
2. Pick the commits to show: every pinned release in releases.yaml that has
   results, each lab's most recent upload, and the N most recent commits.
3. Download the uploads for those commits. Every XML file is checked with
   validate_results.py, and has to name the same lab and commit as the
   package and version it came from. Files that fail are skipped and listed
   in ingest_errors.json, so one bad upload never stops the report.
4. If a lab uploaded the same suite more than once for a commit, the newest
   upload replaces the older one. "Same suite" means the same <testsuite
   name> and at least one test case in common, so re-running one job doesn't
   drop other jobs' results that use the same suite name.

Output, under --output:

  <sha12>/<lab>/<timestamp>_<file>.xml   the results to render
  snapshots.json                         the commits, labs and uploads kept
  ingest_errors.json                     the files that were skipped, and why

The results can come from the registry (--project-id) or from a local folder
laid out the same way (--from-dir, holding results-<lab>/<version>/*.xml),
which is useful for testing and for building the report offline. Listing
packages in the registry needs GITLAB_TOKEN; the CI job token gets a 401.

Signatures (labs/<lab>.pub) aren't checked yet, so .sig files are ignored.

Exit codes:
  0  - ingest finished (some files may still be listed in ingest_errors.json)
  1  - the uploads could not be listed
  2  - usage / setup error
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional, Protocol
from urllib.parse import quote

import validate_results

try:
    import requests
except ImportError:
    print("ERROR: requests is required. Install with: pip install requests", file=sys.stderr)
    sys.exit(2)


_REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_RELEASES_FILE = _REPO_ROOT / "releases.yaml"
DEFAULT_RECENT = 5

PACKAGE_PREFIX = "results-"
_VERSION_RE = re.compile(r"^(?P<sha12>[0-9a-f]{12})-(?P<timestamp>\d{8}T\d{6}Z)$")
_TIMESTAMP_FORMAT = "%Y%m%dT%H%M%SZ"
# Allowance for a lab whose clock runs a little fast.
MAX_FUTURE_SKEW = timedelta(hours=1)
_HTTP_TIMEOUT = 30
_PER_PAGE = 100


class IngestError(Exception):
    """Raised when the uploads can't be listed at all."""


class FetchError(Exception):
    """Raised when one listing or file can't be read."""

    def __init__(self, message: str, status: Optional[int] = None):
        super().__init__(message)
        self.status = status


# ---------------------------------------------------------------------------
# Uploads and where they come from
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Upload:
    """One upload: a version of a results-<lab> package."""

    lab: str
    version: str
    sha12: str
    # YYYYMMDDTHHMMSSZ, so comparing the strings compares the times.
    timestamp: str
    # Where the source finds the files: a package id or a local folder.
    ref: Any = field(default=None, compare=False)


def parse_upload(package: str, version: str, ref: Any = None, now: Optional[datetime] = None) -> Upload:
    """Read the lab, commit and upload time from a package name and version.

    The time is taken on trust from the version string, so one in the future
    (more than MAX_FUTURE_SKEW ahead of `now`) is rejected. Otherwise it would
    count as the newest upload, and beat real ones, until someone deleted it.
    """
    if not package.startswith(PACKAGE_PREFIX) or package == PACKAGE_PREFIX:
        raise ValueError(f"package '{package}' isn't named {PACKAGE_PREFIX}<lab>")
    match = _VERSION_RE.match(version)
    if not match:
        raise ValueError(f"version '{version}' isn't <ocudu_sha12>-<YYYYMMDDTHHMMSSZ>")
    try:
        uploaded = datetime.strptime(match["timestamp"], _TIMESTAMP_FORMAT).replace(tzinfo=timezone.utc)
    except ValueError as exc:
        raise ValueError(f"version '{version}' has an invalid upload time") from exc
    if uploaded > (now or datetime.now(timezone.utc)) + MAX_FUTURE_SKEW:
        raise ValueError(f"version '{version}' has an upload time in the future")
    return Upload(package[len(PACKAGE_PREFIX) :], version, match["sha12"], match["timestamp"], ref)


def _iso(timestamp: str) -> str:
    """Turn YYYYMMDDTHHMMSSZ into an ISO 8601 UTC time."""
    return datetime.strptime(timestamp, _TIMESTAMP_FORMAT).replace(tzinfo=timezone.utc).isoformat()


class Source(Protocol):
    """Somewhere uploads can be listed and read from."""

    def list_uploads(self) -> list[tuple[str, str, Any]]:
        """Return (package, version, ref) for every upload."""

    def list_files(self, upload: Upload) -> list[str]:
        """Return the file names in an upload."""

    def read_file(self, upload: Upload, name: str) -> bytes:
        """Return one file's contents. Raises FetchError."""


class LocalSource:
    """Uploads stored on disk as <root>/results-<lab>/<version>/<file>."""

    def __init__(self, root: Path):
        self.root = root

    def list_uploads(self) -> list[tuple[str, str, Any]]:
        """Return (package, version, folder) for every upload folder."""
        if not self.root.is_dir():
            raise IngestError(f"results folder not found: {self.root}")
        uploads = []
        for package in sorted(p for p in self.root.iterdir() if p.is_dir()):
            for version in sorted(v for v in package.iterdir() if v.is_dir()):
                uploads.append((package.name, version.name, version))
        return uploads

    def list_files(self, upload: Upload) -> list[str]:
        """Return the names of the files in an upload folder."""
        return sorted(p.name for p in upload.ref.iterdir() if p.is_file())

    def read_file(self, upload: Upload, name: str) -> bytes:
        """Read one file from an upload folder."""
        try:
            return (Path(upload.ref) / name).read_bytes()
        except OSError as exc:
            raise FetchError(str(exc)) from exc


class RegistrySource:
    """Uploads in a GitLab project's Generic Package Registry."""

    def __init__(self, api_url: str, project_id: str, headers: dict[str, str], session: Any = None):
        self.api_url = api_url.rstrip("/")
        self.project_id = project_id
        self.headers = headers
        self.session = session if session is not None else requests.Session()

    def _get(self, url: str, params: Optional[dict[str, Any]] = None) -> Any:
        try:
            resp = self.session.get(url, headers=self.headers, params=params, timeout=_HTTP_TIMEOUT)
        except requests.RequestException as exc:
            raise FetchError(f"could not reach {url}: {exc}") from exc
        if resp.status_code != 200:
            raise FetchError(f"HTTP {resp.status_code} from {url}", resp.status_code)
        return resp

    def _paged(self, url: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        """Read every page of a GitLab list endpoint."""
        items: list[dict[str, Any]] = []
        page: Optional[str] = "1"
        while page:
            resp = self._get(url, {**params, "per_page": _PER_PAGE, "page": page})
            items.extend(resp.json())
            page = resp.headers.get("X-Next-Page") or None
        return items

    def list_uploads(self) -> list[tuple[str, str, Any]]:
        """Return (package, version, package id) for every results-* package."""
        url = f"{self.api_url}/projects/{self.project_id}/packages"
        try:
            # package_name is a partial match in GitLab, so filter on the prefix again below.
            packages = self._paged(url, {"package_type": "generic", "package_name": PACKAGE_PREFIX})
        except FetchError as exc:
            hint = (
                " Listing packages needs GITLAB_TOKEN; the CI job token isn't allowed to."
                if exc.status in (401, 403)
                else ""
            )
            raise IngestError(f"could not list packages: {exc}.{hint}") from exc
        return [
            (p["name"], p["version"], p["id"]) for p in packages if str(p.get("name", "")).startswith(PACKAGE_PREFIX)
        ]

    def list_files(self, upload: Upload) -> list[str]:
        """Return the file names in a package version."""
        url = f"{self.api_url}/projects/{self.project_id}/packages/{upload.ref}/package_files"
        newest: dict[str, int] = {}
        for item in self._paged(url, {}):
            name = item.get("file_name", "")
            # Uploading a file again adds another entry with the same name.
            # The download URL serves the newest, so only list each name once.
            if name and item.get("id", 0) >= newest.get(name, -1):
                newest[name] = item.get("id", 0)
        return sorted(newest)

    def read_file(self, upload: Upload, name: str) -> bytes:
        """Download one file from a package version."""
        url = (
            f"{self.api_url}/projects/{self.project_id}/packages/generic/"
            f"{PACKAGE_PREFIX}{upload.lab}/{upload.version}/{quote(name, safe='')}"
        )
        return bytes(self._get(url).content)


# ---------------------------------------------------------------------------
# Choosing what to download
# ---------------------------------------------------------------------------


def select_commits(uploads: list[Upload], releases: dict[str, str], recent: int) -> dict[str, list[str]]:
    """Return {sha12: [reasons]} for the commits the report should show.

    Uses only the package versions, so nothing has to be downloaded first.
    `releases` maps sha12 to release name. A lab's "latest" is its most recent
    upload, since the upload time is all the version tells us.
    """
    newest: dict[str, str] = {}
    latest_per_lab: dict[str, tuple[str, str]] = {}
    for upload in uploads:
        newest[upload.sha12] = max(newest.get(upload.sha12, ""), upload.timestamp)
        if upload.lab not in latest_per_lab or upload.timestamp > latest_per_lab[upload.lab][0]:
            latest_per_lab[upload.lab] = (upload.timestamp, upload.sha12)

    reasons: dict[str, list[str]] = defaultdict(list)
    for sha12, name in releases.items():
        if sha12 in newest:
            reasons[sha12].append(f"release:{name}")
    for lab, (_, sha12) in sorted(latest_per_lab.items()):
        reasons[sha12].append(f"latest:{lab}")
    for sha12 in sorted(newest, key=lambda s: newest[s], reverse=True)[: max(recent, 0)]:
        reasons[sha12].append("recent")
    return dict(reasons)


# ---------------------------------------------------------------------------
# Checking and keeping files
# ---------------------------------------------------------------------------


@dataclass
class KeptFile:
    """A result file that made it into the output."""

    upload: Upload
    name: str
    commit: str
    suites: list[str]
    data: bytes

    @property
    def output_name(self) -> str:
        """File name in the output folder; the upload time keeps names unique."""
        return f"{self.upload.timestamp}_{re.sub(r'[^A-Za-z0-9._-]', '_', Path(self.name).name)}"


@dataclass
class IngestResult:
    """Everything ingest produced."""

    snapshots: list[dict[str, Any]] = field(default_factory=list)
    errors: list[dict[str, Any]] = field(default_factory=list)
    files: list[KeptFile] = field(default_factory=list)


def _error(package: str, version: str, file: Optional[str], problems: list[str]) -> dict[str, Any]:
    return {"package": package, "version": version, "file": file, "errors": problems}


def _suite_elems(root: ET.Element) -> list[ET.Element]:
    return [root] if root.tag == "testsuite" else root.findall("testsuite")


def check_file(data: bytes, upload: Upload, schema: dict[str, Any], lab_ids: set[str]) -> tuple[str, list[str]]:
    """Validate one file against the contract and its upload. Returns (commit, problems)."""
    problems = validate_results.validate_bytes(data, schema, lab_ids, upload.lab)
    if problems:
        return "", problems
    doc, _ = validate_results.parse_results(data)
    commit = doc["testsuites"][0]["properties"]["ocudu_commit"]
    if not commit.startswith(upload.sha12):
        return "", [f"file tested {commit}, but the upload version says {upload.sha12}"]
    return commit, []


@dataclass
class _CheckedFile:
    name: str
    commit: str
    root: ET.Element
    data: bytes


def _read_upload(
    source: Source, upload: Upload, schema: dict[str, Any], lab_ids: set[str], errors: list[dict[str, Any]]
) -> list[_CheckedFile]:
    """Read and check every XML file in one upload. Files that fail go to `errors`."""
    package = PACKAGE_PREFIX + upload.lab
    try:
        names = [n for n in source.list_files(upload) if n.lower().endswith(".xml")]
    except FetchError as exc:
        errors.append(_error(package, upload.version, None, [str(exc)]))
        return []
    checked = []
    for name in names:
        try:
            data = source.read_file(upload, name)
        except FetchError as exc:
            errors.append(_error(package, upload.version, name, [str(exc)]))
            continue
        commit, problems = check_file(data, upload, schema, lab_ids)
        if problems:
            errors.append(_error(package, upload.version, name, problems))
            continue
        checked.append(_CheckedFile(name, commit, ET.fromstring(data), data))
    return checked


def _keep_newest(
    source: Source,
    group: list[Upload],
    schema: dict[str, Any],
    lab_ids: set[str],
    errors: list[dict[str, Any]],
) -> tuple[list[KeptFile], list[str]]:
    """Check one lab's uploads for one commit, newest first.

    A suite is identified by its <testsuite name> and its test cases. A suite
    from an older upload is dropped only if a newer upload already reported
    the same suite name and at least one of the same test cases. That way
    re-running one CI job replaces that job's results, and leaves other jobs
    whose suites share the name (e.g. "pytest") but run other tests alone.
    Several files in the same upload can share a suite name and are all kept.
    Returns (kept files, "version/file" of the files dropped as superseded).
    """
    kept: list[KeptFile] = []
    dropped: list[str] = []
    claimed: dict[str, set[str]] = defaultdict(set)
    for upload in sorted(group, key=lambda u: u.timestamp, reverse=True):
        checked_files = _read_upload(source, upload, schema, lab_ids, errors)
        for checked in checked_files:
            suites = _suite_elems(checked.root)
            fresh = [s for s in suites if not _superseded(s, claimed)]
            if not fresh:
                dropped.append(f"{upload.version}/{checked.name}")
                continue
            # If only some suites were superseded, keep the rest of the file.
            data = checked.data if len(fresh) == len(suites) else _only_suites(checked.root, fresh)
            kept.append(
                KeptFile(upload, checked.name, checked.commit, sorted({s.get("name", "") for s in fresh}), data)
            )
        # Claim only after the whole upload, so its own files never supersede each other.
        _claim(claimed, checked_files)
    return kept, dropped


def _claim(claimed: dict[str, set[str]], checked_files: list[_CheckedFile]) -> None:
    """Record the test cases an upload reports, by suite name."""
    for checked in checked_files:
        for suite in _suite_elems(checked.root):
            claimed[suite.get("name", "")] |= _case_keys(suite)


def _only_suites(root: ET.Element, suites: list[ET.Element]) -> bytes:
    """Serialise a results file that contains just the given suites."""
    out = ET.Element("testsuites", dict(root.attrib) if root.tag == "testsuites" else {})
    out.extend(suites)
    return bytes(ET.tostring(out, encoding="utf-8", xml_declaration=True))


def _case_keys(suite: ET.Element) -> set[str]:
    """Identify a suite's test cases as classname.name."""
    return {f"{tc.get('classname', '')}.{tc.get('name', '')}" for tc in suite.findall("testcase")}


def _superseded(suite: ET.Element, claimed: dict[str, set[str]]) -> bool:
    """True if a newer upload already reported one of this suite's test cases under the same suite name."""
    return bool(claimed.get(suite.get("name", ""), set()) & _case_keys(suite))


def _list_uploads(
    source: Source, lab_ids: set[str], errors: list[dict[str, Any]], now: Optional[datetime] = None
) -> list[Upload]:
    """Turn the source's listing into Uploads, skipping any that can't be used."""
    uploads = []
    for package, version, ref in source.list_uploads():
        try:
            upload = parse_upload(package, version, ref, now)
        except ValueError as exc:
            errors.append(_error(package, version, None, [str(exc)]))
            continue
        if upload.lab not in lab_ids:
            errors.append(
                _error(package, version, None, [f"unknown lab '{upload.lab}' (not listed in labs/labs.yaml)"])
            )
            continue
        uploads.append(upload)
    return uploads


def _lab_entry(sha12: str, lab: str, kept: list[KeptFile], dropped: list[str]) -> dict[str, Any]:
    return {
        "uploaded_at": _iso(max(f.upload.timestamp for f in kept)),
        "versions": sorted({f.upload.version for f in kept}),
        "files": [f"{sha12}/{lab}/{f.output_name}" for f in kept],
        "suites": sorted({s for f in kept for s in f.suites}),
        "superseded": dropped,
    }


def ingest(  # pylint: disable=too-many-locals
    source: Source,
    lab_ids: set[str],
    schema: dict[str, Any],
    releases: dict[str, str],
    recent: int = DEFAULT_RECENT,
    now: Optional[datetime] = None,
) -> IngestResult:
    """List, select, download, check and de-duplicate uploads. Nothing is written to disk.

    `now` is the time upload times are checked against; it defaults to the current time.
    """
    result = IngestResult()
    uploads = _list_uploads(source, lab_ids, result.errors, now)
    selected = select_commits(uploads, releases, recent)

    labs_by_commit: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    commits: dict[str, str] = {}
    for (sha12, lab), group in _group_selected(uploads, selected):
        kept, dropped = _keep_newest(source, group, schema, lab_ids, result.errors)
        if kept:
            result.files.extend(kept)
            commits[sha12] = kept[0].commit
            labs_by_commit[sha12][lab] = _lab_entry(sha12, lab, kept, dropped)

    result.snapshots = _snapshots(labs_by_commit, commits, selected, releases)
    return result


def _group_selected(
    uploads: list[Upload], selected: dict[str, list[str]]
) -> list[tuple[tuple[str, str], list[Upload]]]:
    """Group the uploads of the selected commits by (sha12, lab)."""
    groups: dict[tuple[str, str], list[Upload]] = defaultdict(list)
    for upload in uploads:
        if upload.sha12 in selected:
            groups[(upload.sha12, upload.lab)].append(upload)
    return sorted(groups.items())


def _snapshots(
    labs_by_commit: dict[str, dict[str, dict[str, Any]]],
    commits: dict[str, str],
    selected: dict[str, list[str]],
    releases: dict[str, str],
) -> list[dict[str, Any]]:
    """One entry per commit that kept any files, newest upload first."""
    snapshots = []
    for sha12, labs in labs_by_commit.items():
        snapshots.append(
            {
                "ocudu_commit": commits[sha12],
                "release": releases.get(sha12),
                "reasons": selected[sha12],
                "uploaded_at": max(entry["uploaded_at"] for entry in labs.values()),
                "labs": labs,
            }
        )
    return sorted(snapshots, key=lambda s: s["uploaded_at"], reverse=True)


def write_output(result: IngestResult, out: Path) -> None:
    """Write the kept files, snapshots.json and ingest_errors.json under `out`."""
    out.mkdir(parents=True, exist_ok=True)
    for kept in result.files:
        dest = out / kept.upload.sha12 / kept.upload.lab / kept.output_name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(kept.data)
    generated_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    snapshots = {"schema_version": 1, "generated_at": generated_at, "snapshots": result.snapshots}
    errors = {"schema_version": 1, "generated_at": generated_at, "errors": result.errors}
    (out / "snapshots.json").write_text(json.dumps(snapshots, indent=2) + "\n", encoding="utf-8")
    (out / "ingest_errors.json").write_text(json.dumps(errors, indent=2) + "\n", encoding="utf-8")


def load_releases(path: Path) -> dict[str, str]:
    """Return {sha12: release name} from releases.yaml."""
    data = validate_results.load_yaml(path) or {}
    return {r["ocudu_commit"][:12]: r["name"] for r in data.get("releases", []) if r.get("ocudu_commit")}


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _print_summary(result: IngestResult, out: Path) -> None:
    for snap in result.snapshots:
        label = f" ({snap['release']})" if snap["release"] else ""
        print(f"{snap['ocudu_commit'][:12]}{label}: {', '.join(sorted(snap['labs']))}")
    print(f"\n{len(result.snapshots)} commit(s), {len(result.files)} file(s) written to {out}")
    if result.errors:
        print(f"{len(result.errors)} upload(s) or file(s) skipped, see {out / 'ingest_errors.json'}")


def main(argv: Optional[list[str]] = None) -> int:
    """Entrypoint."""
    parser = argparse.ArgumentParser(description="Collect lab results for the report.")
    where = parser.add_mutually_exclusive_group(required=True)
    where.add_argument("--project-id", help="GitLab project whose package registry holds the results")
    where.add_argument("--from-dir", type=Path, help="Local folder laid out as results-<lab>/<version>/*.xml")
    parser.add_argument("-o", "--output", type=Path, required=True, help="Folder to write to (must be new or empty)")
    parser.add_argument("--gitlab-url", default="https://gitlab.com", help="GitLab URL (default: https://gitlab.com)")
    parser.add_argument("--token", default="", help="API token (default: GITLAB_TOKEN, then CI_JOB_TOKEN)")
    parser.add_argument("--token-type", choices=["private", "job"], default="private", help="How to send the token")
    parser.add_argument(
        "--recent",
        type=int,
        default=DEFAULT_RECENT,
        help=f"How many recent commits to show (default: {DEFAULT_RECENT})",
    )
    parser.add_argument("--labs", type=Path, default=validate_results.DEFAULT_LABS_FILE, help="Labs registry")
    parser.add_argument("--releases", type=Path, default=DEFAULT_RELEASES_FILE, help="Pinned releases")
    parser.add_argument("--schema", type=Path, default=validate_results.DEFAULT_SCHEMA_FILE, help="Results schema")
    args = parser.parse_args(argv)

    if args.output.exists() and any(args.output.iterdir()):
        parser.error(f"output folder isn't empty: {args.output}")

    try:
        lab_ids = validate_results.load_lab_ids(args.labs)
        schema = validate_results.load_yaml(args.schema)
        releases = load_releases(args.releases)
    except (OSError, KeyError, TypeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    source: Source
    if args.from_dir:
        source = LocalSource(args.from_dir)
    else:
        token = args.token or os.environ.get("GITLAB_TOKEN") or os.environ.get("CI_JOB_TOKEN") or ""
        if not token:
            parser.error("no token: use --token, GITLAB_TOKEN or CI_JOB_TOKEN")
        header = "JOB-TOKEN" if args.token_type == "job" else "PRIVATE-TOKEN"
        source = RegistrySource(f"{args.gitlab_url.rstrip('/')}/api/v4", args.project_id, {header: token})

    try:
        result = ingest(source, lab_ids, schema, releases, args.recent)
    except IngestError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    write_output(result, args.output)
    _print_summary(result, args.output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
