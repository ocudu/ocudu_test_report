#!/usr/bin/env python3

# SPDX-FileCopyrightText: Copyright (C) 2021-2026 Software Radio Systems Limited
# SPDX-FileCopyrightText: Copyright (C) 2026 OCUDU contributors
# SPDX-License-Identifier: BSD-3-Clause-Open-MPI

"""
XUnit HTML reporter — aggregates multiple XUnit XML files into a single HTML report.

Usage:
    python xunit_report.py --dir FOLDER -o ./report/
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Optional, Union

try:
    import yaml
except ImportError:
    print("ERROR: PyYAML is required. Install with: pip install pyyaml", file=sys.stderr)
    sys.exit(2)

try:
    from ansi2html import Ansi2HTMLConverter
except ImportError:
    print("ERROR: ansi2html is required. Install with: pip install ansi2html", file=sys.stderr)
    sys.exit(2)


_ANSI_CONVERTER = Ansi2HTMLConverter(inline=True, escaped=False)
# Separate converter for content injected into the DOM via innerHTML: escaped=True
# HTML-escapes the log text so a log line cannot inject markup, while still
# emitting the colour spans.
_ANSI_CONVERTER_ESCAPED = Ansi2HTMLConverter(inline=True, escaped=True)
CAPTURE_HEADER_RE = re.compile(r"^-+\s+Captured \w+\s+-+$", re.MULTILINE)
_NATURAL_CHUNK_RE = re.compile(r"(\d+)")


def _natural_key(text: str) -> list:
    """Split into alternating text/number chunks so e.g. '9.3.1' sorts between '9.3' and '10.4.2'."""
    return [int(chunk) if chunk.isdigit() else chunk.lower() for chunk in _NATURAL_CHUNK_RE.split(text)]


_DEFAULT_PREVIEW_LINES = 20

# Lab recorded for suites whose XML has no "lab" property (files from before labs existed).
DEFAULT_LAB = "ocudu-ci"


def _truncate_log(text: str, max_lines: int = _DEFAULT_PREVIEW_LINES) -> tuple[str, str, bool]:
    """Split log text into a preview and remainder.

    Returns:
        (preview, remainder, was_truncated) — if the text has fewer than
        *max_lines* lines, remainder is empty and was_truncated is False.
    """
    lines = text.split("\n")
    if len(lines) <= max_lines:
        return text, "", False
    preview = "\n".join(lines[:max_lines])
    remainder = "\n".join(lines[max_lines:])
    return preview, remainder, True


_SAFE_FILENAME_RE = re.compile(r"[^a-zA-Z0-9_\-.]")


def _safe_filename(suite: str, classname: str, name: str, suffix: str = ".txt") -> str:
    """Generate a filesystem-safe filename from a test case's suite, classname, and name.

    Format: ``<slug>_<hash><suffix>`` where slug is up to 80 characters of the
    slugified suite.classname.name and hash is 8 hex characters for collision
    avoidance. The suite name is included so that tests sharing the same
    ``classname.name`` in different suites do not collide on the same file.
    """
    parts = [p for p in (suite, f"{classname}.{name}" if classname else name) if p]
    raw = ".".join(parts)
    slug = _SAFE_FILENAME_RE.sub("_", raw)[:80].rstrip("_")
    short_hash = hashlib.sha256(raw.encode()).hexdigest()[:8]
    return f"{slug}_{short_hash}{suffix}"


def _anchor_id(classname: str, name: str, lab: str = "") -> str:
    """Generate a stable HTML anchor id for a test case.

    Keyed on the composite ``classname.name`` (the same key the comparison
    engine uses), so a comparison surface can deep-link to a test case with
    ``report.html#tc-<id>`` by computing this from the key alone. Prefixed with
    ``tc-`` to guarantee a valid id token and avoid clashing with other anchors.

    A commit page can show the same test from several labs, so any lab other
    than the default (``DEFAULT_LAB``, or none) is part of the key; otherwise two
    rows would share an id. The default lab's anchors are unchanged, so links
    made before labs existed keep working.
    """
    key = f"{classname}.{name}" if classname else name
    if lab and lab != DEFAULT_LAB:
        key = f"{lab}/{key}"
    return "tc-" + hashlib.sha256(key.encode()).hexdigest()[:12]


class Status(Enum):
    """Test result status."""

    PASSED = "passed"
    FAILED = "failed"
    ERROR = "error"
    SKIPPED = "skipped"


_TC_STATUS_SORT = {Status.SKIPPED: 0, Status.FAILED: 1, Status.ERROR: 1, Status.PASSED: 2}
_STATUS_ICONS = {"passed": "✓", "failed": "✗", "partial": "!", "skipped": "⊘", "untested": "—"}

_MS_ACTIONS = (
    '<div class="ms-actions">'
    '<button type="button" class="ms-action-btn" data-action="all">All</button>'
    '<button type="button" class="ms-action-btn" data-action="none">None</button>'
    "</div>"
)

_STATUS_VALUES = [
    ("failed", "Failed"),
    ("partial", "Partial"),
    ("passed", "Passed"),
    ("skipped", "Skipped"),
    ("untested", "Untested"),
]
_TC_STATUS_VALUES = [("failed", "Failed"), ("passed", "Passed"), ("skipped", "Skipped")]


def _status_checkboxes(defaults: Optional[frozenset[str]] = None, values=None) -> str:
    vals = values if values is not None else _STATUS_VALUES
    return _MS_ACTIONS + "".join(
        f'<label class="ms-item"><input type="checkbox" value="{val}"'
        f'{" checked" if defaults is None or val in defaults else ""}>'
        f"<span>{label}</span></label>"
        for val, label in vals
    )


_GITLAB_LOGO = "https://about.gitlab.com/images/press/gitlab-logo-500-rgb.svg"
_SCRIPTS_DIR = Path(__file__).parent


def _read_asset(name: str) -> str:
    return (_SCRIPTS_DIR / name).read_text(encoding="utf-8")


def _stat_html(label: str, modifier: str = "", id_prefix: str = "") -> str:
    sid = modifier or "total"
    return (
        f'<div class="stat">'
        f'<div class="stat-value {modifier}" id="stat-{id_prefix}{sid}">0</div>'
        f'<div class="stat-label">{label}</div>'
        f"</div>"
    )


def _stat_group_html(label: str, id_prefix: str) -> str:
    stats = (
        f'{_stat_html("Total", "", id_prefix)}'
        f'{_stat_html("Failed", "failed", id_prefix)}'
        f'{_stat_html("Passed", "passed", id_prefix)}'
        f'{_stat_html("Skipped", "skipped", id_prefix)}'
    )
    return (
        f'<div class="stat-group"><div class="stat-group-label">{label}</div><div class="stat-row">{stats}</div></div>'
    )


def _strip_headers(text: str) -> str:
    """Strip pytest capture headers and normalise escape sequences.

    Returns cleaned text with raw ANSI codes still intact (not converted
    to HTML). The ansi2html conversion is deferred to render time so both
    the inline preview and the sidecar file get styled HTML from the same
    source text.
    """
    text = CAPTURE_HEADER_RE.sub("", text)
    text = text.replace("#x1B", "\x1b")  # pytest XML writer drops the & from &#x1B;
    return text.strip()


def _ansi_to_html(text: str) -> str:
    """Convert ANSI escape codes in *text* to inline-styled HTML spans."""
    result: str = _ANSI_CONVERTER.convert(text, full=False)
    return result


def _ansi_to_html_escaped(text: str) -> str:
    """Convert ANSI codes to HTML spans, HTML-escaping the log text.

    Used for sidecar log content, which the browser injects via innerHTML.
    Escaping means a log line cannot inject markup while colours still render.
    """
    result: str = _ANSI_CONVERTER_ESCAPED.convert(text, full=False)
    return result


@dataclass
class TestCase:
    """Holds data for a single test case parsed from an XUnit XML file."""

    # pylint: disable=too-many-instance-attributes
    name: str
    classname: str
    duration: float
    status: Status
    message: str = ""
    system_out: str = ""
    system_err: str = ""
    labels: list[str] = field(default_factory=list)
    url: str = ""
    timestamp: str = ""
    properties: dict[str, str] = field(default_factory=dict)
    suite_name: str = ""
    lab: str = ""  # lab that produced this result (copied from its suite); empty for legacy files


@dataclass
class Suite:
    """Collection of test cases belonging to one named suite."""

    name: str
    testcases: list = field(default_factory=list)
    url: str = ""
    kind: str = ""  # inner <testsuite name="..."> value (e.g. "TIFG", "WG11") — identifies the test plan
    lab: str = ""  # lab that produced the results (suite-level "lab" property); empty for legacy files
    ocudu_commit: str = ""  # main ocudu repo commit the suite tested against (from suite-level properties)
    test_commit: str = ""  # tests/framework repo commit (infra_srs, matlab, etc.); best-effort, may be empty

    @property
    def total(self) -> int:
        """Total number of test cases."""
        return len(self.testcases)

    @property
    def passed(self) -> int:
        """Number of passing test cases."""
        return sum(1 for t in self.testcases if t.status == Status.PASSED)

    @property
    def failed(self) -> int:
        """Number of failed or errored test cases."""
        return sum(1 for t in self.testcases if t.status in (Status.FAILED, Status.ERROR))

    @property
    def skipped(self) -> int:
        """Number of skipped test cases."""
        return sum(1 for t in self.testcases if t.status == Status.SKIPPED)

    @property
    def duration(self) -> float:
        """Total duration in seconds."""
        return float(sum(t.duration for t in self.testcases))


def _build_run_metadata(
    suites: list[Suite],
    *,
    pipeline_id: str = "",
    commit_sha: str = "",
    label: str = "",
) -> dict:
    """Build a metadata dictionary summarising a test run.

    The returned dict is JSON-serialisable and intended to be written as
    ``run_metadata.json`` alongside the HTML report.
    """
    suite_summaries = []
    for s in suites:
        suite_summaries.append(
            {
                "name": s.name,
                "total": s.total,
                "passed": s.passed,
                "failed": s.failed,
                "skipped": s.skipped,
                "duration_s": round(s.duration, 2),
                "ocudu_commit": s.ocudu_commit,
                "test_commit": s.test_commit,
            }
        )

    total_tests = sum(s.total for s in suites)
    total_passed = sum(s.passed for s in suites)
    total_failed = sum(s.failed for s in suites)
    total_skipped = sum(s.skipped for s in suites)
    total_duration = round(sum(s.duration for s in suites), 2)

    return {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "pipeline_id": pipeline_id,
        "commit_sha": commit_sha,
        "label": label,
        "suites": suite_summaries,
        "totals": {
            "suites": len(suites),
            "tests": total_tests,
            "passed": total_passed,
            "failed": total_failed,
            "skipped": total_skipped,
            "duration_s": total_duration,
        },
    }


def _build_results_json(
    suites: list[Suite],
    *,
    pipeline_id: str = "",
    commit_sha: str = "",
) -> dict:
    """Build a per-test-case results dictionary for the comparison engine.

    Unlike ``_build_run_metadata`` which only stores aggregate counts, this
    function emits every test case with its composite key, status, duration,
    and labels.  The output is consumed by the diff engine to compare two runs.

    Keys are ``lab/suite/classname.name`` so the same test run by two labs, or
    in two suites, stays distinct. Suites without a lab (older XML files) are
    recorded under ``DEFAULT_LAB``.
    """
    suite_results = []
    for s in suites:
        lab = s.lab or DEFAULT_LAB
        tests = []
        for tc in s.testcases:
            name = f"{tc.classname}.{tc.name}" if tc.classname else tc.name
            tests.append(
                {
                    "key": f"{lab}/{s.name}/{name}",
                    "anchor": _anchor_id(tc.classname, tc.name, _lab_of(tc)),  # the same lab the page's id uses
                    "status": tc.status.value,
                    "duration_s": round(tc.duration, 3),
                    "labels": tc.labels,
                }
            )
        suite_results.append({"name": s.name, "lab": lab, "ocudu_commit": s.ocudu_commit, "tests": tests})

    return {
        "schema_version": 2,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "pipeline_id": pipeline_id,
        "commit_sha": commit_sha,
        "suites": suite_results,
    }


# pylint: disable=too-many-locals
def _parse_testcase(elem) -> TestCase:
    name = elem.get("name", "")
    classname = elem.get("classname", "")
    duration = float(elem.get("time", 0) or 0)
    timestamp = elem.get("timestamp", "")

    failure = elem.find("failure")
    error = elem.find("error")
    skipped = elem.find("skipped")

    if failure is not None:
        status = Status.FAILED
        message = failure.get("message", "") or (failure.text or "")
    elif error is not None:
        status = Status.ERROR
        message = error.get("message", "") or (error.text or "")
    elif skipped is not None:
        status = Status.SKIPPED
        message = skipped.get("message", "") or (skipped.text or "")
    else:
        status = Status.PASSED
        message = ""

    system_out = _strip_headers(elem.findtext("system-out", ""))
    system_err = _strip_headers(elem.findtext("system-err", ""))

    labels: list[str] = []
    properties: dict[str, str] = {}
    props_elem = elem.find("properties")
    if props_elem is not None:
        for prop in props_elem.findall("property"):
            prop_name = prop.get("name", "")
            prop_value = prop.get("value", "")
            if prop_name in ("cmake_labels", "markers", "requirements"):
                labels.extend(v.strip() for v in prop_value.split(";") if v.strip())
            elif prop_name:
                properties[prop_name] = prop_value

    tc = TestCase(name, classname, duration, status, message, system_out, system_err, labels)
    tc.timestamp = timestamp
    tc.properties = properties
    return tc


def parse_xml(name: str, path: Path) -> Suite:
    """Parse a single XUnit XML file and return a Suite."""
    tree = ET.parse(path)
    root = tree.getroot()
    suite = Suite(name=name)

    if root.tag == "testsuites":
        testsuite_elems = root.findall("testsuite")
        elems = [tc for ts in testsuite_elems for tc in ts.findall("testcase")]
        suite.kind = testsuite_elems[0].get("name", "") if testsuite_elems else ""
        props_source = testsuite_elems[0] if testsuite_elems else None
    elif root.tag == "testsuite":
        elems = root.findall("testcase")
        suite.kind = root.get("name", "")
        props_source = root
    else:
        elems = root.findall(".//testcase")
        props_source = None

    suite.ocudu_commit, suite.test_commit = _parse_suite_commits(props_source)
    suite.lab = _parse_suite_property(props_source, "lab")

    for elem in elems:
        tc = _parse_testcase(elem)
        tc.suite_name = name
        tc.lab = suite.lab
        suite.testcases.append(tc)
    suite.testcases.sort(key=lambda tc: f"{tc.classname}.{tc.name}")
    return suite


def _dedupe_testcases(testcases: list) -> list:
    """Collapse same-named testcases to their last occurrence, which carries the real outcome.

    A test framework's own reruns (e.g. pytest-rerunfailures emitting one <testcase> per
    attempt, since pytest's junitxml plugin doesn't recognize its "rerun" outcome) and whole-job
    CI retries (multiple XML artifacts for the same suite) both produce duplicate <testcase>
    entries for the same test. In both cases the last one seen reflects what actually happened.
    """
    by_name: dict[str, TestCase] = {}
    for tc in testcases:
        by_name[f"{tc.classname}.{tc.name}"] = tc
    return list(by_name.values())


def _parse_suite_commits(testsuite_elem) -> tuple[str, str]:
    """Read the suite-level ocudu_commit and test_commit from <properties>.

    These properties sit on the <testsuite> element's own <properties> block
    (not on individual <testcase> elements). ``ocudu_commit`` is the main ocudu
    repo commit the suite ran against; ``test_commit`` is the tests/framework
    repo commit. Both are best-effort: not every source repo emits them yet, so
    a missing property or missing element simply yields an empty string.
    """
    if testsuite_elem is None:
        return "", ""
    props_elem = testsuite_elem.find("properties")
    if props_elem is None:
        return "", ""
    ocudu_commit = ""
    test_commit = ""
    for prop in props_elem.findall("property"):
        if prop.get("name") == "ocudu_commit":
            ocudu_commit = prop.get("value", "")
        elif prop.get("name") == "test_commit":
            test_commit = prop.get("value", "")
    return ocudu_commit, test_commit


def _parse_suite_property(testsuite_elem, name: str) -> str:
    """Return one suite-level <property> value, or "" if it is not there."""
    if testsuite_elem is None:
        return ""
    props_elem = testsuite_elem.find("properties")
    if props_elem is None:
        return ""
    for prop in props_elem.findall("property"):
        if prop.get("name") == name:
            return str(prop.get("value", ""))
    return ""


def _fmt_duration(seconds: float) -> str:
    if seconds < 60:
        return f"{seconds:.2f}s"
    m, s = divmod(seconds, 60)
    if m < 60:
        return f"{int(m)}m {s:.1f}s"
    h, m = divmod(m, 60)
    if h < 24:
        return f"{int(h)}h {int(m)}m"
    d, h = divmod(h, 24)
    return f"{int(d)}d {int(h)}h"


def _status_badge(status: Union[Status, str]) -> str:
    key = status.value if isinstance(status, Status) else status
    return f'<span class="badge {key}">{_STATUS_ICONS.get(key, "?")} {key}</span>'


def _gitlab_link(url: str, title: str = "GitLab") -> str:
    if not url:
        return ""
    return (
        f'<a class="tc-gitlab-link" href="{html.escape(url)}" target="_blank"'
        f' title="{html.escape(title)}" onclick="event.stopPropagation()">'
        f'<img src="{_GITLAB_LOGO}" alt="GitLab" height="20"></a>'
    )


# pylint: disable=too-many-locals
def _render_external_log(
    text: str, suite: str, classname: str, name: str, kind: str, css_class: str, log_dir: Path
) -> str:
    """Write full log to a sidecar file and return HTML with preview + link.

    *text* is the raw log content (ANSI codes intact). The sidecar file stores
    the log pre-rendered to HTML (ANSI converted to colour spans, log text
    HTML-escaped) so the browser can inject it via innerHTML and show the same
    colours as the inline preview. The inline preview is converted the same way.

    *kind* is "out" or "err" — appended to the filename to distinguish
    system-out from system-err for the same test case.
    """
    filename = _safe_filename(suite, classname, name, suffix=f"_{kind}.html")
    log_path = log_dir / filename

    line_count = text.count("\n") + 1
    preview, _remainder, was_truncated = _truncate_log(text)
    result = f'<pre class="{css_class}">{_ansi_to_html(preview)}</pre>'
    if was_truncated:
        log_path.write_text(_ansi_to_html_escaped(text), encoding="utf-8")
        rel_href = f"logs/{filename}"
        result += (
            f'<a class="log-link" href="{html.escape(rel_href)}"'
            f' target="_blank">View full log ({line_count} lines)</a>'
        )
    return result


def _lab_of(item: Union[Suite, TestCase]) -> str:
    """The lab a suite or test came from; results from before labs existed count as the default lab."""
    return item.lab or DEFAULT_LAB


def _lab_dropdown(labs: list[str]) -> str:
    """The Lab filter, or nothing when there is only one lab to choose from."""
    if len(labs) < 2:
        return ""
    return (
        '<div class="ms-wrap" id="ms-lab">'
        '<button type="button" class="ms-btn">Lab: <span class="ms-label">All</span></button>'
        f'<div class="ms-panel" hidden>{_MS_ACTIONS}'
        + "".join(
            f'<label class="ms-item"><input type="checkbox" value="{html.escape(lab, quote=True)}" checked>'
            f"<span>{html.escape(lab)}</span></label>"
            for lab in labs
        )
        + "</div></div>"
    )


def _lab_status_chips(testcases: list[TestCase]) -> str:
    """One small status chip per lab that ran any of these tests, so a failing lab isn't hidden by a passing one."""
    counts: dict[str, Counter[str]] = defaultdict(Counter)
    for tc in testcases:
        outcome = "passed" if tc.status == Status.PASSED else "skipped" if tc.status == Status.SKIPPED else "failed"
        counts[_lab_of(tc)][outcome] += 1
    chips = []
    for lab in sorted(counts):
        n = counts[lab]
        state = _feature_status(
            n["failed"], n["passed"], n["skipped"]
        )  # same rule as the feature row and lab_filter.js
        name = html.escape(lab)
        chips.append(
            f'<span class="lab-status {state}" data-lab="{html.escape(lab, quote=True)}"'
            f' title="{name}: {n["passed"]} passed, {n["failed"]} failed, {n["skipped"]} skipped">'
            f"{_STATUS_ICONS[state]} {name}</span>"
        )
    return "".join(chips)


# pylint: disable=too-many-locals
def _render_testcase(
    tc: TestCase, idx: int, log_mode: str = "inline", log_dir: Path | None = None, show_lab: bool = False
) -> str:
    parity = "even" if idx % 2 == 0 else "odd"
    display_status = Status.FAILED if tc.status == Status.ERROR else tc.status
    anchor = _anchor_id(tc.classname, tc.name, tc.lab)
    lab = html.escape(_lab_of(tc), quote=True)
    lab_chip = f'<span class="lab-chip">{html.escape(_lab_of(tc))}</span>' if show_lab else ""

    classname_html = f' <span class="tc-classname">— {html.escape(tc.classname)}</span>' if tc.classname else ""
    header = (
        f"{_status_badge(display_status)}"
        f"{lab_chip}"
        f'<span class="tc-name"><b>{html.escape(tc.name)}</b>{classname_html}</span>'
        f"{_gitlab_link(tc.url, 'GitLab pipeline')}"
        f'<span class="tc-duration">{_fmt_duration(tc.duration)}</span>'
    )

    labels_html = ""
    if tc.labels:
        chips = "".join(f'<span class="label-chip">{html.escape(lbl)}</span>' for lbl in tc.labels)
        labels_html = f'<div class="labels"><span class="labels-title">Labels:</span>{chips}</div>'

    meta_html = ""
    if tc.timestamp or tc.properties:
        rows = ""
        if tc.timestamp:
            rows += f"<tr><th>Timestamp</th><td>{html.escape(tc.timestamp)}</td></tr>"
        for prop_name, prop_value in tc.properties.items():
            rows += f"<tr><th>{html.escape(prop_name)}</th><td>{html.escape(prop_value)}</td></tr>"
        meta_html = f'<table class="tc-props">{rows}</table>'

    msg_html = ""
    if tc.message:
        msg_html = f'<pre class="msg-failure">{html.escape(tc.message.strip())}</pre>'

    out_html = ""
    if tc.system_out.strip():
        if log_mode == "external" and log_dir is not None:
            out_html = _render_external_log(
                tc.system_out.strip(), tc.suite_name, tc.classname, tc.name, "out", "system-out", log_dir
            )
        elif log_mode == "preview":
            preview, remainder, was_truncated = _truncate_log(tc.system_out.strip())
            out_html = f'<pre class="system-out">{_ansi_to_html(preview)}</pre>'
            if was_truncated:
                out_html += (
                    f'<details class="log-remainder">'
                    f"<summary>Show full log</summary>"
                    f'<pre class="system-out">{_ansi_to_html(remainder)}</pre>'
                    f"</details>"
                )
        else:
            out_html = f'<pre class="system-out">{_ansi_to_html(tc.system_out.strip())}</pre>'

    err_html = ""
    if tc.system_err.strip():
        if log_mode == "external" and log_dir is not None:
            err_html = _render_external_log(
                tc.system_err.strip(), tc.suite_name, tc.classname, tc.name, "err", "system-err", log_dir
            )
        elif log_mode == "preview":
            preview, remainder, was_truncated = _truncate_log(tc.system_err.strip())
            err_html = f'<pre class="system-err">{_ansi_to_html(preview)}</pre>'
            if was_truncated:
                err_html += (
                    f'<details class="log-remainder">'
                    f"<summary>Show full error log</summary>"
                    f'<pre class="system-err">{_ansi_to_html(remainder)}</pre>'
                    f"</details>"
                )
        else:
            err_html = f'<pre class="system-err">{_ansi_to_html(tc.system_err.strip())}</pre>'

    detail_body = labels_html + meta_html + msg_html + out_html + err_html

    if detail_body:
        return (
            f'<details id="{anchor}" class="tc-detail {parity}" data-status="{display_status.value}" data-lab="{lab}">'
            f'<summary class="tc-row {parity}">{header}</summary>'
            f'<div class="tc-detail-body">{detail_body}</div>'
            f"</details>"
        )

    return (
        f'<div id="{anchor}" class="tc-row {parity}" data-status="{display_status.value}" data-lab="{lab}">'
        f"{header}</div>"
    )


@dataclass
class FeatureDef:
    """A feature entry parsed from features.yaml."""

    description: str
    labels: set = field(default_factory=set)
    release: str = ""
    type: str = ""
    scope: str = ""


@dataclass
class FeatureGroup:
    """A feature with its matched test cases grouped by suite."""

    description: str
    suites: dict = field(default_factory=dict)  # {suite_name: (url, [TestCase])}


@dataclass
class FilterDefaults:
    """Pre-selected filter values for the HTML report dropdowns."""

    statuses: Optional[list[str]] = None
    scopes: Optional[list[str]] = None
    types: Optional[list[str]] = None
    releases: Optional[list[str]] = None


def _parse_features(raw: dict) -> dict[str, FeatureDef]:
    """Parse features YAML.

    Keys may use 'name|alias1|alias2' syntax: the first token is the display name,
    all tokens (including the first) are valid matching labels.
    Returns {display_name: FeatureDef}.
    """
    result: dict[str, FeatureDef] = {}
    for item in raw["features"]:
        key = item["id"]
        description = item["description"]
        parts = [p.strip() for p in str(key).split("|")]
        result[parts[0]] = FeatureDef(
            description=description or "",
            labels=set(parts),
            release=item.get("release", ""),
            type=item.get("type", ""),
            scope=item.get("scope", ""),
        )
    return result


def _load_feature_map(yaml_path: Path) -> dict[str, list[str]]:
    """Return {test_id: [feature_ids]} from a test-plan YAML (tifg.yaml, wg11.yaml, ...)."""
    with yaml_path.open(encoding="utf-8") as f:
        data = yaml.safe_load(f)
    result: dict[str, list[str]] = {}
    for test in data.get("tests", []):
        tid = str(test.get("test_id", ""))
        feature_ids: list[str] = test.get("ocudu_features") or []
        if tid and feature_ids:
            result[tid] = feature_ids
    return result


def _apply_feature_labels(suites: list, feature_map: dict[str, list[str]]) -> None:
    """Inject feature labels derived from a test-plan YAML into matching test cases.

    Test cases whose name matches a test_id in feature_map receive the corresponding
    ocudu_features as labels, making them visible in the feature overview.
    """
    for suite in suites:
        for tc in suite.testcases:
            feature_ids = feature_map.get(tc.name)
            if feature_ids:
                existing = set(tc.labels)
                tc.labels.extend(fid for fid in feature_ids if fid not in existing)


_THIRD_PARTY_TEST_PLANS = {
    "TIFG": Path(__file__).parent.parent / "testplans" / "tifg.yaml",
    "WG11": Path(__file__).parent.parent / "testplans" / "wg11.yaml",
}


def _test_plan_for_suite(suite: Suite, *, ci_fallback: bool = True) -> Path | None:
    """Pick the test plan YAML used to label a suite's tests with feature IDs.

    The inner <testsuite name="..."> (``suite.kind``) names the plan when it is
    one we know (TIFG, WG11). OCUDU CI suites are the exception: their inner
    name is the test area (e.g. "mobility", "paging"), and all of them are TIFG
    tests, so a CI suite with an unknown kind falls back to TIFG. A suite from
    any other lab with an unknown kind gets no plan rather than a guessed one.
    ``ci_fallback=False`` turns the fallback off (used for the legacy
    third-party folder, whose XML files have no lab yet).
    """
    plan = _THIRD_PARTY_TEST_PLANS.get(suite.kind.upper())
    if plan is None and ci_fallback and (suite.lab or DEFAULT_LAB) == DEFAULT_LAB:
        plan = _THIRD_PARTY_TEST_PLANS["TIFG"]
    return plan if plan is not None and plan.exists() else None


def _label_suites_by_plan(suites: list, *, ci_fallback: bool = True) -> None:
    """Label every suite's tests with the feature IDs of the plan that suite belongs to."""
    feature_maps: dict[Path, dict[str, list[str]]] = {}
    for suite in suites:
        plan = _test_plan_for_suite(suite, ci_fallback=ci_fallback)
        if plan is None:
            continue
        if plan not in feature_maps:
            feature_maps[plan] = _load_feature_map(plan)
        _apply_feature_labels([suite], feature_maps[plan])


def _group_by_features(suites: list, features: dict[str, FeatureDef]) -> dict[str, FeatureGroup]:
    """Return {display_name: FeatureGroup}.

    All defined features are always included (untested ones show with zero counts).
    Tests with no matching feature label are silently dropped.
    """
    alias_map = {alias: name for name, fd in features.items() for alias in fd.labels}
    grouped: dict[str, FeatureGroup] = {name: FeatureGroup(description=fd.description) for name, fd in features.items()}

    for suite in suites:
        for tc in suite.testcases:
            matched = list(dict.fromkeys(alias_map[lbl] for lbl in tc.labels if lbl in alias_map))
            for fid in matched:
                if suite.name not in grouped[fid].suites:
                    grouped[fid].suites[suite.name] = (suite.url, [])
                grouped[fid].suites[suite.name][1].append(tc)

    return grouped


def _header_subtitle(link: str, duration: float) -> str:
    duration_html = f"⏱ {_fmt_duration(duration)}" if duration else ""
    if not link:
        return duration_html
    link_label = link.split("?")[0].rstrip("/").rsplit("/", 1)[-1] or link
    link_html = f"<a class='header-link' href='{html.escape(link)}'>{html.escape(link_label)}</a>"
    sep = " · " if duration_html else ""
    return f"{link_html}{sep}{duration_html}"


def _feature_status(failed: int, passed: int, skipped: int = 0) -> str:
    total = failed + passed
    if total == 0:
        return "skipped" if skipped else "untested"
    if failed == 0:
        return "passed"
    if failed / total > 0.5:
        return "failed"
    return "partial"


def _report_header(title: str, link: str, duration: float, stats_html: str) -> str:
    return (
        '<div class="report-header">'
        '<div class="header-logo"></div>'
        f'<div class="header-title"><h1>{title}</h1>'
        f"<div>{_header_subtitle(link, duration)}</div>"
        "</div>"
        f'<div class="stat-groups">{stats_html}</div>'
        "</div>"
    )


def _html_doc(title: str, favicon: str, preamble: str, body: str, js_name: str) -> str:
    favicon_tag = f"<link rel='icon' href='{html.escape(favicon)}'>" if favicon else ""
    css = _read_asset("style.css")
    js = _read_asset("lab_filter.js") + "\n" + _read_asset(js_name)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
{favicon_tag}
<style>
{css}
</style>
</head>
<body>
{preamble}
{body}
<script>{js}</script>
</body>
</html>"""


def render_html(
    suites: list,
    features: Optional[dict] = None,
    favicon: str = "",
    link: str = "",
    defaults: Optional[FilterDefaults] = None,
    log_mode: str = "inline",
    log_dir: Path | None = None,
    title: str = "Results",
) -> str:
    """Render the full HTML report from a list of Suite objects. `title` is inserted as-is (escape it first)."""
    # pylint: disable=too-many-locals
    duration_total = sum(s.duration for s in suites)
    default_statuses = frozenset(defaults.statuses) if defaults and defaults.statuses else None
    default_scopes = frozenset(defaults.scopes) if defaults and defaults.scopes else None
    default_types = frozenset(defaults.types) if defaults and defaults.types else None
    default_releases = frozenset(defaults.releases) if defaults and defaults.releases else None
    labs = sorted({_lab_of(s) for s in suites})
    many_labs = len(labs) > 1
    if features:
        grouped = _group_by_features(suites, features)

        all_releases = sorted({features[fid].release for fid in grouped if fid in features and features[fid].release})
        release_checkboxes = _MS_ACTIONS + "".join(
            f'<label class="ms-item"><input type="checkbox" value="{html.escape(r, quote=True)}"'
            f'{" checked" if default_releases is None or r in default_releases else ""}>'
            f"<span>{html.escape(r)}</span></label>"
            for r in all_releases
        )

        all_types = sorted({features[fid].type for fid in grouped if fid in features and features[fid].type})
        type_checkboxes = _MS_ACTIONS + "".join(
            f'<label class="ms-item"><input type="checkbox" value="{html.escape(t, quote=True)}"'
            f'{" checked" if default_types is None or t in default_types else ""}>'
            f"<span>{html.escape(t)}</span></label>"
            for t in all_types
        )

        all_scopes = sorted({features[fid].scope for fid in grouped if fid in features and features[fid].scope})
        scope_checkboxes = _MS_ACTIONS + "".join(
            f'<label class="ms-item"><input type="checkbox" value="{html.escape(s, quote=True)}"'
            f'{" checked" if default_scopes is None or s in default_scopes else ""}>'
            f"<span>{html.escape(s)}</span></label>"
            for s in all_scopes
        )

        rows_parts = []
        for i, (fid, fg) in enumerate(grouped.items()):
            all_tcs = [tc for _, tcs in fg.suites.values() for tc in tcs]
            nfailed = sum(1 for tc in all_tcs if tc.status in (Status.FAILED, Status.ERROR))
            npassed = sum(1 for tc in all_tcs if tc.status == Status.PASSED)
            nskipped = sum(1 for tc in all_tcs if tc.status == Status.SKIPPED)
            fstatus = _feature_status(nfailed, npassed, nskipped)
            feat_release = features[fid].release if fid in features else "unspecified"
            feat_type = features[fid].type if fid in features else ""
            feat_scope = features[fid].scope if fid in features else ""

            badge = _status_badge(fstatus)
            all_tcs.sort(key=lambda tc: (_TC_STATUS_SORT.get(tc.status, 99), tc.classname, tc.name))
            expanded = "".join(
                _render_testcase(tc, j, log_mode=log_mode, log_dir=log_dir, show_lab=many_labs)
                for j, tc in enumerate(all_tcs)
            )

            expand_id = f"exp{i}"
            failed_cls = " num-failed" if nfailed else ""
            passed_cls = " num-passed" if npassed else ""
            skipped_cls = " num-skipped" if nskipped else ""

            expand_attr = f' data-expand="{expand_id}"' if expanded else ""
            expand_row = (
                (
                    f'<tr class="expand-row" id="{expand_id}" hidden>'
                    f'<td colspan="7"><div class="expand-body">{expanded}</div></td>'
                    f"</tr>"
                )
                if expanded
                else ""
            )
            rows_parts.append(
                f'<tr class="feature-row"'
                f' data-status="{fstatus}"'
                f' data-release="{html.escape(feat_release, quote=True)}"'
                f' data-type="{html.escape(feat_type, quote=True)}"'
                f' data-scope="{html.escape(feat_scope, quote=True)}"'
                f' data-fid="{html.escape(fid, quote=True)}"'
                f"{expand_attr}"
                f' data-failed="{nfailed}"'
                f' data-passed="{npassed}"'
                f' data-skipped="{nskipped}">'
                f'<td class="col-fid">{html.escape(fid)}</td>'
                f"<td>{badge}{_lab_status_chips(all_tcs) if many_labs else ''}</td>"
                f'<td class="col-desc">{html.escape(fg.description)}</td>'
                f'<td class="col-release">{html.escape(feat_release)}</td>'
                f'<td class="col-num{failed_cls}">{nfailed}</td>'
                f'<td class="col-num{passed_cls}">{npassed}</td>'
                f'<td class="col-num{skipped_cls}">{nskipped}</td>'
                f"</tr>"
                f"{expand_row}"
            )

        rows_html = "".join(rows_parts)

        body = (
            f'<div class="controls">'
            f'<input type="text" id="feature-search" class="search-input"'
            f' placeholder="Search features\u2026" autocomplete="off">'
            f'<span id="search-count" class="search-count"></span>'
            f'<div class="ms-wrap" id="ms-status">'
            f'<button type="button" class="ms-btn">Status: <span class="ms-label">All</span></button>'
            f'<div class="ms-panel" hidden>{_status_checkboxes(default_statuses)}</div>'
            f"</div>"
            f'<button type="button" class="failures-toggle" id="failures-toggle"'
            f' title="Show only failed and partial features">'
            f"\u2717 Failures only</button>"
            f'<div class="ms-wrap" id="ms-scope">'
            f'<button type="button" class="ms-btn">Scope: <span class="ms-label">All</span></button>'
            f'<div class="ms-panel" hidden>{scope_checkboxes}</div>'
            f"</div>"
            f'<div class="ms-wrap" id="ms-type">'
            f'<button type="button" class="ms-btn">Type: <span class="ms-label">All</span></button>'
            f'<div class="ms-panel" hidden>{type_checkboxes}</div>'
            f"</div>"
            f'<div class="ms-wrap" id="ms-release">'
            f'<button type="button" class="ms-btn">Release: <span class="ms-label">All</span></button>'
            f'<div class="ms-panel" hidden>{release_checkboxes}</div>'
            f"</div>"
            f"{_lab_dropdown(labs)}"
            f"</div>"
            f'<div class="table-wrap">'
            f'<table class="feature-table" id="feature-table">'
            f"<thead><tr>"
            f'<th data-col="fid">Feature ID</th>'
            f'<th data-col="status">Status</th>'
            f'<th data-col="desc">Description</th>'
            f'<th data-col="release">Release</th>'
            f'<th data-col="failed" class="col-num">F</th>'
            f'<th data-col="passed" class="col-num">P</th>'
            f'<th data-col="skipped" class="col-num">S</th>'
            f"</tr></thead>"
            f"<tbody>{rows_html}</tbody>"
            f"</table>"
            f"</div>"
        )
    else:
        body = "<p>No features defined.</p>"

    stats_html = _stat_group_html("Feature IDs", "fid-") + _stat_group_html("Tests", "tc-")
    header = _report_header(title, link, duration_total, stats_html)
    return _html_doc(title, favicon, header, body, "report.js")


def render_all_html(
    suites: list,
    favicon: str = "",
    link: str = "",
    title: str = "All test suites",
    log_mode: str = "inline",
    log_dir: Path | None = None,
) -> str:
    """Render the all-tests HTML report: one accordion per suite, tests inside."""
    # pylint: disable=too-many-locals
    duration_total = sum(s.duration for s in suites)

    suite_checkboxes = _MS_ACTIONS + "".join(
        f'<label class="ms-item">'
        f'<input type="checkbox" value="{html.escape(s.name, quote=True)}" checked>'
        f"<span>{html.escape(s.name)}</span></label>"
        for s in suites
    )

    controls = (
        f'<div class="controls">'
        f'<div class="ms-wrap" id="ms-status">'
        f'<button type="button" class="ms-btn">Status: <span class="ms-label">All</span></button>'
        f'<div class="ms-panel" hidden>{_status_checkboxes(values=_TC_STATUS_VALUES)}</div>'
        f"</div>"
        f'<button type="button" class="failures-toggle" id="failures-toggle"'
        f' title="Show only failed and errored tests">'
        f"\u2717 Failures only</button>"
        f'<div class="ms-wrap" id="ms-suite">'
        f'<button type="button" class="ms-btn">Suite: <span class="ms-label">All</span></button>'
        f'<div class="ms-panel" hidden>{suite_checkboxes}</div>'
        f"</div>"
        f"{_lab_dropdown(sorted({_lab_of(s) for s in suites}))}"
        f"</div>"
    )

    rows_parts = []
    for i, suite in enumerate(suites):
        nfailed = suite.failed
        npassed = suite.passed
        nskipped = suite.skipped
        fstatus = _feature_status(nfailed, npassed, nskipped)
        badge = _status_badge(fstatus)

        tcs = sorted(suite.testcases, key=lambda tc: _natural_key(tc.name))
        expanded = "".join(_render_testcase(tc, j, log_mode=log_mode, log_dir=log_dir) for j, tc in enumerate(tcs))

        expand_id = f"sexp{i}"
        failed_cls = " num-failed" if nfailed else ""
        passed_cls = " num-passed" if npassed else ""
        skipped_cls = " num-skipped" if nskipped else ""

        rows_parts.append(
            f'<tr class="suite-row" data-suite="{html.escape(suite.name, quote=True)}"'
            f' data-lab="{html.escape(_lab_of(suite), quote=True)}" data-expand="{expand_id}">'
            f'<td class="suite-name-cell">{badge}'
            f'<span class="suite-name-text">{html.escape(suite.name)}</span>'
            f"{_gitlab_link(suite.url)}</td>"
            f'<td class="col-num{failed_cls}">{nfailed}</td>'
            f'<td class="col-num{passed_cls}">{npassed}</td>'
            f'<td class="col-num{skipped_cls}">{nskipped}</td>'
            f"</tr>"
            f'<tr class="expand-row" id="{expand_id}" hidden>'
            f'<td colspan="4"><div class="expand-body">{expanded}</div></td>'
            f"</tr>"
        )

    rows_html = "".join(rows_parts)

    body = (
        f"{controls}"
        f'<div class="table-wrap">'
        f'<table class="feature-table" id="suite-table">'
        f"<thead><tr>"
        f"<th>Suite</th>"
        f'<th class="col-num">F</th>'
        f'<th class="col-num">P</th>'
        f'<th class="col-num">S</th>'
        f"</tr></thead>"
        f"<tbody>{rows_html}</tbody>"
        f"</table>"
        f"</div>"
    )

    stats_html = (
        f'{_stat_html("Total")}{_stat_html("Failed", "failed")}{_stat_html("Passed", "passed")}'
        f'{_stat_html("Skipped", "skipped")}'
    )
    header = _report_header(title, link, duration_total, stats_html)
    return _html_doc(title, favicon, header, body, "all.js")


def parse_dir(root: Path) -> list:
    """Return one Suite per immediate subdirectory of root, merging all XML files inside."""
    order_file = root / "_order.txt"
    if order_file.exists():
        order = [ln.strip() for ln in order_file.read_text(encoding="utf-8").splitlines() if ln.strip()]
    else:
        order = None

    subdirs = [p for p in root.iterdir() if p.is_dir()]
    if order:
        subdirs.sort(key=lambda p: order.index(p.name) if p.name in order else len(order))
    else:
        subdirs.sort()

    suites: list[Suite] = []
    for subdir in subdirs:
        name = subdir.name.replace("_", " ")
        url_file = subdir / "_url.txt"
        url = url_file.read_text(encoding="utf-8").strip() if url_file.exists() else ""
        suite = Suite(name=name, url=url)
        for xml_path in sorted(subdir.glob("*.xml")):
            job_url_file = xml_path.with_name(xml_path.stem + "_url.txt")
            job_url = job_url_file.read_text(encoding="utf-8").strip() if job_url_file.exists() else url
            child = parse_xml(name, xml_path)
            suite.lab = suite.lab or child.lab
            for tc in child.testcases:
                tc.url = job_url
            suite.testcases.extend(child.testcases)
        suite.testcases = _dedupe_testcases(suite.testcases)
        suite.testcases.sort(key=lambda tc: f"{tc.classname}.{tc.name}")
        if suite.testcases:
            suites.append(suite)
    return suites


def parse_third_party_dir(root: Path) -> list:
    """Return one Suite per XML file under root (e.g. lab/venue/run.xml), named by its path.

    Each XML file is its own test run and stays its own suite — e.g. "valor / 2026_07_09_tifg"
    — so unrelated test runs dropped in the same lab/venue folder are never blended together.
    XML files sitting directly in root itself are ignored, since they don't belong to any lab.

    Each suite's test cases are labeled with the OCUDU feature IDs they cover, looked up from
    the test plan named by the XML's inner <testsuite name="..."> (e.g. "TIFG", "WG11") — this
    avoids mismatches from test IDs that collide across test plans (e.g. both TIFG and WG11 have
    a test "6.2", covering entirely different things).
    """
    suites: list[Suite] = []
    for xml_path in sorted(root.rglob("*.xml")):
        if xml_path.parent == root:
            continue
        name = " / ".join(xml_path.relative_to(root).with_suffix("").parts)
        suite = parse_xml(name, xml_path)
        suite.testcases = _dedupe_testcases(suite.testcases)
        suite.testcases.sort(key=lambda tc: f"{tc.classname}.{tc.name}")
        if suite.testcases:
            suites.append(suite)

    _label_suites_by_plan(suites, ci_fallback=False)
    return suites


def _parse_xml_suites(path: Path) -> list[Suite]:
    """One Suite per <testsuite> element of a results file, each with its own name, lab and commits.

    A results file may hold several testsuites (e.g. TIFG and WG11 from one lab run), and the
    same test id can mean different things in each, so they must not be merged the way
    ``parse_xml`` merges a CI job's testsuites.
    """
    root = ET.parse(path).getroot()
    if root.tag == "testsuites":
        elems = root.findall("testsuite")
    elif root.tag == "testsuite":
        elems = [root]
    else:
        elems = []
    if not elems:
        suite = Suite(name=path.stem)
        suite.testcases = [_parse_testcase(e) for e in root.findall(".//testcase")]
        return [suite]
    suites = []
    for elem in elems:
        suite = Suite(name=elem.get("name", "") or path.stem, kind=elem.get("name", ""))
        suite.ocudu_commit, suite.test_commit = _parse_suite_commits(elem)
        suite.lab = _parse_suite_property(elem, "lab")
        suite.testcases = [_parse_testcase(e) for e in elem.findall("testcase")]
        suites.append(suite)
    return suites


def parse_ingested_dir(root: Path) -> dict[str, list[Suite]]:
    """Read ingest output (<sha12>/<lab>/*.xml) into {sha12: suites}.

    Every <testsuite> becomes a suite called "<lab> / <name>", so the same name from two
    labs stays two suites, and testsuites of one lab that share a name across files are merged.
    """
    commits: dict[str, list[Suite]] = {}
    for commit_dir in sorted(p for p in root.iterdir() if p.is_dir()):
        suites: dict[str, Suite] = {}
        for lab_dir in sorted(p for p in commit_dir.iterdir() if p.is_dir()):
            for xml_path in sorted(lab_dir.glob("*.xml")):
                for child in _parse_xml_suites(xml_path):
                    child.lab = child.lab or lab_dir.name
                    name = f"{child.lab} / {child.kind or xml_path.stem}"
                    suite = suites.setdefault(name, Suite(name, kind=child.kind, lab=child.lab))
                    suite.ocudu_commit = suite.ocudu_commit or child.ocudu_commit
                    suite.test_commit = suite.test_commit or child.test_commit
                    suite.testcases.extend(child.testcases)
        for suite in suites.values():
            suite.testcases = _dedupe_testcases(suite.testcases)
            suite.testcases.sort(key=lambda tc: f"{tc.classname}.{tc.name}")
            for tc in suite.testcases:
                tc.suite_name = suite.name
                tc.lab = suite.lab
        if suites:
            commits[commit_dir.name] = list(suites.values())
    _label_suites_by_plan([s for suites_ in commits.values() for s in suites_])
    return commits


def _commit_summary(sha12: str, suites: list[Suite], snapshot: Optional[dict] = None) -> dict:
    """Totals per lab for one commit, plus its release and upload time from snapshots.json."""
    snapshot = snapshot or {}
    labs: dict[str, dict] = {}
    for suite in suites:
        lab = labs.setdefault(
            suite.lab or DEFAULT_LAB,
            {"tests": 0, "passed": 0, "failed": 0, "skipped": 0, "uploaded_at": ""},
        )
        lab["tests"] += suite.total
        lab["passed"] += suite.passed
        lab["failed"] += suite.failed
        lab["skipped"] += suite.skipped
    for name, lab_info in snapshot.get("labs", {}).items():
        if name in labs:
            labs[name]["uploaded_at"] = lab_info.get("uploaded_at", "")
    return {
        "sha12": sha12,
        "ocudu_commit": snapshot.get("ocudu_commit") or next((s.ocudu_commit for s in suites if s.ocudu_commit), ""),
        "release": snapshot.get("release"),
        "uploaded_at": snapshot.get("uploaded_at", ""),
        "labs": labs,
    }


OCUDU_COMMIT_URL = "https://gitlab.com/ocudu/ocudu/-/commit/"
_FULL_SHA_RE = re.compile(r"[0-9a-f]{40}")


def _commit_page_heading(summary: dict) -> tuple[str, str]:
    """The (HTML-escaped title, commit link) of a commit page, so it says which commit and labs it shows.

    The link is only set for a full 40-hex commit id, so a bad value never ends up in an href.
    """
    parts = [summary["release"]] if summary.get("release") else []
    parts += [summary["sha12"], ", ".join(sorted(summary["labs"]))]
    commit = str(summary.get("ocudu_commit") or "")
    link = OCUDU_COMMIT_URL + commit if _FULL_SHA_RE.fullmatch(commit) else ""
    return html.escape(" \u00b7 ".join(p for p in parts if p)), link


def write_commit_pages(
    ingested: Path,
    out_dir: Path,
    features: dict[str, FeatureDef],
    *,
    favicon: str = "",
    log_mode: str = "inline",
) -> int:
    """Write commits/<sha12>/{report,all}.html and results.json, plus commits.json, for ingested results.

    Returns the number of commits written.
    """
    snapshots_file = ingested / "snapshots.json"
    snapshots = {}
    if snapshots_file.exists():
        data = json.loads(snapshots_file.read_text(encoding="utf-8"))
        snapshots = {s["ocudu_commit"][:12]: s for s in data.get("snapshots", [])}

    summaries = []
    for sha12, suites in parse_ingested_dir(ingested).items():
        page_dir = out_dir / "commits" / sha12
        log_dir: Path | None = None
        if log_mode == "external":
            log_dir = page_dir / "logs"
            log_dir.mkdir(parents=True, exist_ok=True)
        page_dir.mkdir(parents=True, exist_ok=True)
        summary = _commit_summary(sha12, suites, snapshots.get(sha12))
        title, link = _commit_page_heading(summary)
        report = render_html(
            suites, features=features, favicon=favicon, link=link, log_mode=log_mode, log_dir=log_dir, title=title
        )
        (page_dir / "report.html").write_text(report, encoding="utf-8")
        all_tests = render_all_html(suites, favicon=favicon, link=link, title=title, log_mode=log_mode, log_dir=log_dir)
        (page_dir / "all.html").write_text(all_tests, encoding="utf-8")
        results = _build_results_json(suites, commit_sha=sha12)
        (page_dir / "results.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
        summaries.append(summary)

    summaries.sort(key=lambda s: s["uploaded_at"], reverse=True)
    index = {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "commits": summaries,
    }
    (out_dir / "commits.json").write_text(json.dumps(index, indent=2) + "\n", encoding="utf-8")
    return len(summaries)


def _load_features() -> dict[str, FeatureDef]:
    with (Path(__file__).parent.parent / "features" / "features.yaml").open(encoding="utf-8") as f:
        return dict(_parse_features(yaml.safe_load(f)))


def main():  # pylint: disable=too-many-statements
    """Entry point: parse arguments and write the HTML report."""
    parser = argparse.ArgumentParser(description="Generate HTML report from XUnit XML files")
    parser.add_argument(
        "--dir",
        metavar="FOLDER",
        default=None,
        help="Root artifacts folder: each subfolder becomes a suite (underscores→spaces)",
    )
    parser.add_argument(
        "--third-party",
        type=Path,
        default=None,
        metavar="DIR",
        help="Third-party report folder (lab/venue subfolders of XUnit XML files) — writes third_party.html",
    )
    parser.add_argument(
        "--ingested",
        type=Path,
        default=None,
        metavar="DIR",
        help="Output folder of ingest_results.py — writes commits/<sha12>/ pages and commits.json",
    )
    parser.add_argument(
        "-o",
        "--output-dir",
        type=Path,
        default=Path("report"),
        help="Output directory — writes index.html and all.html (default: ./report/)",
    )
    parser.add_argument(
        "--favicon", default="http://www.google.com/s2/favicons?domain=ocudu.org", metavar="URL", help="Favicon URL"
    )
    parser.add_argument(
        "--status",
        nargs="+",
        metavar="STATUS",
        default=None,
        choices=["failed", "passed", "skipped", "untested"],
        help="Pre-select status filter",
    )
    parser.add_argument(
        "--scope",
        nargs="+",
        metavar="SCOPE",
        default=None,
        help="Pre-select scope filter (space-separate multiple values)",
    )
    parser.add_argument(
        "--type",
        nargs="+",
        metavar="TYPE",
        default=None,
        help="Pre-select type filter (space-separate multiple values)",
    )
    parser.add_argument(
        "--release",
        nargs="+",
        metavar="RELEASE",
        default=None,
        help="Pre-select release filter (space-separate multiple values)",
    )
    parser.add_argument(
        "--log-output-strategy",
        choices=["inline", "preview", "external"],
        default="inline",
        help=(
            "How to embed test log output. "
            "'inline' (default): full logs in HTML. "
            "'preview': first N lines inline, rest in a collapsible. "
            "'external': first N lines inline, full logs in sidecar files."
        ),
    )
    parser.add_argument(
        "--pipeline-id",
        default="",
        metavar="ID",
        help="CI pipeline ID to record in run_metadata.json",
    )
    parser.add_argument(
        "--commit-sha",
        default="",
        metavar="SHA",
        help="Git commit SHA to record in run_metadata.json",
    )
    parser.add_argument(
        "--label",
        default="",
        metavar="LABEL",
        help="Optional human-readable label for this run (e.g. a release name), shown in the History list",
    )
    args = parser.parse_args()

    if not args.dir and not args.third_party and not args.ingested:
        parser.error("at least one of --dir, --third-party or --ingested is required")

    out_dir = args.output_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    log_dir: Path | None = None
    if args.log_output_strategy == "external":
        log_dir = out_dir / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)

    if args.dir:
        root = Path(args.dir)
        if not root.is_dir():
            parser.error(f"Not a directory: {root}")

        rf = root / "commit_link.txt"
        link = rf.read_text(encoding="utf-8").strip() if rf.exists() else ""

        suites = parse_dir(root)

        _label_suites_by_plan(suites)

        features = _load_features()

        (out_dir / "report.html").write_text(
            render_html(
                suites,
                features=features,
                favicon=args.favicon,
                link=link,
                defaults=FilterDefaults(
                    statuses=args.status,
                    scopes=args.scope,
                    types=args.type,
                    releases=args.release,
                ),
                log_mode=args.log_output_strategy,
                log_dir=log_dir,
            ),
            encoding="utf-8",
        )
        (out_dir / "all.html").write_text(
            render_all_html(
                suites, favicon=args.favicon, link=link, log_mode=args.log_output_strategy, log_dir=log_dir
            ),
            encoding="utf-8",
        )
        print(f"report.html + all.html written to {out_dir}/")

        metadata = _build_run_metadata(
            suites,
            pipeline_id=args.pipeline_id,
            commit_sha=args.commit_sha,
            label=args.label,
        )
        metadata_path = out_dir / "run_metadata.json"
        metadata_path.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
        print(f"run_metadata.json written to {out_dir}/")

        results = _build_results_json(
            suites,
            pipeline_id=args.pipeline_id,
            commit_sha=args.commit_sha,
        )
        results_path = out_dir / "results.json"
        results_path.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
        print(f"results.json written to {out_dir}/")

    if args.third_party:
        tp_root = args.third_party
        if not tp_root.is_dir():
            parser.error(f"Not a directory: {tp_root}")

        tp_suites = parse_third_party_dir(tp_root)
        (out_dir / "third_party.html").write_text(
            render_all_html(
                tp_suites,
                favicon=args.favicon,
                title="Third Party Results",
                log_mode=args.log_output_strategy,
                log_dir=log_dir,
            ),
            encoding="utf-8",
        )
        print(f"third_party.html written to {out_dir}/ ({len(tp_suites)} suites)")

    if args.ingested:
        if not args.ingested.is_dir():
            parser.error(f"Not a directory: {args.ingested}")
        count = write_commit_pages(
            args.ingested,
            out_dir,
            _load_features(),
            favicon=args.favicon,
            log_mode=args.log_output_strategy,
        )
        print(f"commits/ and commits.json written to {out_dir}/ ({count} commits)")


if __name__ == "__main__":
    main()
