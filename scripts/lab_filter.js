// SPDX-FileCopyrightText: Copyright (C) 2021-2026 Software Radio Systems Limited
// SPDX-FileCopyrightText: Copyright (C) 2026 OCUDU contributors
// SPDX-License-Identifier: BSD-3-Clause-Open-MPI

// Lab filtering rules shared by report.js and all.js. No DOM access, so it can be
// tested with Node (tests/js). xunit_report.py inlines it in front of the page script.
const LabFilter = (function () {
  // Same rule as _feature_status in xunit_report.py (tests/test_lab_filter_js.py checks they agree).
  function featureStatus(failed, passed, skipped) {
    const ran = failed + passed;
    if (ran === 0) return skipped ? 'skipped' : 'untested';
    if (failed === 0) return 'passed';
    return failed / ran > 0.5 ? 'failed' : 'partial';
  }

  // Count tests ({status, lab}) from the selected labs. `labs` is a Set, or null for every lab.
  function tally(tests, labs) {
    const counts = { failed: 0, passed: 0, skipped: 0 };
    for (const test of tests) {
      if (labs && !labs.has(test.lab)) continue;
      if (Object.prototype.hasOwnProperty.call(counts, test.status)) counts[test.status]++;
    }
    return counts;
  }

  return { featureStatus, tally };
})();

if (typeof module !== 'undefined' && module.exports) module.exports = LabFilter;
