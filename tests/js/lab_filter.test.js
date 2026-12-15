// SPDX-FileCopyrightText: Copyright (C) 2026 OCUDU contributors
// SPDX-License-Identifier: BSD-3-Clause-Open-MPI

'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const LabFilter = require('../../scripts/lab_filter.js');

const t = (status, lab) => ({ status, lab });

test('a feature with no results is untested, or skipped if everything was skipped', () => {
  assert.equal(LabFilter.featureStatus(0, 0, 0), 'untested');
  assert.equal(LabFilter.featureStatus(0, 0, 3), 'skipped');
});

test('a feature passes only when nothing failed', () => {
  assert.equal(LabFilter.featureStatus(0, 4, 0), 'passed');
  assert.equal(LabFilter.featureStatus(0, 4, 2), 'passed');
});

test('a feature is partial when at most half of the tests that ran failed, failed above that', () => {
  assert.equal(LabFilter.featureStatus(1, 3, 0), 'partial');
  assert.equal(LabFilter.featureStatus(2, 2, 0), 'partial');
  assert.equal(LabFilter.featureStatus(3, 2, 0), 'failed');
  assert.equal(LabFilter.featureStatus(1, 0, 0), 'failed');
});

test('tally counts every lab when no lab filter is set', () => {
  const tests = [t('passed', 'valor'), t('failed', 'niwc'), t('skipped', 'niwc')];
  assert.deepEqual(LabFilter.tally(tests, null), { failed: 1, passed: 1, skipped: 1 });
});

test('tally only counts the selected labs', () => {
  const tests = [t('passed', 'valor'), t('passed', 'valor'), t('failed', 'niwc')];
  assert.deepEqual(LabFilter.tally(tests, new Set(['valor'])), { failed: 0, passed: 2, skipped: 0 });
  assert.deepEqual(LabFilter.tally(tests, new Set(['niwc'])), { failed: 1, passed: 0, skipped: 0 });
});

test('tally with no labs selected counts nothing', () => {
  assert.deepEqual(LabFilter.tally([t('passed', 'valor')], new Set()), { failed: 0, passed: 0, skipped: 0 });
});

test('tally ignores statuses it does not know instead of miscounting them', () => {
  assert.deepEqual(LabFilter.tally([t('weird', 'valor'), t(undefined, 'valor')], null), {
    failed: 0,
    passed: 0,
    skipped: 0,
  });
});

test('selecting a lab changes the status of a feature the labs disagree on', () => {
  const tests = [t('passed', 'valor'), t('failed', 'niwc'), t('failed', 'niwc')];
  const status = (labs) => {
    const n = LabFilter.tally(tests, labs);
    return LabFilter.featureStatus(n.failed, n.passed, n.skipped);
  };
  assert.equal(status(null), 'failed');
  assert.equal(status(new Set(['valor'])), 'passed');
  assert.equal(status(new Set(['niwc'])), 'failed');
  assert.equal(status(new Set()), 'untested');
});
