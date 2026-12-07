#!/usr/bin/env python3

# SPDX-FileCopyrightText: Copyright (C) 2021-2026 Software Radio Systems Limited
# SPDX-FileCopyrightText: Copyright (C) 2026 OCUDU contributors
# SPDX-License-Identifier: BSD-3-Clause-Open-MPI

"""Write the lab and release pages of the report from commits.json.

Pages are laid out so GitLab Pages serves them at stable, extensionless URLs:

    labs/index.html           /labs        every lab, OCUDU CI apart from third-party labs
    labs/<lab>.html           /labs/<lab>  one lab's results over time, and its rejected uploads
    releases/index.html       /releases    every pinned release, newest first
    releases/<slug>.html      /releases/<slug>

Links between pages are relative and extensionless, as Pages resolves them.

Reads commits.json (``xunit_report.py --ingested``), ingest_errors.json (``ingest_results.py``)
and labs/labs.yaml. Everything read from them is HTML-escaped, counts must be numbers, lab ids
and release slugs must match a strict pattern before they become a file name, and a commit is
only linked if its id is 12 hex digits.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
from pathlib import Path
from typing import Any

try:
    import yaml
except ImportError:
    print("ERROR: PyYAML is required. Install with: pip install pyyaml", file=sys.stderr)
    sys.exit(2)

# shortcut: OCUDU CI is told apart from third-party labs by id, upgrade to a `kind` field in labs.yaml if SRS add one.
CI_LAB = "ocudu-ci"
PACKAGE_PREFIX = "results-"
_LAB_ID_RE = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")  # same pattern as schemas/labs.schema.yaml
_SLUG_RE = re.compile(r"[0-9A-Za-z][0-9A-Za-z._-]*")
_SHA12_RE = re.compile(r"[0-9a-f]{12}")
_DASH = "\u2014"
_REPO_ROOT = Path(__file__).resolve().parent.parent
_STYLE_CSS = Path(__file__).resolve().parent / "style.css"
_NATURAL_RE = re.compile(r"(\d+)")

# Page-specific rules on top of the report's style.css, written against its variables.
PAGE_CSS = """
body{font-size:14px}
main{max-width:76rem;margin-inline:auto}
a{color:inherit;text-decoration:underline;text-decoration-color:var(--border);text-underline-offset:3px}
a:hover{text-decoration-color:var(--accent)}
:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.crumbs{color:var(--text-muted);font-size:.8125rem;margin-bottom:14px}
.title{display:flex;align-items:center;gap:12px}
h1{font-size:1.5rem;line-height:1.2}
h2{font-size:1rem;margin:28px 0 12px;display:flex;align-items:center;gap:10px}
.lead{color:var(--text-muted);margin-top:6px}
.kind{display:inline-block;padding:1px 7px;border-radius:var(--radius-sm);font-size:.72em;font-weight:700;
letter-spacing:.04em;text-transform:uppercase}
.kind.ci{color:#7dd3fc;background:rgba(125,211,252,.1);border:1px solid rgba(125,211,252,.3)}
.kind.tp{color:#c4b5fd;background:rgba(196,181,253,.1);border:1px solid rgba(196,181,253,.3)}
.tabs{display:flex;margin:24px 0 16px;border-bottom:1px solid var(--border)}
.tabs a{padding:10px 16px;margin-bottom:-1px;color:var(--text-muted);text-decoration:none;border-bottom:2px solid transparent}
.tabs a:hover{color:var(--text)}
.tabs .n{font-size:.85em;margin-left:6px;color:var(--text-dim)}
.tabs a[href="#results"],body:has(#rejected:target) .tabs a[href="#rejected"]{color:var(--accent);border-bottom-color:var(--accent)}
body:has(#rejected:target) .tabs a[href="#results"]{color:var(--text-muted);border-bottom-color:transparent}
#rejected:not(:target){display:none}
#rejected:target~#results{display:none}
.table-wrap{overflow-x:auto}
.feature-table{font-variant-numeric:tabular-nums}
.feature-table thead th{cursor:default}
.feature-table thead th:hover{color:var(--text-muted);background:var(--bg-surface)}
.feature-table tbody tr{background:var(--bg-surface);border-bottom:1px solid var(--border-lite)}
.feature-table tbody tr:last-child{border-bottom:0}
.feature-table tbody tr:hover{background:var(--bg-raised)}
.feature-table td{padding:10px 14px;white-space:nowrap}
.feature-table .num{text-align:right}
.feature-table .wrap{white-space:normal}
.mono{font-family:"JetBrains Mono","Fira Code",ui-monospace,monospace;font-size:.88em}
.muted{color:var(--text-muted)}
[data-tone=good]{--tone:var(--green)}[data-tone=warn]{--tone:var(--orange)}[data-tone=bad]{--tone:var(--red)}
.rate{color:var(--tone);font-weight:600}
.bar{display:inline-block;width:72px;height:4px;border-radius:2px;background:var(--border);vertical-align:middle;margin-left:10px}
.bar>i{display:block;height:100%;border-radius:2px;background:var(--tone)}
.up{color:var(--green)}.down{color:var(--red)}
a.badge{text-decoration:none}
.empty{padding:16px;color:var(--text-muted);background:var(--bg-surface)}
.search-input{margin-top:20px;width:min(22rem,100%)}
ul.reasons{list-style:none}
@media (max-width:640px){body{padding:20px 12px}.feature-table td{padding:8px 10px}}
"""

_FILTER_JS = """
(function () {
  var input = document.getElementById('release-filter');
  var rows = document.querySelectorAll('#release-rows tr');
  input.addEventListener('input', function () {
    var q = input.value.trim().toLowerCase();
    rows.forEach(function (row) { row.hidden = q !== '' && row.dataset.name.indexOf(q) === -1; });
  });
})();
"""


def release_slug(name: str) -> str:
    """The file name of a release page: "26.10 (v2.1)" -> "26.10", "27.01.1" -> "27.01.1".

    The part before the first space, so URLs stay short. "" if that isn't a safe name.
    """
    slug = str(name).split(" ", 1)[0]
    return slug if _SLUG_RE.fullmatch(slug) and ".." not in slug else ""


def _esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _num(info: dict[str, Any], key: str) -> int:
    """A count from commits.json. Anything that isn't a whole number is an error, not something to print."""
    try:
        return int(info.get(key, 0))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"'{key}' should be a number, not {info.get(key)!r}") from exc


def _pct(info: dict[str, Any]) -> float | None:
    """Percent passed of the tests that ran (skipped ones didn't), or None if none ran."""
    passed, failed = _num(info, "passed"), _num(info, "failed")
    return 100.0 * passed / (passed + failed) if passed + failed else None


def _tone(pct: float) -> str:
    return "good" if pct >= 95 else "warn" if pct >= 80 else "bad"


def _rate(info: dict[str, Any]) -> str:
    pct = _pct(info)
    if pct is None:
        return '<td class="muted">no results</td>'
    return (
        f'<td data-tone="{_tone(pct)}"><span class="rate">{pct:.1f}%</span>'
        f'<span class="bar"><i style="width:{pct:.1f}%"></i></span></td>'
    )


def _delta(now: dict[str, Any], before: dict[str, Any] | None) -> str:
    a, b = _pct(now), _pct(before) if before else None
    if a is None or b is None:
        return f'<td class="muted">{_DASH}</td>'
    d = a - b
    if abs(d) < 0.05:
        return '<td class="mono muted">\u00b10.0</td>'
    return f'<td class="mono {"up" if d > 0 else "down"}">{d:+.1f}</td>'


def _commit_cell(commit: dict[str, Any], root: str) -> str:
    """The commit id, linked to its page if it is 12 hex digits."""
    sha12 = str(commit.get("sha12", ""))
    if not _SHA12_RE.fullmatch(sha12):
        return f'<td class="mono">{_esc(sha12) or _DASH}</td>'
    return f'<td><a class="mono" href="{root}commits/{sha12}/report.html">{sha12}</a></td>'


def _kind(lab: str) -> str:
    return '<span class="kind ci">CI</span>' if lab == CI_LAB else '<span class="kind tp">3rd party</span>'


def _table(head: list[str], rows: list[str], empty: str, body_id: str = "") -> str:
    if not rows:
        return f'<div class="table-wrap"><p class="empty">{empty}</p></div>'
    cols = "".join(f'<th class="num">{h[1:]}</th>' if h.startswith(">") else f"<th>{h}</th>" for h in head)
    tbody = f' id="{body_id}"' if body_id else ""
    return (
        f'<div class="table-wrap"><table class="feature-table"><thead><tr>{cols}</tr></thead>'
        f'<tbody{tbody}>{"".join(rows)}</tbody></table></div>'
    )


def _rejected_table(errors: list[dict[str, Any]], with_package: bool = False) -> str:
    rows = [
        "<tr>"
        + (f'<td class="mono">{_esc(e.get("package") or _DASH)}</td>' if with_package else "")
        + f'<td class="mono">{_esc(e.get("version") or _DASH)}</td>'
        + f'<td class="mono">{_esc(e.get("file") or _DASH)}</td>'
        + f'<td class="wrap"><ul class="reasons">{"".join(f"<li>{_esc(m)}</li>" for m in e.get("errors", []))}'
        + "</ul></td></tr>"
        for e in errors
    ]
    head = (["Package"] if with_package else []) + ["Version", "File", "Why it was skipped"]
    return _table(head, rows, "No uploads were rejected.")


def _page(title: str, body: str, script: str = "") -> str:
    """A full page: the report's style.css, then this module's own rules, inlined so it stays self-contained."""
    js = f"<script>{script}</script>" if script else ""
    css = _STYLE_CSS.read_text(encoding="utf-8") + PAGE_CSS
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{_esc(title)} \u00b7 OCUDU Test Reports</title><style>{css}</style></head>"
        f"<body><main>{body}</main>{js}</body></html>"
    )


def _crumbs(*parts: str) -> str:
    return f'<nav class="crumbs" aria-label="Breadcrumb">{" / ".join(parts)}</nav>'


def _lab_page(lab: str, name: str, runs: list[tuple[dict, dict]], rejected: list[dict]) -> str:
    rows = []
    for i, (commit, info) in enumerate(runs):
        before = runs[i + 1][1] if i + 1 < len(runs) else None
        release = commit.get("release")
        slug = release_slug(release or "")
        rel = f'<a href="../releases/{slug}">{_esc(release)}</a>' if slug else (_esc(release) if release else _DASH)
        failed = _num(info, "failed")
        rows.append(
            f"<tr>{_commit_cell(commit, '../')}<td>{rel}</td>"
            f'<td class="mono muted">{_esc(str(info.get("uploaded_at", ""))[:10]) or _DASH}</td>'
            f"{_rate(info)}{_delta(info, before)}"
            f'<td class="num mono">{_num(info, "tests")}</td>'
            f'<td class="num mono"{" data-tone=bad" if failed else ""}>{failed}</td></tr>'
        )
    what = "Results from the OCUDU CI pipelines" if lab == CI_LAB else "Results this lab pushed"
    body = (
        _crumbs('<a href="../">Home</a>', '<a href="./">Labs</a>', _esc(name))
        + f'<div class="title"><h1>{_esc(name)}</h1>{_kind(lab)}</div>'
        + f'<p class="lead">{what}, newest first. A lab is only compared with its own earlier uploads.</p>'
        + '<nav class="tabs" aria-label="Lab sections">'
        + f'<a href="#results">Results<span class="n">{len(runs)}</span></a>'
        + f'<a href="#rejected">Rejected uploads<span class="n">{len(rejected)}</span></a></nav>'
        + f'<section id="rejected" aria-label="Rejected uploads">{_rejected_table(rejected)}</section>'
        + '<section id="results" aria-label="Results">'
        + _table(
            ["Commit", "Release", "Uploaded", "Pass rate", "vs. previous", ">Tests", ">Failed"],
            rows,
            "No results from this lab yet.",
        )
        + "</section>"
    )
    return _page(name, body)


def _labs_index(labs: list[str], names: dict[str, str], runs: dict, rejected: dict, unattributed: list) -> str:
    def rows(ids: list[str]) -> list[str]:
        out = []
        for lab in ids:
            latest = runs[lab][0] if runs.get(lab) else None
            n = len(rejected.get(lab, []))
            badge = f'<a class="badge failed" href="{lab}#rejected">{n}</a>' if n else '<span class="muted">0</span>'
            if latest:
                commit, info = latest
                cells = (
                    f"{_commit_cell(commit, '../')}"
                    f'<td class="mono muted">{_esc(str(info.get("uploaded_at", ""))[:10]) or _DASH}</td>'
                    f"{_rate(info)}{_delta(info, runs[lab][1][1] if len(runs[lab]) > 1 else None)}"
                    f'<td class="num mono">{_num(info, "tests")}</td>'
                )
            else:
                cells = f'<td class="muted">{_DASH}</td>' * 4 + f'<td class="num muted">{_DASH}</td>'
            out.append(
                f'<tr><td><a href="{lab}">{_esc(names.get(lab, lab))}</a></td>{cells}<td class="num">{badge}</td></tr>'
            )
        return out

    head = ["Lab", "Latest commit", "Uploaded", "Pass rate", "vs. previous", ">Tests", ">Rejected"]
    ci = [lab for lab in labs if lab == CI_LAB]
    tp = [lab for lab in labs if lab != CI_LAB]
    body = (
        _crumbs('<a href="../">Home</a>', "Labs")
        + '<h1>Labs</h1><p class="lead">Each lab is compared only with its own earlier uploads.</p>'
        + f'<section id="ci"><h2>OCUDU CI {_kind(CI_LAB)}</h2>{_table(head, rows(ci), "No CI results yet.")}</section>'
        + f'<section id="third-party"><h2>Third-party labs <span class="kind tp">{len(tp)}</span></h2>'
        + f'{_table(head, rows(tp), "No third-party lab has uploaded yet.")}</section>'
        + '<section id="unattributed"><h2>Unattributed uploads</h2>'
        + '<p class="lead" style="margin:-4px 0 12px">Packages that match no lab in labs/labs.yaml.</p>'
        + f"{_rejected_table(unattributed, with_package=True)}</section>"
    )
    return _page("Labs", body)


def _ordered_labs(labs: dict[str, dict]) -> list[tuple[str, dict]]:
    return sorted(labs.items(), key=lambda kv: (kv[0] != CI_LAB, kv[0]))


def _release_page(commit: dict[str, Any], names: dict[str, str]) -> str:
    rows = []
    for lab, info in _ordered_labs(commit.get("labs", {})):
        link = f'<a href="../labs/{lab}">{_esc(names.get(lab, lab))}</a>' if _LAB_ID_RE.fullmatch(lab) else _esc(lab)
        rows.append(
            f"<tr><td>{link} {_kind(lab)}</td>"
            f'<td class="mono muted">{_esc(str(info.get("uploaded_at", ""))[:10]) or _DASH}</td>{_rate(info)}'
            f'<td class="num mono">{_num(info, "tests")}</td><td class="num mono">{_num(info, "failed")}</td>'
            f'<td class="num mono">{_num(info, "skipped")}</td></tr>'
        )
    sha12 = str(commit.get("sha12", ""))
    report = f' <a href="../commits/{sha12}/report.html">Open the full report</a>' if _SHA12_RE.fullmatch(sha12) else ""
    name = str(commit["release"])
    body = (
        _crumbs('<a href="../">Home</a>', '<a href="./">Releases</a>', _esc(name))
        + f'<div class="title"><h1>{_esc(name)}</h1><span class="mono muted">{_esc(sha12)}</span></div>'
        + f'<p class="lead">Tested by {len(rows)} lab{"s" if len(rows) != 1 else ""}.{report}</p><h2>Labs</h2>'
        + _table(["Lab", "Uploaded", "Pass rate", ">Tests", ">Failed", ">Skipped"], rows, "No lab results.")
    )
    return _page(name, body)


def _releases_index(releases: list[dict[str, Any]]) -> str:
    rows = []
    for commit in releases:
        name, slug = str(commit["release"]), release_slug(commit["release"])
        labs = commit.get("labs", {})
        ci = labs.get(CI_LAB)
        rates = [p for lab, info in labs.items() if lab != CI_LAB for p in [_pct(info)] if p is not None]
        worst = min(rates) if rates else None
        worst_td = (
            f'<td class="mono muted">{_DASH}</td>'
            if worst is None
            else f'<td data-tone="{_tone(worst)}"><span class="rate">{worst:.1f}%</span></td>'
        )
        rows.append(
            f'<tr data-name="{_esc(name.lower())}"><td><a href="{slug}">{_esc(name)}</a></td>'
            f'<td class="mono muted">{_esc(str(commit.get("uploaded_at", ""))[:10]) or _DASH}</td>'
            f'{_rate(ci) if ci else f"<td class=muted>{_DASH}</td>"}'
            f'<td class="num mono">{sum(1 for lab in labs if lab != CI_LAB)}</td>{worst_td}</tr>'
        )
    body = (
        _crumbs('<a href="../">Home</a>', "Releases")
        + f'<h1>Releases</h1><p class="lead">{len(releases)} pinned release{"s" if len(releases) != 1 else ""}, '
        + "newest first.</p>"
        + '<input class="search-input" id="release-filter" type="search" placeholder="Filter releases" '
        + 'aria-label="Filter releases" autocomplete="off"><h2>All releases</h2>'
        + _table(
            ["Release", "Date", "OCUDU CI", ">Third-party labs", "Lowest third-party"],
            rows,
            "No pinned release has results yet.",
            body_id="release-rows",
        )
    )
    return _page("Releases", body, _FILTER_JS if rows else "")


def _natural_key(text: str) -> list:
    """Sort "26.9" before "26.10"."""
    return [int(part) if part.isdigit() else part.lower() for part in _NATURAL_RE.split(text)]


def ordered_releases(commits: list[dict[str, Any]], release_order: list[str] | None = None) -> list[dict[str, Any]]:
    """One commit per release slug (the latest upload of it), newest release first.

    Newest is decided by `release_order` (the release names of releases.yaml, oldest first), not by
    upload time, so re-uploading results for an old release doesn't move it to the top. Releases
    that aren't in `release_order` come after, newest name first.
    """
    by_slug: dict[str, dict[str, Any]] = {}
    for commit in commits:
        slug = release_slug(commit.get("release") or "")
        if slug and str(commit.get("uploaded_at", "")) >= str(by_slug.get(slug, {}).get("uploaded_at", "")):
            by_slug[slug] = commit
    rank = {name: i for i, name in enumerate(release_order or [])}
    known = sorted(
        (c for c in by_slug.values() if c["release"] in rank), key=lambda c: rank[c["release"]], reverse=True
    )
    other = sorted(
        (c for c in by_slug.values() if c["release"] not in rank),
        key=lambda c: _natural_key(str(c["release"])),
        reverse=True,
    )
    return known + other


def _runs_by_lab(commits: list[dict[str, Any]]) -> dict[str, list[tuple[dict, dict]]]:
    """{lab: [(commit, lab totals), ...]} newest upload first, for every lab with a safe id."""
    runs: dict[str, list[tuple[dict, dict]]] = {}
    for commit in commits:
        for lab, info in commit.get("labs", {}).items():
            if _LAB_ID_RE.fullmatch(lab):
                runs.setdefault(lab, []).append((commit, info))
    for lab_runs in runs.values():
        lab_runs.sort(key=lambda run: str(run[1].get("uploaded_at", "")), reverse=True)
    return runs


def _rejected_by_lab(errors: list[dict], known: set[str]) -> tuple[dict[str, list[dict]], list[dict]]:
    """Split rejected uploads into ({known lab: errors}, errors from packages that match no lab)."""
    rejected: dict[str, list[dict]] = {}
    unattributed = []
    for error in errors:
        package = str(error.get("package", ""))
        lab = package[len(PACKAGE_PREFIX) :]
        if package.startswith(PACKAGE_PREFIX) and lab in known and _LAB_ID_RE.fullmatch(lab):
            rejected.setdefault(lab, []).append(error)
        else:
            unattributed.append(error)
    return rejected, unattributed


def build_site(
    commits_doc: dict[str, Any],
    errors_doc: dict[str, Any] | None,
    lab_names: dict[str, str],
    out_dir: Path,
    release_order: list[str] | None = None,
) -> None:
    """Write labs/ and releases/ under `out_dir`. Raises ValueError on a bad count, before writing anything.

    `release_order` is the release names of releases.yaml, oldest first; see ordered_releases.
    """
    commits = commits_doc.get("commits", [])
    runs = _runs_by_lab(commits)
    rejected, unattributed = _rejected_by_lab((errors_doc or {}).get("errors", []), set(lab_names) | set(runs))
    labs = sorted(set(runs) | set(rejected))
    releases = ordered_releases(commits, release_order)

    pages = {
        f"labs/{lab}.html": _lab_page(lab, lab_names.get(lab, lab), runs.get(lab, []), rejected.get(lab, []))
        for lab in labs
    }
    pages["labs/index.html"] = _labs_index(labs, lab_names, runs, rejected, unattributed)
    pages.update({f"releases/{release_slug(c['release'])}.html": _release_page(c, lab_names) for c in releases})
    pages["releases/index.html"] = _releases_index(releases)

    for rel, page in pages.items():
        path = out_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(page, encoding="utf-8")


def load_release_order(path: Path) -> list[str]:
    """The release names of releases.yaml, in file order (oldest first)."""
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    releases = data.get("releases", []) if isinstance(data, dict) else []
    return [str(r["name"]) for r in releases if isinstance(r, dict) and r.get("name")]


def load_lab_names(path: Path) -> dict[str, str]:
    """{lab id: display name} from labs/labs.yaml."""
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    labs = data.get("labs", []) if isinstance(data, dict) else []
    return {lab["id"]: str(lab.get("name") or lab["id"]) for lab in labs if isinstance(lab, dict) and "id" in lab}


def _load_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise ValueError(f"{path} isn't valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{path} should hold a JSON object")
    return data


def main(argv: list[str] | None = None) -> int:
    """Entrypoint."""
    parser = argparse.ArgumentParser(description="Write the lab and release pages of the report.")
    parser.add_argument("--commits", type=Path, required=True, help="commits.json from xunit_report.py --ingested")
    parser.add_argument("--errors", type=Path, default=None, help="ingest_errors.json from ingest_results.py")
    parser.add_argument("--labs", type=Path, default=_REPO_ROOT / "labs" / "labs.yaml", help="Labs registry")
    parser.add_argument(
        "--releases", type=Path, default=_REPO_ROOT / "releases.yaml", help="Pinned releases, oldest first"
    )
    parser.add_argument("-o", "--output", type=Path, required=True, help="Site root to write labs/ and releases/ into")
    args = parser.parse_args(argv)
    try:
        commits_doc = _load_json(args.commits)
        errors_doc = _load_json(args.errors) if args.errors else None
        build_site(commits_doc, errors_doc, load_lab_names(args.labs), args.output, load_release_order(args.releases))
    except (OSError, ValueError, yaml.YAMLError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(f"labs/ and releases/ written to {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
