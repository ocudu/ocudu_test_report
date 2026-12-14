#!/usr/bin/env python3

# SPDX-FileCopyrightText: Copyright (C) 2021-2026 Software Radio Systems Limited
# SPDX-FileCopyrightText: Copyright (C) 2026 OCUDU contributors
# SPDX-License-Identifier: BSD-3-Clause-Open-MPI

"""
Generate index.html for the test report.

Usage:
    python3 gen_index.py [-o index.html] [--historic 26.04 26.03 ...]

With no --historic arguments, produces a page with only the "Latest" version tab.
Each --historic value adds a version pill and links to historic_<version>/ sub-reports.
"""

# pylint: disable=line-too-long

import argparse
import json
import sys
from html import escape as html_escape
from pathlib import Path


def _safe(version: str) -> str:
    return version.replace(" ", "_")


def _generate(historic: list[str], home: str = "") -> str:
    versions = ["latest"] + [v.strip() for v in historic if v.strip()]

    version_pages: dict[str, dict[str, str]] = {}
    for v in versions:
        if v == "latest":
            version_pages[v] = {"report": "report.html", "all": "all.html"}
        else:
            d = _safe(v)
            version_pages[v] = {
                "report": f"historic_{d}/report.html",
                "all": f"historic_{d}/all.html",
            }

    nav_version_tabs = "\n".join(
        f'      <a class="tab" data-version="{v}" href="#">{"Latest" if v == "latest" else v}</a>' for v in versions
    )
    third_party_tab_html = '      <a class="tab" data-fixed="third_party" href="#">Third Party</a>'
    # A link back to the front page once this navigator is served at /ocudu-ci. Off by default.
    home_tab_html = f'      <a class="tab home" href="{html_escape(home, quote=True)}">Home</a>\n' if home else ""

    versions_js = json.dumps(versions)
    version_pages_js = json.dumps(version_pages)

    return f"""\
<!--
SPDX-FileCopyrightText: Copyright (C) 2021-2026 Software Radio Systems Limited
SPDX-License-Identifier: BSD-3-Clause-Open-MPI
-->

<!DOCTYPE html>
<html lang="en">

<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>Test Reports</title>
  <style>
    *, *::before, *::after {{ box-sizing: border-box; margin: 0; padding: 0; }}
    html, body {{ height: 100%; overflow: hidden; }}
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: #0f172a; color: #e2e8f0; display: flex; flex-direction: column; }}
    nav {{ display: flex; align-items: center; gap: 6px; padding: 10px 16px; background: #1e293b; border-bottom: 1px solid #334155; flex-shrink: 0; }}
    .nav-left {{ display: flex; gap: 6px; flex: 1; flex-wrap: wrap; }}
    .nav-right {{ display: flex; gap: 6px; flex-shrink: 0; }}
    .subnav {{ display: flex; gap: 6px; padding: 6px 16px; background: #0f172a; border-bottom: 1px solid #1e293b; flex-shrink: 0; }}
    .subnav.hidden {{ display: none; }}
    .tab {{ padding: 7px 22px; border-radius: 20px; font-size: .85em; font-weight: 600; text-decoration: none; color: #94a3b8; background: #0f172a; border: 1px solid #334155; transition: color .12s, border-color .12s, background .12s; cursor: pointer; }}
    .tab:hover {{ color: #e2e8f0; border-color: #94a3b8; }}
    .tab.active {{ color: #e0a82e; border-color: #e0a82e; background: rgba(224, 168, 46, .08); }}
    .subtab {{ padding: 4px 16px; border-radius: 20px; font-size: .80em; font-weight: 600; text-decoration: none; color: #94a3b8; background: transparent; border: 1px solid #334155; transition: color .12s, border-color .12s, background .12s; cursor: pointer; }}
    .subtab:hover {{ color: #e2e8f0; border-color: #94a3b8; }}
    .subtab.active {{ color: #e0a82e; border-color: #e0a82e; background: rgba(224, 168, 46, .08); }}
    iframe {{ flex: 1; width: 100%; border: none; display: block; }}
  </style>
</head>

<body>
  <nav>
    <div class="nav-left">
{home_tab_html}{nav_version_tabs}
{third_party_tab_html}
      <a class="tab" data-fixed="history" href="#">History</a>
    </div>
    <div class="nav-right">
      <a class="tab" data-fixed="features" href="#">Features</a>
      <a class="tab" data-fixed="tifg" href="#">TIFG Test Plan</a>
      <a class="tab" data-fixed="wg11" href="#">WG11 Test Plan</a>
    </div>
  </nav>
  <div class="subnav hidden" id="subnav">
    <a class="subtab" data-sub="report" href="#">Test Report</a>
    <a class="subtab" data-sub="all" href="#">All Tests</a>
  </div>
  <iframe id="frame"></iframe>

  <script>
    (function () {{
      var VERSIONS = {versions_js};
      var VERSION_PAGES = {version_pages_js};
      var FIXED_PAGES = {{
        features: 'feature_list.html',
        tifg: 'tifg_report.html',
        wg11: 'wg11_report.html',
        third_party: 'third_party.html',
        history: 'about:blank'
      }};

      var frame   = document.getElementById('frame');
      var subnav  = document.getElementById('subnav');
      var vTabs   = document.querySelectorAll('[data-version]');
      var fTabs   = document.querySelectorAll('[data-fixed]');
      var sTabs   = document.querySelectorAll('[data-sub]');

      function parseHash(hash) {{
        var h = (hash || '').replace(/^#/, '');
        if (!h) return {{ type: 'version', version: 'latest', sub: 'report' }};
        if (FIXED_PAGES[h]) return {{ type: 'fixed', key: h }};
        var parts   = h.split('/');
        var version = parts[0];
        var sub     = parts[1] === 'all' ? 'all' : 'report';
        if (VERSION_PAGES[version]) return {{ type: 'version', version: version, sub: sub }};
        return {{ type: 'version', version: 'latest', sub: 'report' }};
      }}

      function activate(state) {{
        // Clear srcdoc so frame.src works again when leaving History
        frame.removeAttribute('srcdoc');
        if (state.type === 'fixed') {{
          subnav.classList.add('hidden');
          vTabs.forEach(function (t) {{ t.classList.remove('active'); }});
          fTabs.forEach(function (t) {{ t.classList.toggle('active', t.dataset.fixed === state.key); }});
          sTabs.forEach(function (t) {{ t.classList.remove('active'); }});
          if (state.key === 'history') {{
            loadHistory();
          }} else {{
            frame.src = FIXED_PAGES[state.key];
          }}
        }} else {{
          subnav.classList.remove('hidden');
          vTabs.forEach(function (t) {{ t.classList.toggle('active', t.dataset.version === state.version); }});
          fTabs.forEach(function (t) {{ t.classList.remove('active'); }});
          sTabs.forEach(function (t) {{ t.classList.toggle('active', t.dataset.sub === state.sub); }});
          frame.src = VERSION_PAGES[state.version][state.sub];
        }}
      }}

      vTabs.forEach(function (tab) {{
        tab.addEventListener('click', function (e) {{
          e.preventDefault();
          var version = tab.dataset.version;
          var cur = parseHash(location.hash);
          var sub = cur.type === 'version' ? cur.sub : 'report';
          var h = '#' + version + '/' + sub;
          if (location.hash !== h) location.hash = h; else activate({{ type: 'version', version: version, sub: sub }});
        }});
      }});

      fTabs.forEach(function (tab) {{
        tab.addEventListener('click', function (e) {{
          e.preventDefault();
          var key = tab.dataset.fixed;
          var h = '#' + key;
          if (location.hash !== h) location.hash = h; else activate({{ type: 'fixed', key: key }});
        }});
      }});

      sTabs.forEach(function (tab) {{
        tab.addEventListener('click', function (e) {{
          e.preventDefault();
          var sub = tab.dataset.sub;
          var cur = parseHash(location.hash);
          var version = cur.type === 'version' ? cur.version : 'latest';
          var h = '#' + version + '/' + sub;
          if (location.hash !== h) location.hash = h; else activate({{ type: 'version', version: version, sub: sub }});
        }});
      }});

      window.addEventListener('hashchange', function () {{ activate(parseHash(location.hash)); }});
      activate(parseHash(location.hash));

      /* Deep-link bridge: called by the History comparison surfaces to jump to
         a specific test case. Stays inside the index navigator (keeps the top
         nav bar) by switching the frame to the Latest/All Tests view and
         loading all.html#<anchor> in a single assignment, so all.js sees the
         hash at load time and runs focusAnchor (reveal, scroll, highlight). We
         set the tab state directly and keep the top-level hash in sync with
         replaceState, rather than routing through the hash/activate round-trip
         which would reset frame.src without the anchor and race the load. */
      window.ocuduJumpToTest = function (anchor) {{
        if (!anchor) return;
        // Reflect the Latest / All Tests selection in the nav chrome.
        subnav.classList.remove('hidden');
        vTabs.forEach(function (t) {{ t.classList.toggle('active', t.dataset.version === 'latest'); }});
        fTabs.forEach(function (t) {{ t.classList.remove('active'); }});
        sTabs.forEach(function (t) {{ t.classList.toggle('active', t.dataset.sub === 'all'); }});
        frame.removeAttribute('srcdoc');
        var target = VERSION_PAGES['latest']['all'] + '#' + anchor;
        var samePage = false;
        try {{
          samePage = frame.contentWindow &&
            frame.contentWindow.location.pathname.indexOf(VERSION_PAGES['latest']['all']) !== -1;
        }} catch (e) {{ samePage = false; }}
        if (samePage) {{
          // Already on all.html: move the hash (clear first to force a change).
          try {{
            frame.contentWindow.location.hash = '';
            frame.contentWindow.location.hash = anchor;
          }} catch (e) {{ frame.src = target; }}
        }} else {{
          // Single assignment: the hash is present at load so all.js focuses it.
          frame.src = target;
        }}
        // Keep the top-level hash in sync WITHOUT invoking activate (which would
        // reset frame.src to a hash-less all.html and drop the anchor).
        if (location.hash !== '#latest/all') {{
          history.replaceState(null, '', '#latest/all');
        }}
      }};

      /* ── History tab ─────────────────────────────────────── */
      var FAIL = {{ failed:1, error:1 }};
      var CSS = '*{{box-sizing:border-box;margin:0;padding:0}}'
        + 'body{{background:linear-gradient(180deg,#0f172a 0%,#0c1220 100%);color:#e2e8f0;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;padding:24px;min-height:100vh}}'
        + 'select,button{{font-family:inherit}}'
        + '.tl{{position:relative;padding-left:28px;margin-bottom:24px;max-height:400px;overflow-y:auto}}'
        + '.tl::before{{content:"";position:absolute;left:5px;top:8px;bottom:8px;width:2px;background:#334155}}'
        + '.tl-entry{{position:relative;padding:8px 0 12px 0;display:block;text-decoration:none;color:#e2e8f0;font-size:.85em}}'
        + '.tl-entry:hover .tl-content{{background:#263448}}'
        + '.tl-dot{{position:absolute;left:-24px;top:12px;width:10px;height:10px;border-radius:50%;background:#334155;border:2px solid #0f172a}}'
        + '.tl-dot.latest{{background:#e0a82e}}'
        + '.tl-content{{padding:6px 12px;border-radius:6px;transition:background .12s}}'
        + '.tl-date{{font-weight:700;color:#e2e8f0;margin-right:8px}}'
        + '.tl-pid{{color:#64748b;font-family:"JetBrains Mono","Fira Code",monospace;font-size:.88em;margin-left:8px}}'
        + '.tl-label{{background:#334155;color:#e0a82e;border-radius:10px;padding:1px 8px;font-size:.82em;margin-left:8px}}'
        + '.tl-stats{{color:#94a3b8;font-size:.88em;margin-top:2px}}'
        + '.hero-panel{{background:#1e293b;border:1px solid #334155;border-left:4px solid #e0a82e;border-radius:8px;padding:20px 24px;margin-bottom:20px}}'
        + '.hero-stats{{display:flex;gap:28px;flex-wrap:wrap;align-items:baseline}}'
        + '.hero-stat{{background:none;border:none;padding:0;font-family:inherit;cursor:pointer;text-align:left;border-radius:4px}}'
        + '.hero-stat[disabled]{{opacity:.4;cursor:default}}'
        + '.hero-stat.selected{{outline:2px solid #e0a82e;outline-offset:4px}}'
        + '.hero-val{{font-size:1.6em;font-weight:800;line-height:1}}'
        + '.hero-lbl{{font-size:.7em;text-transform:uppercase;letter-spacing:.06em;color:#94a3b8;display:block;margin-top:2px}}';

      function loadHistory() {{
        frame.srcdoc = '<!DOCTYPE html><html><head><meta charset="utf-8"><style>' + CSS + '</style></head><body><p style="color:#94a3b8;padding:40px;text-align:center">Loading history\u2026</p></body></html>';
        fetch('runs.json')
          .then(function(r) {{ if (!r.ok) throw new Error(r.status); return r.json(); }})
          .then(function(data) {{ renderHistoryPage(data.runs || []); }})
          .catch(function() {{ renderHistoryPage([]); }});
      }}

      function renderHistoryPage(runs) {{
        var html = '<!DOCTYPE html><html><head><meta charset="utf-8"><style>' + CSS + '</style></head><body>';
        html += '<h2 style="margin-bottom:20px;font-size:1.3em;font-weight:700">History</h2>';

        /* ── Compare picker (top) ────────────────────────── */
        html += '<h3 style="margin-bottom:10px;font-size:.88em;color:#94a3b8;text-transform:uppercase;letter-spacing:.06em">Compare Two Runs</h3>';
        html += renderComparePicker(runs);

        /* ── Latest vs Previous comparison ───────────────── */
        html += '<h3 style="margin:28px 0 10px;font-size:.88em;color:#94a3b8;text-transform:uppercase;letter-spacing:.06em">Latest vs Previous</h3>';
        html += '<div id="comparison-slot" style="margin-bottom:32px"><p style="color:#64748b;font-size:.9em">Loading comparison\u2026</p></div>';

        /* ── Trends chart ────────────────────────────────── */
        html += '<h3 style="margin:28px 0 10px;font-size:.88em;color:#94a3b8;text-transform:uppercase;letter-spacing:.06em">Trends</h3>';
        html += renderTrendsSection(runs);

        /* ── Run History timeline ─────────────────────────── */
        html += '<h3 style="margin:28px 0 10px;font-size:.88em;color:#94a3b8;text-transform:uppercase;letter-spacing:.06em">Archived Runs</h3>';
        html += renderRunList(runs);

        html += '<scr' + 'ipt>' + comparisonLoaderJS() + '</scr' + 'ipt>';
        html += '</body></html>';
        frame.srcdoc = html;

        // Attach compare handler after srcdoc renders
        setTimeout(function() {{
          var inner = frame.contentDocument;
          if (!inner) return;
          var btn = inner.getElementById('cmp-go');
          if (!btn) return;
          btn.addEventListener('click', function() {{
            var bp = inner.getElementById('cmp-base').value;
            var hp = inner.getElementById('cmp-head').value;
            var res = inner.getElementById('cmp-result');
            if (!bp || !hp) {{ alert('Select both runs.'); return; }}
            if (bp === hp) {{ alert('Pick two different runs.'); return; }}
            var swapped = false;
            if (parseInt(bp, 10) > parseInt(hp, 10)) {{
              var tmp = bp; bp = hp; hp = tmp; swapped = true;
            }}
            res.innerHTML = '<p style="color:#94a3b8">Comparing\u2026</p>';
            Promise.all([
              fetch('runs/' + bp + '/results.json').then(function(r) {{ return r.ok ? r.json() : null; }}),
              fetch('runs/' + hp + '/results.json').then(function(r) {{ return r.ok ? r.json() : null; }})
            ]).then(function(p) {{
              var base = p[0], head = p[1];
              if (!base || !head) {{ res.innerHTML = '<p style="color:#f87171">Could not load comparison data for one of the selected runs. Only the newest runs and release runs are kept on this page.</p>'; return; }}
              function flat(d) {{
                var m = {{}}, legacy = (d.schema_version || 1) < 2;
                (d.suites||[]).forEach(function(s) {{
                  (s.tests||[]).forEach(function(t) {{
                    var k = legacy ? 'ocudu-ci/' + s.name + '/' + t.key : t.key;
                    m[k] = t;
                  }});
                }});
                return m;
              }}
              var bm = flat(base), hm = flat(head), ak = {{}};
              Object.keys(bm).forEach(function(k) {{ ak[k] = 1; }});
              Object.keys(hm).forEach(function(k) {{ ak[k] = 1; }});
              var regs=[], fixes=[], nf=[], np=[], rem=[], unchanged=0;
              Object.keys(ak).sort().forEach(function(k) {{
                var b = bm[k], h = hm[k];
                var sb = b ? b.status : null, sh = h ? h.status : null;
                var anchor = (h && h.anchor) || (b && b.anchor) || '';
                if (!b && (sh === 'failed' || sh === 'error')) nf.push({{key:k, head:sh, anchor:anchor}});
                else if (!b && sh === 'passed') np.push({{key:k, head:sh, anchor:anchor}});
                else if (!b) np.push({{key:k, head:sh, anchor:anchor}});
                else if (!h) rem.push({{key:k, base:sb, anchor:''}});
                else if (sb === sh) {{ unchanged++; }}
                else if ((sh === 'failed' || sh === 'error') && sb !== 'failed' && sb !== 'error') regs.push({{key:k, base:sb, head:sh, anchor:anchor}});
                else if (sh === 'passed' && (sb === 'failed' || sb === 'error')) fixes.push({{key:k, base:sb, head:sh, anchor:anchor}});
                else {{ unchanged++; }}
              }});
              function pill(s) {{
                var c = (s === 'failed' || s === 'error') ? '#f87171' : s === 'passed' ? '#6bcb77' : '#fb923c';
                return '<span style="color:' + c + ';font-weight:600">' + s + '</span>';
              }}
              function keyCell(i) {{
                var key = i.key.replace(/</g, '&lt;');
                if (!i.anchor) return '<span style="font-family:monospace;font-size:.85em">' + key + '</span>';
                return '<a href="#" data-anchor="' + i.anchor + '" class="tc-jump" '
                  + 'style="font-family:monospace;font-size:.85em;color:#e0a82e;text-decoration:none">' + key + '</a>';
              }}
              function sect(cls, title, items, color) {{
                if (!items.length) return '';
                var rows = items.map(function(i) {{
                  var detail = (i.base ? pill(i.base) + ' \u2192 ' : '') + (i.head ? pill(i.head) : '<span style="color:#64748b">removed</span>');
                  return '<tr class="cmp-prow" data-key="' + i.key.toLowerCase().replace(/"/g, '') + '" style="border-top:1px solid #1e293b"><td style="padding:6px 10px">' + keyCell(i) + '</td><td style="padding:6px 10px">' + detail + '</td></tr>';
                }}).join('');
                return '<details open class="cmp-sect" data-sect="' + cls + '" style="margin-bottom:10px;background:#1e293b;border:1px solid #334155;border-radius:8px;overflow:hidden">'
                  + '<summary style="padding:10px 16px;cursor:pointer;font-weight:600;border-left:4px solid ' + color + '">' + title
                  + ' <span style="background:#0f172a;border-radius:12px;padding:2px 10px;font-size:.82em;margin-left:8px">' + items.length + '</span>'
                  + '</summary><table style="width:100%;border-collapse:collapse;font-size:.85em">' + rows + '</table></details>';
              }}
              // Hero stats — inline numbers, not card grid
              function heroStat(cls, count, label, color) {{
                var clickable = count > 0;
                return '<button class="hero-stat" data-sect="' + cls + '"'
                  + (clickable ? '' : ' disabled')
                  + '><span class="hero-val" style="color:' + (count ? color : '#64748b') + '">' + count + '</span>'
                  + '<span class="hero-lbl">' + label + '</span></button>';
              }}
              var noteHtml = swapped
                ? '<p style="color:#fb923c;font-size:.82em;margin-bottom:10px">Runs were in the wrong order \u2014 swapped automatically.</p>'
                : '';
              var h = noteHtml
                + '<div class="hero-panel"><div class="hero-stats">'
                + heroStat('regs', regs.length, 'Regressions', '#f87171')
                + heroStat('fixes', fixes.length, 'Fixes', '#6bcb77')
                + heroStat('nf', nf.length, 'New Failures', '#f87171')
                + heroStat('np', np.length, 'New Passes', '#6bcb77')
                + heroStat('rem', rem.length, 'Removed', '#fb923c')
                + '</div></div>'
                + '<input type="text" id="cmp-prow-search" placeholder="Filter tests\u2026" '
                + 'style="width:100%;max-width:360px;padding:8px 12px;margin-bottom:14px;background:#0f172a;color:#e2e8f0;border:1px solid #334155;border-radius:6px;font-size:.85em">'
                + sect('regs', 'Regressions', regs, '#f87171') + sect('fixes', 'Fixes', fixes, '#6bcb77')
                + sect('nf', 'New Failures', nf, '#f87171') + sect('np', 'New Passes', np, '#6bcb77')
                + sect('rem', 'Removed', rem, '#fb923c');
              if (!regs.length && !fixes.length && !nf.length && !np.length && !rem.length) {{
                h += '<p style="color:#94a3b8;text-align:center;padding:20px">No differences found. ' + unchanged + ' tests unchanged.</p>';
              }}
              res.innerHTML = '<h4 style="margin-bottom:12px;font-size:.95em">Pipeline ' + bp + ' \u2192 ' + hp + '</h4>' + h;

              // Wire hero stat filters
              var activeSect = null;
              var hstats = res.querySelectorAll('.hero-stat[data-sect]:not([disabled])');
              var sects = res.querySelectorAll('.cmp-sect');
              hstats.forEach(function(c) {{
                c.addEventListener('click', function() {{
                  var target = this.getAttribute('data-sect');
                  if (activeSect === target) {{
                    activeSect = null;
                    hstats.forEach(function(x) {{ x.classList.remove('selected'); }});
                    sects.forEach(function(s) {{ s.style.display = ''; }});
                  }} else {{
                    activeSect = target;
                    hstats.forEach(function(x) {{ x.classList.remove('selected'); }});
                    this.classList.add('selected');
                    sects.forEach(function(s) {{ s.style.display = (s.getAttribute('data-sect') === target) ? '' : 'none'; }});
                  }}
                }});
              }});

              // Wire search over result rows
              var search = res.querySelector('#cmp-prow-search');
              if (search) {{
                search.addEventListener('input', function() {{
                  var q = this.value.toLowerCase();
                  res.querySelectorAll('.cmp-prow').forEach(function(row) {{
                    var k = row.getAttribute('data-key') || '';
                    row.style.display = k.indexOf(q) !== -1 ? '' : 'none';
                  }});
                }});
              }}

              // Wire test-name deep-links
              res.querySelectorAll('.tc-jump[data-anchor]').forEach(function(a) {{
                a.addEventListener('click', function(e) {{
                  e.preventDefault();
                  var anchor = this.getAttribute('data-anchor');
                  if (parent && parent.ocuduJumpToTest) parent.ocuduJumpToTest(anchor);
                }});
              }});
            }}).catch(function() {{ res.innerHTML = '<p style="color:#f87171">Comparison failed.</p>'; }});
          }});
        }}, 100);
      }}

      /* ── Trends ────────────────────────────────────────── */
      function renderTrendsSection(runs) {{
        var data = runs.slice().reverse().filter(function(r) {{ return r.totals && r.totals.tests; }});
        if (data.length < 2) return '<p style="color:#64748b;font-size:.9em;margin-bottom:24px">Not enough runs for a trends chart (need at least 2).</p>';
        var maxTests = Math.max.apply(null, data.map(function(r) {{ return r.totals.tests; }}));
        var W = 800, H = 300, PAD = 50, RIGHT = 20, TOP = 20;
        var chartW = W - PAD - RIGHT, chartH = H - TOP - 40;
        function x(i) {{ return PAD + (i / (data.length - 1)) * chartW; }}
        function y(v) {{ return TOP + chartH - (v / maxTests) * chartH; }}
        function line(vals, color) {{
          return '<polyline points="' + vals.map(function(v,i){{ return x(i)+','+y(v); }}).join(' ') + '" fill="none" stroke="' + color + '" stroke-width="2" stroke-linejoin="round"/>';
        }}
        function dots(vals, color) {{
          return vals.map(function(v,i){{ return '<circle cx="'+x(i)+'" cy="'+y(v)+'" r="3.5" fill="'+color+'"><title>'+v+'</title></circle>'; }}).join('');
        }}
        var passed = data.map(function(r){{ return r.totals.passed||0; }});
        var failed = data.map(function(r){{ return r.totals.failed||0; }});
        var skipped = data.map(function(r){{ return r.totals.skipped||0; }});
        var total = data.map(function(r){{ return r.totals.tests||0; }});
        var yLabels = '', step = Math.max(1, Math.ceil(maxTests/5));
        for (var t = 0; t <= maxTests; t += step) {{
          yLabels += '<text x="'+(PAD-8)+'" y="'+(y(t)+4)+'" text-anchor="end" fill="#64748b" font-size="11">'+t+'</text>';
          yLabels += '<line x1="'+PAD+'" y1="'+y(t)+'" x2="'+(W-RIGHT)+'" y2="'+y(t)+'" stroke="#263448"/>';
        }}
        var xLabels = data.map(function(r,i) {{
          var d = r.generated_at ? new Date(r.generated_at) : null;
          var lb = d ? (d.getDate()+'/'+(d.getMonth()+1)) : ('R'+(i+1));
          return '<text x="'+x(i)+'" y="'+(H-8)+'" text-anchor="middle" fill="#64748b" font-size="10">'+lb+'</text>';
        }}).join('');
        var svg = '<svg viewBox="0 0 '+W+' '+H+'" xmlns="http://www.w3.org/2000/svg" style="width:100%;max-width:900px;height:auto;margin-bottom:16px">'
          + '<defs>'
          + '<linearGradient id="gPass" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#6bcb77" stop-opacity="0.25"/><stop offset="100%" stop-color="#6bcb77" stop-opacity="0"/></linearGradient>'
          + '<linearGradient id="gFail" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#ef4444" stop-opacity="0.2"/><stop offset="100%" stop-color="#ef4444" stop-opacity="0"/></linearGradient>'
          + '</defs>'
          + yLabels + xLabels;
        // Area fills under pass and fail lines
        var baseline = TOP + chartH;
        var passArea = passed.map(function(v,i){{ return x(i)+','+y(v); }}).join(' ');
        var failArea = failed.map(function(v,i){{ return x(i)+','+y(v); }}).join(' ');
        svg += '<polygon points="'+x(0)+','+baseline+' '+passArea+' '+x(data.length-1)+','+baseline+'" fill="url(#gPass)"/>';
        svg += '<polygon points="'+x(0)+','+baseline+' '+failArea+' '+x(data.length-1)+','+baseline+'" fill="url(#gFail)"/>';
        svg += line(total,'#64748b') + line(passed,'#6bcb77') + line(failed,'#f87171') + line(skipped,'#fb923c')
          + dots(total,'#64748b') + dots(passed,'#6bcb77') + dots(failed,'#f87171') + dots(skipped,'#fb923c')
          + '</svg>';
        var legend = '<div style="display:flex;gap:16px;margin-bottom:10px;font-size:.82em;flex-wrap:wrap">'
          + '<span><span style="color:#64748b">\\u2014</span> Total</span>'
          + '<span><span style="color:#6bcb77">\\u2014</span> Passed</span>'
          + '<span><span style="color:#f87171">\\u2014</span> Failed</span>'
          + '<span><span style="color:#fb923c">\\u2014</span> Skipped</span></div>';
        var rows = data.slice().reverse().map(function(r) {{
          var tt = r.totals, rate = tt.tests ? ((tt.passed/tt.tests)*100).toFixed(1) : '0.0';
          var pid = r.pipeline_id||'?';
          var lbl = r.label ? ' <span style="background:#334155;color:#e0a82e;border-radius:10px;padding:1px 7px;font-size:.85em">'+r.label.replace(/</g,'&lt;')+'</span>' : '';
          var d = r.generated_at ? new Date(r.generated_at).toLocaleDateString('en-GB',{{day:'2-digit',month:'short'}}) : '';
          var rc = parseFloat(rate)>=95 ? '#e0a82e' : parseFloat(rate)>=80 ? '#fb923c' : '#f87171';
          return '<tr style="border-top:1px solid #1e293b"><td style="padding:5px 10px;font-family:monospace;font-size:.88em;color:#94a3b8">'+pid+lbl+'</td><td style="padding:5px 10px">'+d+'</td><td style="padding:5px 10px;color:#6bcb77">'+tt.passed+'</td><td style="padding:5px 10px;color:#f87171">'+tt.failed+'</td><td style="padding:5px 10px;color:#fb923c">'+tt.skipped+'</td><td style="padding:5px 10px">'+tt.tests+'</td><td style="padding:5px 10px;font-weight:700;color:'+rc+'">'+rate+'%</td></tr>';
        }}).join('');
        var table = '<table style="width:100%;border-collapse:collapse;font-size:.82em;background:#1e293b;border:1px solid #334155;border-radius:8px;overflow:hidden;margin-bottom:24px">'
          + '<thead><tr style="background:#0f172a"><th style="padding:6px 10px;text-align:left;color:#94a3b8;font-size:.8em;text-transform:uppercase;letter-spacing:.04em">Pipeline</th><th style="padding:6px 10px;text-align:left;color:#94a3b8;font-size:.8em;text-transform:uppercase;letter-spacing:.04em">Date</th><th style="padding:6px 10px;text-align:left;color:#94a3b8;font-size:.8em;text-transform:uppercase;letter-spacing:.04em">Pass</th><th style="padding:6px 10px;text-align:left;color:#94a3b8;font-size:.8em;text-transform:uppercase;letter-spacing:.04em">Fail</th><th style="padding:6px 10px;text-align:left;color:#94a3b8;font-size:.8em;text-transform:uppercase;letter-spacing:.04em">Skip</th><th style="padding:6px 10px;text-align:left;color:#94a3b8;font-size:.8em;text-transform:uppercase;letter-spacing:.04em">Total</th><th style="padding:6px 10px;text-align:left;color:#94a3b8;font-size:.8em;text-transform:uppercase;letter-spacing:.04em">Rate</th></tr></thead>'
          + '<tbody>' + rows + '</tbody></table>';
        return legend + svg + table;
      }}

      /* ── Run list (vertical timeline) ──────────────────── */
      function miniRing(passed, total) {{
        if (!total) return '';
        var pct = passed / total * 100;
        var r = 10, c = 3.14159 * 2 * r, filled = c * pct / 100, gap = c - filled;
        var color = pct >= 80 ? '#6bcb77' : pct >= 50 ? '#fb923c' : '#ef4444';
        return '<svg width="28" height="28" viewBox="0 0 28 28" style="flex-shrink:0;vertical-align:middle;margin-right:6px">'
          + '<circle cx="14" cy="14" r="'+r+'" fill="none" stroke="#334155" stroke-width="3" opacity="0.4"/>'
          + '<circle cx="14" cy="14" r="'+r+'" fill="none" stroke="'+color+'" stroke-width="3" '
          + 'stroke-dasharray="'+filled.toFixed(1)+' '+gap.toFixed(1)+'" stroke-linecap="round" '
          + 'transform="rotate(-90 14 14)"/>'
          + '<text x="14" y="14" text-anchor="middle" dominant-baseline="central" fill="'+color+'" font-size="7" font-weight="800">'+Math.round(pct)+'</text>'
          + '</svg>';
      }}

      function renderRunList(runs) {{
        if (!runs.length) return '<p style="color:#64748b;font-size:.9em;margin-bottom:24px">No archived runs found.</p>';
        // CI unpacks the full report (report.html + logs) only for the most
        // recent FULL_RUNS; older runs have comparison data (results.json) but
        // no browsable report, so only link the ones that can actually open.
        var FULL_RUNS = 5;
        var items = runs.map(function(run, idx) {{
          var pid = run.pipeline_id || run.package_version || '?';
          var date = run.generated_at ? new Date(run.generated_at).toLocaleDateString('en-GB',{{day:'2-digit',month:'short',year:'numeric'}}) : 'Unknown';
          var time = run.generated_at ? new Date(run.generated_at).toLocaleTimeString('en-GB',{{hour:'2-digit',minute:'2-digit'}}) : '';
          var label = run.label ? '<span class="tl-label">'+run.label.replace(/</g,'&lt;')+'</span>' : '';
          var t = run.totals || {{}};
          var ring = miniRing(t.passed||0, t.tests||0);
          var stats = t.tests ? '<span style="color:#6bcb77">'+(t.passed||0)+'p</span> <span style="color:#f87171">'+(t.failed||0)+'f</span> <span style="color:#fb923c">'+(t.skipped||0)+'s</span> / '+t.tests : '';
          var browsable = run.has_report !== undefined ? run.has_report : idx < FULL_RUNS;
          var hasData = run.has_results !== false;
          var inner = '<span class="tl-dot'+(idx===0?' latest':'')+'"></span>'
            + '<div class="tl-content">'
            + '<div style="display:flex;align-items:center">'+ring+'<span class="tl-date">'+date+'</span> <span style="color:#64748b;font-size:.85em">'+time+'</span>'+label+'<span class="tl-pid">#'+pid+'</span>'
            + (browsable ? '' : '<span style="color:#64748b;font-size:.72em;margin-left:8px">' + (hasData ? '(comparison only)' : '(totals only)') + '</span>')
            + '</div>'
            + (stats ? '<div class="tl-stats" style="padding-left:34px">'+stats+'</div>' : '')
            + '</div>';
          if (browsable) {{
            return '<a href="runs/'+pid+'/report.html" target="_blank" class="tl-entry">'+inner+'</a>';
          }}
          return '<div class="tl-entry" style="cursor:default">'+inner+'</div>';
        }}).join('');
        return '<div class="tl">' + items + '</div>';
      }}

      /* ── Compare picker ────────────────────────────────── */
      function renderComparePicker(runs) {{
        if (runs.length < 2) return '<p style="color:#64748b;font-size:.9em">Need at least 2 archived runs to compare.</p>';
        var avail = runs.filter(function(r) {{ return r.has_results !== false; }});
        if (avail.length < 2) return '<p style="color:#64748b;font-size:.9em">Need at least 2 archived runs to compare.</p>';
        var sorted = avail.slice().sort(function(a, b) {{
          return (parseInt(b.pipeline_id||b.package_version||0,10)) - (parseInt(a.pipeline_id||a.package_version||0,10));
        }});
        var headDefault = sorted[0].pipeline_id || sorted[0].package_version;
        var baseDefault = sorted[1].pipeline_id || sorted[1].package_version;
        function optsFor(selectedPid) {{
          return '<option value="">Select a run\u2026</option>' + sorted.map(function(r) {{
            var pid = r.pipeline_id || r.package_version || '?';
            var d = r.generated_at ? new Date(r.generated_at).toLocaleDateString('en-GB',{{day:'2-digit',month:'short'}}) : '';
            var sel = (String(pid) === String(selectedPid)) ? ' selected' : '';
            var lbl = r.label ? ' ' + r.label : '';
            return '<option value="'+pid+'"'+sel+'>'+(d ? d : '')+lbl+' #'+pid+'</option>';
          }}).join('');
        }}
        var sel = 'style="width:100%;max-width:280px;padding:7px 10px;background:#0f172a;color:#e2e8f0;border:1px solid #334155;border-radius:6px;font-size:.85em"';
        return '<div style="display:flex;gap:12px;align-items:end;flex-wrap:wrap;margin-bottom:20px">'
          + '<div><label style="display:block;font-size:.72em;color:#94a3b8;margin-bottom:3px;text-transform:uppercase;letter-spacing:.05em">Base (older)</label><select id="cmp-base" '+sel+'>'+optsFor(baseDefault)+'</select></div>'
          + '<div><label style="display:block;font-size:.72em;color:#94a3b8;margin-bottom:3px;text-transform:uppercase;letter-spacing:.05em">Head (newer)</label><select id="cmp-head" '+sel+'>'+optsFor(headDefault)+'</select></div>'
          + '<button id="cmp-go" style="padding:8px 22px;background:#e0a82e;color:#0f172a;border:none;border-radius:6px;font-weight:700;font-size:.85em;cursor:pointer">Compare</button>'
          + '</div><div id="cmp-result"></div>';
      }}

      /* ── JS for loading comparison.html into the slot ── */
      function comparisonLoaderJS() {{
        return 'fetch("comparison.html").then(function(r){{'
          + 'if(!r.ok)throw new Error(r.status);return r.text()}}).then(function(t){{'
          + 'var s=document.getElementById("comparison-slot");'
          + 'var f=document.createElement("iframe");'
          + 'f.style.cssText="width:100%;border:none;display:block";'
          + 'f.scrolling="no";'
          + 'f.onload=function(){{try{{'
          + 'var d=f.contentDocument;'
          + 'if(d&&d.body){{d.body.style.margin="0";d.body.style.minHeight="0";'
          + 'if(d.documentElement){{d.documentElement.style.minHeight="0";}}'
          + 'var resize=function(){{f.style.height=(d.body.scrollHeight+2)+"px";}};'
          + 'resize();setTimeout(resize,100);'
          + 'if(window.ResizeObserver){{new ResizeObserver(resize).observe(d.body);}}'
          + '}}}}catch(e){{f.style.minHeight="500px";}}}};'
          + 'f.srcdoc=t;s.innerHTML="";s.appendChild(f)'
          + '}}).catch(function(){{'
          + 'var s=document.getElementById("comparison-slot");'
          + 'if(s){{s.innerHTML="";'
          + 'var p=document.createElement("p");'
          + 'p.style.color="#64748b";p.style.fontSize=".9em";'
          + 'p.textContent="No comparison available yet (generated after the second run).";'
          + 's.appendChild(p);}}'
          + '}});';
      }}

    }}());
  </script>
</body>

</html>
"""


def _main() -> None:
    parser = argparse.ArgumentParser(description="Generate test-report index.html")
    parser.add_argument(
        "--historic",
        nargs="*",
        default=[],
        metavar="VERSION",
        help="Historic version labels to include (e.g. 26.04 26.03)",
    )
    parser.add_argument(
        "--home",
        default="",
        metavar="URL",
        help="Add a Home link to this URL (the front page), for when this page is served at /ocudu-ci",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="Output file path (default: stdout)",
    )
    args = parser.parse_args()

    html = _generate(args.historic or [], home=args.home)

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(html, encoding="utf-8")
    else:
        sys.stdout.write(html)


if __name__ == "__main__":
    _main()
