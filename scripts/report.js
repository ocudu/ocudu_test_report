// SPDX-FileCopyrightText: Copyright (C) 2021-2026 Software Radio Systems Limited
// SPDX-FileCopyrightText: Copyright (C) 2026 OCUDU contributors
// SPDX-License-Identifier: BSD-3-Clause-Open-MPI

(function () {
  const STATUS_ORDER = { untested: 0, skipped: 1, failed: 2, partial: 3, passed: 4 };
  const FAILURE_STATUSES = new Set(['failed', 'partial']);
  // Same icons as _STATUS_ICONS in xunit_report.py.
  const STATUS_ICONS = { passed: '\u2713', failed: '\u2717', partial: '!', skipped: '\u2298', untested: '\u2014' };
  let sortCol = null, sortDir = 1;
  let savedStatusState = null;

  // Remember what the page was generated with, so choosing every lab again restores it.
  function storeOriginals() {
    document.querySelectorAll('#feature-table .feature-row').forEach(row => {
      row.dataset.origStatus = row.dataset.status;
      row.dataset.origFailed = row.dataset.failed;
      row.dataset.origPassed = row.dataset.passed;
      row.dataset.origSkipped = row.dataset.skipped;
    });
  }

  function setFeatureRow(row, status, n) {
    row.dataset.status = status;
    row.dataset.failed = n.failed;
    row.dataset.passed = n.passed;
    row.dataset.skipped = n.skipped;
    const badge = row.cells[1].querySelector('.badge');
    if (badge) {
      badge.className = 'badge ' + status;
      badge.textContent = STATUS_ICONS[status] + ' ' + status;
    }
    [[4, n.failed, 'num-failed'], [5, n.passed, 'num-passed'], [6, n.skipped, 'num-skipped']].forEach(([i, v, cls]) => {
      row.cells[i].textContent = v;
      row.cells[i].classList.toggle(cls, v > 0);
    });
  }

  // Recount every feature from the tests of the selected labs; `labs` is null for all of them.
  function applyLabFilter(labs) {
    document.querySelectorAll('#feature-table .feature-row').forEach(row => {
      row.querySelectorAll('.lab-status').forEach(chip => { chip.hidden = !!labs && !labs.has(chip.dataset.lab); });
      const exp = document.getElementById(row.dataset.expand);
      if (!exp) return; // no tests to recount
      const items = [...exp.querySelectorAll('.expand-body > [data-lab]')];
      items.forEach(el => { el.hidden = !!labs && !labs.has(el.dataset.lab); });
      if (!labs) {
        setFeatureRow(row, row.dataset.origStatus, {
          failed: +row.dataset.origFailed, passed: +row.dataset.origPassed, skipped: +row.dataset.origSkipped,
        });
        return;
      }
      const n = LabFilter.tally(items.map(el => ({ status: el.dataset.status, lab: el.dataset.lab })), labs);
      setFeatureRow(row, LabFilter.featureStatus(n.failed, n.passed, n.skipped), n);
    });
  }

  function cmp(a, b) {
    if (typeof a === 'number' && typeof b === 'number') return a - b;
    return String(a).localeCompare(String(b));
  }

  function cellValue(row, col) {
    switch (col) {
      case 'status':  return STATUS_ORDER[row.dataset.status] ?? 99;
      case 'fid':     return row.dataset.fid || '';
      case 'desc':    return row.cells[2].textContent.trim();
      case 'release': return row.dataset.release || '';
      case 'failed':  return +row.dataset.failed;
      case 'passed':  return +row.dataset.passed;
      case 'skipped': return +row.dataset.skipped;
      default:        return '';
    }
  }

  function reorder(rows) {
    const tbody = document.querySelector('#feature-table tbody');
    rows.forEach((row, i) => {
      row.classList.toggle('even', i % 2 === 0);
      row.classList.toggle('odd',  i % 2 !== 0);
      tbody.appendChild(row);
      const exp = document.getElementById(row.dataset.expand);
      if (exp) tbody.appendChild(exp);
    });
    document.querySelectorAll('#feature-table thead th').forEach(th => {
      th.classList.remove('sort-asc', 'sort-desc');
      if (sortCol && th.dataset.col === sortCol)
        th.classList.add(sortDir === 1 ? 'sort-asc' : 'sort-desc');
    });
  }

  function updateStats() {
    const seen = new Set();
    let tPassed = 0, tFailed = 0, tSkipped = 0;
    let fTotal = 0, fFailed = 0, fPassed = 0, fSkipped = 0;

    document.querySelectorAll('#feature-table .feature-row').forEach(row => {
      if (row.dataset.filteredOut === '1') return;

      fTotal++;
      const fstatus = row.dataset.status;
      if (fstatus === 'failed' || fstatus === 'partial') fFailed++;
      else if (fstatus === 'passed') fPassed++;
      else if (fstatus === 'skipped') fSkipped++;

      const exp = document.getElementById(row.dataset.expand);
      if (!exp) return;
      exp.querySelectorAll('.tc-row').forEach(tcRow => {
        const nameEl = tcRow.querySelector('.tc-name');
        if (!nameEl) return;
        // The same test run by two labs is two results; one the lab filter hides isn't counted.
        const holder = tcRow.closest('[data-lab]');
        if (holder && holder.hidden) return;
        const id = (holder ? holder.dataset.lab : '') + '|' + nameEl.textContent.trim();
        if (seen.has(id)) return;
        seen.add(id);
        const badge = tcRow.querySelector('.badge');
        if (!badge) return;
        const status = [...badge.classList].find(c => c !== 'badge');
        if (status === 'passed') tPassed++;
        else if (status === 'failed') tFailed++;
        else if (status === 'skipped') tSkipped++;
      });
    });

    document.getElementById('stat-fid-total').textContent   = fTotal;
    document.getElementById('stat-fid-failed').textContent  = fFailed;
    document.getElementById('stat-fid-passed').textContent  = fPassed;
    document.getElementById('stat-fid-skipped').textContent = fSkipped;

    document.getElementById('stat-tc-total').textContent   = tFailed + tPassed + tSkipped;
    document.getElementById('stat-tc-passed').textContent  = tPassed;
    document.getElementById('stat-tc-failed').textContent  = tFailed;
    document.getElementById('stat-tc-skipped').textContent = tSkipped;
  }

  function msGetSelected(wrapId) {
    const boxes = [...document.querySelectorAll(`#${wrapId} .ms-panel input`)];
    const checked = boxes.filter(b => b.checked).map(b => b.value);
    return checked.length === boxes.length ? null : new Set(checked);
  }

  function msUpdateLabel(wrapId) {
    const boxes = [...document.querySelectorAll(`#${wrapId} .ms-panel input`)];
    const checked = boxes.filter(b => b.checked);
    const label = document.querySelector(`#${wrapId} .ms-label`);
    if (!label) return;
    if (checked.length === boxes.length) label.textContent = 'All';
    else if (checked.length === 0) label.textContent = 'None';
    else if (checked.length === 1) label.textContent = checked[0].value;
    else label.textContent = `${checked.length} selected`;
  }

  function applyFilters() {
    applyLabFilter(msGetSelected('ms-lab'));
    const sf = msGetSelected('ms-status');
    const rf = msGetSelected('ms-release');
    const tf = msGetSelected('ms-type');
    const scf = msGetSelected('ms-scope');
    const searchEl = document.getElementById('feature-search');
    const query = searchEl ? searchEl.value.toLowerCase().trim() : '';
    let vi = 0;
    document.querySelectorAll('#feature-table .feature-row').forEach(row => {
      const matchesFilters = (!sf || sf.has(row.dataset.status))
               && (!rf || rf.has(row.dataset.release))
               && (!tf || tf.has(row.dataset.type))
               && (!scf || scf.has(row.dataset.scope));
      const matchesSearch = !query
               || row.dataset.fid.toLowerCase().includes(query)
               || row.cells[2].textContent.toLowerCase().includes(query);
      const ok = matchesFilters && matchesSearch;
      row.hidden = !ok;
      row.dataset.filteredOut = ok ? '' : '1';
      const exp = document.getElementById(row.dataset.expand);
      if (!ok) {
        if (exp) exp.hidden = true;
        row.classList.remove('open');
      } else {
        row.classList.toggle('even', vi % 2 === 0);
        row.classList.toggle('odd',  vi % 2 !== 0);
        vi++;
      }
    });
    updateStats();
    updateSearchCount(vi, query);
  }

  function updateSearchCount(visible, query) {
    const el = document.getElementById('search-count');
    if (!el) return;
    if (!query) {
      el.textContent = '';
      return;
    }
    const total = document.querySelectorAll('#feature-table .feature-row').length;
    el.textContent = `Showing ${visible} of ${total}`;
  }

  document.addEventListener('DOMContentLoaded', function () {
    const tbody = document.querySelector('#feature-table tbody');
    if (!tbody) return;

    const getRows = () => [...tbody.querySelectorAll('.feature-row')];

    reorder(getRows());
    storeOriginals();
    ['ms-status', 'ms-scope', 'ms-type', 'ms-release', 'ms-lab'].forEach(id => msUpdateLabel(id));
    applyFilters();

    const searchInput = document.getElementById('feature-search');
    if (searchInput) {
      searchInput.addEventListener('input', applyFilters);
    }

    const failuresToggle = document.getElementById('failures-toggle');
    if (failuresToggle) {
      failuresToggle.addEventListener('click', () => {
        const boxes = [...document.querySelectorAll('#ms-status .ms-panel input')];
        const isActive = failuresToggle.classList.contains('active');
        if (!isActive) {
          savedStatusState = boxes.map(b => b.checked);
          boxes.forEach(b => { b.checked = FAILURE_STATUSES.has(b.value); });
          failuresToggle.classList.add('active');
        } else {
          if (savedStatusState) boxes.forEach((b, i) => { b.checked = savedStatusState[i]; });
          else boxes.forEach(b => { b.checked = true; });
          savedStatusState = null;
          failuresToggle.classList.remove('active');
        }
        msUpdateLabel('ms-status');
        applyFilters();
      });
    }

    document.querySelectorAll('#feature-table thead th[data-col]').forEach(th => {
      th.addEventListener('click', () => {
        const col = th.dataset.col;
        if (sortCol === col) sortDir *= -1;
        else { sortCol = col; sortDir = 1; }
        reorder(getRows().sort((a, b) => cmp(cellValue(a, col), cellValue(b, col)) * sortDir));
      });
    });

    ['ms-status', 'ms-release', 'ms-type', 'ms-scope', 'ms-lab'].forEach(id => {
      const wrap = document.getElementById(id);
      if (!wrap) return;
      const btn = wrap.querySelector('.ms-btn');
      const panel = wrap.querySelector('.ms-panel');
      btn.addEventListener('click', e => {
        e.stopPropagation();
        const isOpen = !panel.hidden;
        document.querySelectorAll('.ms-panel').forEach(p => p.hidden = true);
        document.querySelectorAll('.ms-wrap').forEach(w => w.classList.remove('open'));
        if (!isOpen) { panel.hidden = false; wrap.classList.add('open'); }
      });
      panel.addEventListener('click', e => e.stopPropagation());
      wrap.querySelectorAll('.ms-action-btn').forEach(ab => {
        ab.addEventListener('click', () => {
          const all = ab.dataset.action === 'all';
          wrap.querySelectorAll('input[type=checkbox]').forEach(cb => cb.checked = all);
          if (id === 'ms-status' && failuresToggle) {
            failuresToggle.classList.remove('active');
            savedStatusState = null;
          }
          msUpdateLabel(id); applyFilters();
        });
      });
      wrap.querySelectorAll('input[type=checkbox]').forEach(cb => {
        cb.addEventListener('change', () => {
          if (id === 'ms-status' && failuresToggle) {
            failuresToggle.classList.remove('active');
            savedStatusState = null;
          }
          msUpdateLabel(id); applyFilters();
        });
      });
    });

    document.addEventListener('click', () => {
      document.querySelectorAll('.ms-panel').forEach(p => p.hidden = true);
      document.querySelectorAll('.ms-wrap').forEach(w => w.classList.remove('open'));
    });

    tbody.addEventListener('click', e => {
      const row = e.target.closest('.feature-row');
      if (!row) return;
      const exp = document.getElementById(row.dataset.expand);
      if (!exp) return;
      exp.hidden = !exp.hidden;
      row.classList.toggle('open');
    });

    const controls = document.querySelector('.controls');
    const header = document.querySelector('.report-header');
    if (controls && header) {
      const observer = new IntersectionObserver(
        ([entry]) => { controls.classList.toggle('stuck', !entry.isIntersecting); },
        { threshold: 0 }
      );
      observer.observe(header);
    }

    // Fetch sidecar logs inline on click instead of navigating away.
    document.addEventListener('click', function (e) {
      const link = e.target.closest('.log-link');
      if (!link) return;
      e.preventDefault();

      // Toggle: if already loaded, show/hide the expanded block.
      const expanded = link.nextElementSibling;
      if (expanded && expanded.classList.contains('log-expanded')) {
        expanded.hidden = !expanded.hidden;
        link.textContent = expanded.hidden
          ? link.dataset.showLabel
          : 'Hide full log';
        return;
      }

      // Store original label for toggle.
      link.dataset.showLabel = link.textContent;
      link.textContent = 'Loading\u2026';

      fetch(link.href)
        .then(function (res) {
          if (!res.ok) throw new Error(res.status);
          return res.text();
        })
        .then(function (logHtml) {
          const pre = document.createElement('pre');
          pre.className = 'system-out log-expanded';
          // Sidecar is pre-rendered, HTML-escaped ANSI (colour spans) from
          // xunit_report.py, so innerHTML renders the colours safely.
          pre.innerHTML = logHtml;
          link.after(pre);
          link.textContent = 'Hide full log';
        })
        .catch(function () {
          // Fallback: open in new tab if fetch fails.
          link.textContent = link.dataset.showLabel;
          window.open(link.href, '_blank');
        });
    });

    // Deep-link support: when the URL carries a #tc-... anchor (e.g. from the
    // History comparison surfaces), reveal the test and scroll to it. The test
    // rows live inside a hidden feature accordion (.expand-row[hidden]), so we
    // must open that outer accordion first, then open the test's own <details>,
    // otherwise the target is not laid out and scrollIntoView is a no-op.
    function focusAnchor(hash) {
      if (!hash || hash.indexOf('#tc-') !== 0) return;
      const id = hash.slice(1);
      const el = document.getElementById(id);
      if (!el) return;
      const expandRow = el.closest('.expand-row');
      if (expandRow && expandRow.hidden) {
        expandRow.hidden = false;
        const trigger = document.querySelector('.feature-row[data-expand="' + expandRow.id + '"]');
        if (trigger) trigger.classList.add('open');
      }
      if (el.tagName === 'DETAILS') el.open = true;
      requestAnimationFrame(function () {
        requestAnimationFrame(function () {
          el.scrollIntoView({ behavior: 'smooth', block: 'center' });
          el.classList.add('tc-flash');
          setTimeout(function () { el.classList.remove('tc-flash'); }, 2000);
        });
      });
    }
    if (location.hash) {
      // Defer so layout is settled before scrolling.
      setTimeout(function () { focusAnchor(location.hash); }, 60);
    }
    window.addEventListener('hashchange', function () { focusAnchor(location.hash); });
  });
})();
