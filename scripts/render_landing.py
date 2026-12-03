#!/usr/bin/env python3

# SPDX-FileCopyrightText: Copyright (C) 2021-2026 Software Radio Systems Limited
# SPDX-FileCopyrightText: Copyright (C) 2026 OCUDU contributors
# SPDX-License-Identifier: BSD-3-Clause-Open-MPI

"""Write the front page of the report: a search box and a tile for each section.

The page only gets people where they want to go. It fits on one screen and links to the
stable section URLs:

    ocudu-ci        the CI report (the page that used to be the front page)
    labs/           every lab          (render_site.py)
    releases/       every release      (render_site.py)
    ocudu-ci#...    Features, the test plans and History, inside the CI report

Old bookmarks such as /#history pointed at the CI report's tabs, so a front page opened
with a hash forwards to ocudu-ci with the same hash.

Reads commits.json (``xunit_report.py --ingested``) for the tile status lines and the search
index; without it the page still builds, with no status. Everything read is escaped, and only
ids that render_site.py would write a page for are linked.
"""

from __future__ import annotations

import argparse
import html
import json
import sys
from pathlib import Path
from typing import Any

from render_site import (
    _LAB_ID_RE,
    _pct,
    _REPO_ROOT,
    _runs_by_lab,
    _SHA12_RE,
    _STYLE_CSS,
    CI_LAB,
    load_lab_names,
    load_release_order,
    ordered_releases,
    release_slug,
)

ATTENTION_BELOW = 80.0  # a lab's latest pass rate under this needs attention
ATTENTION_DROP = 2.0  # so does a drop of more than this many points since its previous upload

_PAGES = [
    ("OCUDU CI report", "ocudu-ci", "Latest CI report: features and all tests"),
    ("All labs", "labs/", "Every lab, CI and third party"),
    ("All releases", "releases/", "Every pinned release"),
    ("Features", "ocudu-ci#features", "Feature catalogue"),
    ("TIFG test plan", "ocudu-ci#tifg", "O-RAN TIFG cases"),
    ("WG11 test plan", "ocudu-ci#wg11", "O-RAN WG11 security cases"),
    ("History", "ocudu-ci#history", "CI pipeline runs over time"),
]

_ICONS = {  # 24px, 1.75 stroke
    "ci": ["M4 12h3l2-6 4 12 2-6h5"],
    "labs": ["M9 3h6", "M10 3v6l-5 9a2 2 0 0 0 1.7 3h10.6a2 2 0 0 0 1.7-3l-5-9V3", "M7.5 15h9"],
    "release": ["M3 12V4h8l10 10-8 8L3 12z", "M7.5 8.5h.01"],
    "features": ["M9 6h11", "M9 12h11", "M9 18h11", "M4 6l1 1 2-2", "M4 12l1 1 2-2", "M4 18l1 1 2-2"],
    "plans": ["M6 3h9l4 4v14H6z", "M14 3v5h5", "M9 13h6", "M9 17h6"],
    "history": ["M3 12a9 9 0 1 0 3-6.7", "M3 4v5h5", "M12 8v4l3 2"],
    "arrow": ["M7 17L17 7", "M8 7h9v9"],
    "search": ["M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14z", "M20 20l-3.5-3.5"],
}

# Page-specific rules on top of the report's style.css, written against its variables.
PAGE_CSS = """
body{padding:0;min-height:0;font-size:14px}
a{color:inherit;text-decoration:none}
:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.landing{height:100vh;height:100dvh;min-height:30rem;display:flex;flex-direction:column;max-width:76rem;
margin-inline:auto;padding:clamp(12px,2.5vh,24px) 32px clamp(20px,4vh,40px)}
.bar-top{display:flex;align-items:center;gap:12px;padding-bottom:clamp(10px,1.8vh,16px);border-bottom:1px solid var(--border)}
.brand{font-weight:700}
.meta{color:var(--text-muted);font-size:.8em;font-family:"JetBrains Mono","Fira Code",ui-monospace,monospace}
.hero{flex:1;min-height:0;display:flex;flex-direction:column;align-items:center;justify-content:center;
text-align:center;padding:clamp(12px,3vh,40px) 0}
h1{font-size:2.5rem;line-height:1.1;letter-spacing:-.02em}
.lede{margin-top:14px;color:var(--text-sub);font-size:1.0625rem}
.search{position:relative;width:min(40rem,100%);margin-top:clamp(14px,3vh,28px)}
.search .search-input{width:100%;height:54px;padding:0 52px 0 46px;font-size:1rem;border-radius:var(--radius-md)}
.search .search-input:focus{box-shadow:0 0 0 4px var(--accent-glow)}
.search .ico{position:absolute;left:16px;top:18px;color:var(--text-dim)}
.search kbd{position:absolute;right:10px;top:15px}
kbd{display:inline-block;padding:1px 6px;font-size:.8em;color:var(--text-muted);background:var(--bg-surface);
border:1px solid var(--border);border-radius:var(--radius-sm)}
.results{position:absolute;z-index:5;left:0;right:0;top:calc(100% + 6px);max-height:22rem;overflow:auto;text-align:left;
background:var(--bg-surface);border:1px solid var(--border);border-radius:var(--radius-md);box-shadow:var(--shadow)}
.results a{display:grid;grid-template-columns:4.5rem 1fr auto;gap:12px;align-items:baseline;padding:9px 14px}
.results a[aria-selected=true],.results a:hover{background:var(--bg-raised)}
.results .t{color:var(--text-muted);font-size:.78em;text-transform:uppercase;letter-spacing:.04em}
.results .s{color:var(--text-muted);font-size:.85em}
.results .none{padding:12px 14px;color:var(--text-muted)}
.hint{margin-top:12px;color:var(--text-muted);font-size:.8125rem}
.grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px;flex-shrink:0}
.tile{display:flex;flex-direction:column;min-height:clamp(6.75rem,17vh,9.5rem);background:var(--bg-surface);
border:1px solid var(--border);border-radius:var(--radius-lg);box-shadow:var(--shadow);transition:background .12s,border-color .12s}
.tile:hover{background:var(--bg-raised);border-color:var(--text-dim)}
.tile:hover .go{color:var(--accent);transform:translate(2px,-2px)}
.icon{display:grid;place-items:center;width:clamp(32px,4.4vh,40px);height:clamp(32px,4.4vh,40px);
margin:clamp(14px,2.4vh,24px) 24px 0;background:var(--bg);border:1px solid var(--border);border-radius:var(--radius-md);
color:var(--text-sub)}
.foot{margin-top:auto;display:flex;align-items:flex-end;justify-content:space-between;gap:16px;
padding:clamp(10px,1.6vh,20px) 24px clamp(14px,2.4vh,24px)}
.foot h2{font-size:1rem}
.foot p{color:var(--text-muted);font-size:.8125rem;margin-top:2px}
.status{font-family:"JetBrains Mono","Fira Code",ui-monospace,monospace;font-size:.85em;color:var(--text-sub);margin-top:8px}
[data-tone=good]{color:var(--green)}[data-tone=warn]{color:var(--orange)}[data-tone=bad]{color:var(--red)}
.go{flex-shrink:0;color:var(--text-muted);transition:transform .15s,color .15s}
@media (max-height:760px){h1{font-size:2rem}.lede{margin-top:8px;font-size:1rem}}
@media (max-height:620px){.foot p{display:none}.hint{display:none}}
@media (max-width:1000px){.landing{height:auto;min-height:100vh}.grid{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media (max-width:640px){.landing{padding:16px}.grid{grid-template-columns:1fr}h1{font-size:2rem}.meta{display:none}}
@media (prefers-reduced-motion:reduce){*{transition:none!important}}
"""

# Search over a JSON index; every string goes in through textContent, never innerHTML.
_JS = """
if (location.hash.length > 1) location.replace('ocudu-ci' + location.hash);
(function () {
  var items = JSON.parse(document.getElementById('search-data').textContent);
  var input = document.getElementById('q'), list = document.getElementById('results');
  var shown = [], sel = 0;
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text) e.textContent = text; return e; }
  function paint() {
    list.replaceChildren();
    shown.forEach(function (it, n) {
      var a = el('a'); a.href = it.href; a.setAttribute('role', 'option'); a.setAttribute('aria-selected', String(n === sel));
      a.append(el('span', 't', it.type), el('span', '', it.label), el('span', 's', it.sub || ''));
      list.append(a);
    });
    var q = input.value.trim();
    if (q && !shown.length) list.append(el('div', 'none', 'Nothing matches \\u201c' + q + '\\u201d'));
    list.hidden = !q;
    input.setAttribute('aria-expanded', String(!list.hidden));
  }
  function render() {
    var q = input.value.trim().toLowerCase();
    shown = q ? items.filter(function (i) { return (i.label + ' ' + (i.sub || '') + ' ' + i.type).toLowerCase().indexOf(q) !== -1; }).slice(0, 12) : [];
    sel = 0; paint();
  }
  input.addEventListener('input', render);
  input.addEventListener('focus', render);
  input.addEventListener('blur', function () { setTimeout(function () { list.hidden = true; }, 150); });
  input.addEventListener('keydown', function (e) {
    if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && shown.length) {
      e.preventDefault(); sel = (sel + (e.key === 'ArrowDown' ? 1 : -1) + shown.length) % shown.length; paint();
    } else if (e.key === 'Enter' && shown[sel]) { location.href = shown[sel].href; }
    else if (e.key === 'Escape') { input.value = ''; render(); input.blur(); }
  });
  document.addEventListener('keydown', function (e) {
    if (e.key === '/' && !/INPUT|TEXTAREA/.test(document.activeElement.tagName)) { e.preventDefault(); input.focus(); }
  });
})();
"""


def _esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _icon(name: str, size: int = 20) -> str:
    paths = "".join(f'<path d="{d}"/>' for d in _ICONS[name])
    return (
        f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        f'stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{paths}</svg>'
    )


def _tone(pct: float) -> str:
    return "good" if pct >= 95 else "warn" if pct >= 80 else "bad"


def _needs_attention(runs: list[tuple[dict, dict]]) -> bool:
    now = _pct(runs[0][1])
    before = _pct(runs[1][1]) if len(runs) > 1 else None
    if now is None:
        return False
    return now < ATTENTION_BELOW or (before is not None and before - now > ATTENTION_DROP)


def _tile(icon: str, title: str, sub: str, href: str, status: str = "") -> str:
    status_html = f'<div class="status">{status}</div>' if status else ""
    return (
        f'<a class="tile" href="{href}"><span class="icon">{_icon(icon)}</span>'
        f'<div class="foot"><div><h2>{_esc(title)}</h2><p>{_esc(sub)}</p>{status_html}</div>'
        f'<span class="go">{_icon("arrow", 18)}</span></div></a>'
    )


def _search_index(commits: list[dict], runs: dict, releases: list[dict], names: dict[str, str]) -> list[dict]:
    items = [
        {"type": "CI" if lab == CI_LAB else "Lab", "label": names.get(lab, lab), "sub": lab, "href": f"labs/{lab}"}
        for lab in sorted(runs, key=lambda lab: (lab != CI_LAB, lab))
    ]
    items += [
        {
            "type": "Release",
            "label": str(c["release"]),
            "sub": c.get("sha12", ""),
            "href": f"releases/{release_slug(c['release'])}",
        }
        for c in releases
    ]
    items += [
        {
            "type": "Commit",
            "label": c["sha12"],
            "sub": f"{len(c.get('labs', {}))} labs",
            "href": f"commits/{c['sha12']}/report.html",
        }
        for c in commits
        if _SHA12_RE.fullmatch(str(c.get("sha12", "")))
    ]
    items += [{"type": "Page", "label": label, "sub": sub, "href": href} for label, href, sub in _PAGES]
    return items


def _statuses(runs: dict, releases: list[dict], third: list[str]) -> tuple[str, str, str]:
    """The one-line status of the CI, labs and releases tiles (already HTML)."""
    ci = ""
    if runs.get(CI_LAB):
        commit, info = runs[CI_LAB][0]
        pct = _pct(info)
        if pct is not None:
            ci = f'<span data-tone="{_tone(pct)}">{pct:.1f}%</span> on {_esc(commit.get("sha12", ""))}'
    attention = sum(1 for lab in third if _needs_attention(runs[lab]))
    labs = f"{attention} need attention" if attention else "all steady"
    rel = f"latest {_esc(releases[0]['release'])}" if releases else "none yet"
    return ci, labs, rel


def render_landing(
    commits_doc: dict[str, Any], lab_names: dict[str, str], release_order: list[str] | None = None
) -> str:
    """Return the front page as a self-contained HTML document. Raises ValueError on a bad count."""
    commits = commits_doc.get("commits", [])
    runs = _runs_by_lab(commits)
    releases = ordered_releases(commits, release_order)
    third = [lab for lab in runs if lab != CI_LAB and _LAB_ID_RE.fullmatch(lab)]
    ci_status, labs_status, rel_status = _statuses(runs, releases, third)

    tiles = (
        _tile("ci", "OCUDU CI", "Every commit the CI pipelines tested", "ocudu-ci", ci_status)
        + _tile(
            "labs",
            "Third-party labs",
            f"{len(third)} third-party labs, each compared only with itself",
            "labs/",
            labs_status,
        )
        + _tile("release", "Releases", "Every pinned release and who tested it", "releases/", rel_status)
        + _tile("features", "Features", "Feature catalogue and what covers each one", "ocudu-ci#features")
        + _tile("plans", "Test plans", "O-RAN TIFG and WG11 cases", "ocudu-ci#tifg")
        + _tile("history", "History", "CI pipeline runs over time", "ocudu-ci#history")
    )
    css = _STYLE_CSS.read_text(encoding="utf-8") + PAGE_CSS
    n_commits = len(commits)
    meta = (
        f"{n_commits} commit{'s' if n_commits != 1 else ''} \u00b7 {1 if CI_LAB in runs else 0} CI + "
        f"{len(third)} third-party labs"
    )
    if commits_doc.get("generated_at"):
        meta += f" \u00b7 updated {_esc(str(commits_doc['generated_at'])[:10])}"
    # "</" can't appear inside the JSON, so a label can't end the <script> element early.
    data = json.dumps(_search_index(commits, runs, releases, lab_names)).replace("</", "<\\/")
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>OCUDU Test Reports</title><style>{css}</style></head><body>"
        '<div class="landing"><header class="bar-top"><span class="brand">OCUDU</span>'
        f'<span class="meta">{meta}</span></header>'
        '<section class="hero" aria-labelledby="h"><h1 id="h">OCUDU Test Reports</h1>'
        '<p class="lede">Find any lab, release or commit.</p>'
        f'<div class="search" role="search"><span class="ico">{_icon("search", 18)}</span>'
        '<input id="q" class="search-input" type="search" placeholder="Jump to a lab, release or commit" '
        'autocomplete="off" '
        'aria-label="Jump to a lab, release, commit or page" aria-controls="results" aria-expanded="false">'
        '<kbd>/</kbd><div class="results" id="results" role="listbox" hidden></div></div>'
        '<p class="hint">Press <kbd>/</kbd> from anywhere, <kbd>\u2191</kbd> <kbd>\u2193</kbd> to move, '
        "<kbd>Enter</kbd> to open.</p></section>"
        f'<nav class="grid" aria-label="Report sections">{tiles}</nav></div>'
        f'<script type="application/json" id="search-data">{data}</script><script>{_JS}</script>'
        "</body></html>"
    )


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
    parser = argparse.ArgumentParser(description="Write the front page of the report.")
    parser.add_argument("--commits", type=Path, default=None, help="commits.json from xunit_report.py --ingested")
    parser.add_argument("--labs", type=Path, default=_REPO_ROOT / "labs" / "labs.yaml", help="Labs registry")
    parser.add_argument(
        "--releases", type=Path, default=_REPO_ROOT / "releases.yaml", help="Pinned releases, oldest first"
    )
    parser.add_argument("-o", "--output", type=Path, required=True, help="HTML file to write (the site's index.html)")
    args = parser.parse_args(argv)
    try:
        commits_doc = _load_json(args.commits) if args.commits else {}
        page = render_landing(commits_doc, load_lab_names(args.labs), load_release_order(args.releases))
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(page, encoding="utf-8")
    print(f"{args.output} written")
    return 0


if __name__ == "__main__":
    sys.exit(main())
