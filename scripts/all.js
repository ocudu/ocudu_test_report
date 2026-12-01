// SPDX-FileCopyrightText: Copyright (C) 2021-2026 Software Radio Systems Limited
// SPDX-FileCopyrightText: Copyright (C) 2026 OCUDU contributors
// SPDX-License-Identifier: BSD-3-Clause-Open-MPI

(function () {
  const FAILURE_STATUSES = new Set(['failed']);
  let savedStatusState = null;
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
    const sf  = msGetSelected('ms-status');
    const suf = msGetSelected('ms-suite');
    const lf  = msGetSelected('ms-lab');
    let vi = 0, total = 0, passed = 0, failed = 0, skipped = 0;

    document.querySelectorAll('#suite-table .suite-row').forEach(row => {
      const exp = document.getElementById(row.dataset.expand);
      const suiteOk = (!suf || suf.has(row.dataset.suite)) && (!lf || lf.has(row.dataset.lab));

      let visible = 0;
      if (exp) {
        exp.querySelectorAll('.expand-body > .tc-detail, .expand-body > div.tc-row').forEach(el => {
          const s = el.dataset.status;
          const ok = !sf || sf.has(s);
          el.hidden = !ok;
          if (ok) visible++;
        });
      }

      const show = suiteOk && (!sf || visible > 0);
      row.hidden = !show;
      if (!show) {
        if (exp) exp.hidden = true;
        row.classList.remove('open');
      } else {
        row.classList.toggle('even', vi % 2 === 0);
        row.classList.toggle('odd',  vi % 2 !== 0);
        vi++;
        if (exp) {
          exp.querySelectorAll('.expand-body > .tc-detail, .expand-body > div.tc-row').forEach(el => {
            if (el.hidden) return;
            const s = el.dataset.status;
            if (s === 'passed') passed++;
            else if (s === 'failed') failed++;
            else if (s === 'skipped') skipped++;
            total++;
          });
        }
      }
    });

    document.getElementById('stat-total').textContent   = total;
    document.getElementById('stat-passed').textContent  = passed;
    document.getElementById('stat-failed').textContent  = failed;
    document.getElementById('stat-skipped').textContent = skipped;
  }

  document.addEventListener('DOMContentLoaded', function () {
    applyFilters();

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

    ['ms-status', 'ms-suite', 'ms-lab'].forEach(id => {
      const wrap = document.getElementById(id);
      if (!wrap) return;
      const btn   = wrap.querySelector('.ms-btn');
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

    document.querySelector('#suite-table tbody').addEventListener('click', e => {
      const row = e.target.closest('.suite-row');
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
    // rows live inside a hidden suite accordion (.expand-row[hidden]), so we
    // must open that outer accordion first, then open the test's own <details>,
    // otherwise the target is not laid out and scrollIntoView is a no-op.
    function focusAnchor(hash) {
      if (!hash || hash.indexOf('#tc-') !== 0) return;
      const id = hash.slice(1);
      const el = document.getElementById(id);
      if (!el) return;
      // Reveal the enclosing suite accordion if the test is inside a hidden one.
      const expandRow = el.closest('.expand-row');
      if (expandRow && expandRow.hidden) {
        expandRow.hidden = false;
        const trigger = document.querySelector('.suite-row[data-expand="' + expandRow.id + '"]');
        if (trigger) trigger.classList.add('open');
      }
      if (el.tagName === 'DETAILS') el.open = true;
      // Wait for the browser to lay out the newly revealed accordion before
      // scrolling. A fixed timeout races the layout; two animation frames
      // reliably run after layout has happened.
      requestAnimationFrame(function () {
        requestAnimationFrame(function () {
          el.scrollIntoView({ behavior: 'smooth', block: 'center' });
          el.classList.add('tc-flash');
          setTimeout(function () { el.classList.remove('tc-flash'); }, 2000);
        });
      });
    }
    if (location.hash) {
      setTimeout(function () { focusAnchor(location.hash); }, 60);
    }
    window.addEventListener('hashchange', function () { focusAnchor(location.hash); });
  });
})();
