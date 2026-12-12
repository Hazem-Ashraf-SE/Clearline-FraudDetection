import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { blockEvaluation, formatPercent, formatScore } from './model-metrics.js';

const sample = (count, tp, fp, fn) => ({ holdout_rows: count,
  automated_block: { true_positives: tp, false_positives: fp, missed_fraud: fn } });

test('zero blocks are undefined precision, not perfect accuracy or missing recall', () => {
  const result = blockEvaluation(sample(1683215, 0, 0, 3625));
  assert.equal(result.noBlocks, true);
  assert.equal(result.precision, null);
  assert.equal(formatPercent(result.precision), 'N/A');
  assert.equal(formatPercent(result.recall), '0.00%');
  assert.equal(formatPercent(result.accuracy), '99.78%');
  assert.equal(result.accuracy, result.noBlockBaseline);
  assert.equal(result.fn, result.fraud);
});

test('ordinary block outcomes preserve correct denominators and the no-block baseline', () => {
  const result = blockEvaluation(sample(100, 12, 3, 8));
  assert.equal(result.tn, 77);
  assert.equal(result.blocked, 15);
  assert.equal(result.recall, .6);
  assert.equal(result.precision, .8);
  assert.equal(result.falseBlockRate, 3 / 80);
  assert.equal(result.accuracy, .89);
  assert.equal(result.noBlockBaseline, .8);
  assert.equal(result.prevalence, .2);
});

test('absent classes do not become zero-valued performance claims', () => {
  const noFraud = blockEvaluation(sample(20, 0, 2, 0));
  assert.equal(noFraud.recall, null);
  assert.equal(noFraud.precision, 0);
  const noLegitimate = blockEvaluation(sample(20, 4, 0, 16));
  assert.equal(noLegitimate.falseBlockRate, null);
  assert.equal(noLegitimate.precision, 1);
});

test('missing, empty or inconsistent evaluation data is unavailable', () => {
  for (const metrics of [{}, sample(0, 0, 0, 0), sample(10, 8, 4, 1), sample(10, -1, 0, 1),
    sample(10, null, 0, 1), sample(10, NaN, 0, 1), sample(10, 1.5, 0, 1)]) {
    assert.equal(blockEvaluation(metrics).available, false);
  }
  for (const value of [null, undefined, NaN, Infinity, -1, 2, '0.8']) {
    assert.equal(formatPercent(value), 'N/A');
    assert.equal(formatScore(value), 'N/A');
  }
  assert.equal(formatScore(.1512148532569663), '0.1512');
});

test('current and rollback metric schemas both work without research report access', () => {
  for (const path of ['../models/metrics.json', '../models/archive/3c63142a5991/metrics.json']) {
    const metrics = JSON.parse(readFileSync(new URL(path, import.meta.url), 'utf8'));
    const result = blockEvaluation(metrics);
    assert.equal(result.available, true);
    assert.equal(result.tp + result.fp + result.fn + result.tn, result.count);
    for (const key of ['recall', 'precision', 'falseBlockRate', 'accuracy', 'noBlockBaseline']) {
      assert.doesNotMatch(formatPercent(result[key]), /NaN|Infinity/);
    }
  }
});
