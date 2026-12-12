import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { features12, FEATURES_12 } from './features12.js';
import { developmentCases } from './sim12-development.js';
import { independentCases } from './sim12-independent.js';
import { exportRow } from './phase12-data.mjs';
import { loadChallenger } from './challenger.js';

test('Phase12 research features are causal and do not convert partial telemetry into observed safety', () => {
  const payment = { at: 100000, cents: 1000, device: null, recipient: 'fixture-r', channel: 'TRANSFER', verified: true };
  const context = { balance: 50000, recipientAge: null, auth: { sessionAgeMinutes: 1 }, resetCoverage: false, historyComplete: false };
  const earlier = { at: 100, observedAt: 100, cents: 100, recipient: 'fixture-r', device: 'fixture-d', learn: 1, channel: 'TRANSFER' };
  const f = features12(payment, [earlier], context);
  const x = features12(payment, [earlier, { ...earlier, at: 100001 }, { ...earlier, observedAt: 100001 }, { ...earlier, at: 100000 }], context);
  assert.deepEqual(x, f); assert.equal(x.length, FEATURES_12.length); assert.equal(x.length, 38);
  for (const field of ['is_new_device', 'device_known_days', 'failed_before_session', 'credential_reset_hours']) assert.equal(x[FEATURES_12.indexOf(field)], -1);
  assert.equal(x[FEATURES_12.indexOf('session_observed')], 1);
  assert.equal(x[FEATURES_12.indexOf('failed_observed')], 0);
});

test('both Phase12 generators preserve account arithmetic and use disjoint customer and recipient groups', () => {
  const a = developmentCases(12, 'train', 4), b = developmentCases(13, 'selection', 4), independent = independentCases(14, 4);
  const model = loadChallenger();
  for (const row of [...a, ...b, ...independent]) {
    assert.equal(row.openingBalance - row.history.reduce((sum, h) => sum + h.cents, 0), row.balance);
    assert.ok(row.history.every(h => h.at < row.payment.at));
    assert.equal(exportRow(row, model).x.length, 38);
  }
  const ga = new Set(a.map(r => r.group)), ra = new Set(a.map(r => r.recipientGroup));
  assert.ok([...b, ...independent].every(r => !ga.has(r.group) && !ra.has(r.recipientGroup)));
  assert.deepEqual(developmentCases(12, 'train', 4), a);
});

test('intent labels are not features: ambiguous counterpart vectors are identical', () => {
  const rows = developmentCases(16, 'selection', 2), model = loadChallenger();
  for (const [legit, fraud] of [['L_ordinary', 'F_social_engineering'], ['L_known_normal', 'F_familiar_compromise'],
    ['L_small_aged_recipient', 'F_small_aged_mule'], ['L_recovery', 'F_reset_takeover'], ['L_spending_change', 'F_large_same_context']]) {
    const l = rows.find(r => r.scenario === legit), f = rows.find(r => r.scenario === fraud);
    assert.notEqual(l.label, f.label); assert.deepEqual(exportRow(l, model).x, exportRow(f, model).x);
  }
});

test('Phase12 is absent from live wallet and policy selection; production remains unchanged', () => {
  for (const file of ['ledger.js', 'server.js', 'policy.js']) assert.ok(!readFileSync(new URL(file, import.meta.url), 'utf8').includes('phase12'));
});
