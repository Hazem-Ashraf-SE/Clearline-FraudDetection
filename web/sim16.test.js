// Phase 16 simulation harness tests (fast subset; the full seeds run through `node web/sim16.mjs`).
import assert from 'node:assert/strict';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { loadChallenger } from './challenger.js';
import { buildPlan, DAY, featureAudit, FRAUD, HISTORY_DAYS, LEGIT, metrics, readLedger, runPlan, START } from './sim16.mjs';

test('the plan is a pure function of the seed and covers every scenario with distinct victims', () => {
  const a = buildPlan(42, 60), b = buildPlan(42, 60);
  assert.equal(JSON.stringify(a), JSON.stringify(b));
  assert.notEqual(JSON.stringify(buildPlan(43, 60).events), JSON.stringify(a.events));
  const pays = a.events.filter(e => e.kind === 'pay');
  for (const scenario of [...FRAUD, ...LEGIT]) assert.ok(pays.some(e => e.scenario === scenario), scenario);
  const victims = new Set(pays.filter(e => e.label === 'fraud').map(e => e.user));
  const special = new Set(pays.filter(e => e.label === 'legit' && !e.scenario.startsWith('routine')).map(e => e.user));
  assert.equal([...victims].filter(user => special.has(user)).length, 0, 'fraud victims and legitimate edge cases are different customers');
  assert.ok(pays.filter(e => !e.scenario.startsWith('routine')).every(e => e.t >= START + HISTORY_DAYS * DAY), 'special cases are in the evaluation window');
  assert.ok(a.events.every((e, i) => i === 0 || a.events[i - 1].t <= e.t), 'time ordered');
  const registered = new Map(a.events.filter(e => e.kind === 'register').map(e => [e.user, e.t]));
  assert.ok(pays.every(e => registered.get(e.recipient) <= e.t), 'every recipient exists before it is paid');
});

test('shadow scoring never changes a decision and every feature was available at decision time', async () => {
  const plan = buildPlan(7, 16);
  const cut = START + 3 * DAY;
  plan.events = plan.events.filter(e => e.t < cut && !(e.kind === 'pay' && !e.scenario.startsWith('routine')));
  const folder = mkdtempSync(join(tmpdir(), 'sim16-test-'));
  try {
    const challenger = loadChallenger();
    const shadow = await runPlan(plan, join(folder, 'shadow.db'), { policy: 'wallet-policy-2', challenger, w1Candidate: 'selective' });
    const plain = await runPlan(plan, join(folder, 'plain.db'), { policy: 'wallet-policy-2' });
    assert.ok(shadow.records.length >= 10, 'the truncated plan still makes payments');
    assert.deepEqual(shadow.records.map(r => r.status), plain.records.map(r => r.status));
    const rows = readLedger(join(folder, 'shadow.db'));
    const audit = featureAudit(rows);
    assert.equal(audit.checked, shadow.records.filter(r => r.payment).length);
    assert.equal(audit.mismatched, 0);
    const m = metrics(shadow.records, rows);
    assert.equal(m.legit.payments, shadow.records.length);
    assert.equal(shadow.shadow.failures, 0);
    assert.ok(rows.payments.filter(p => p.channel === 'TRANSFER').every(p => JSON.parse(p.risk).challenger?.enforced === false));
    assert.equal(Date.now() > Date.parse('2026-06-01T00:00:00Z'), true, 'the real clock is restored after a run');
  } finally {
    rmSync(folder, { recursive: true, force: true });
  }
});

test('metrics count interception, losses and disruption from statuses only', () => {
  const records = [
    { seq: 1, user: 'v', label: 'fraud', scenario: 'F_x', campaign: 'c1', cents: 1000, balanceBefore: 5000, status: 'DECLINED', payment: null },
    { seq: 2, user: 'v', label: 'fraud', scenario: 'F_x', campaign: 'c1', cents: 500, balanceBefore: 5000, status: 'APPROVED', payment: null },
    { seq: 3, user: 'w', label: 'fraud', scenario: 'F_y', campaign: 'c2', cents: 900, balanceBefore: 900, status: 'HELD', payment: null },
    { seq: 4, user: 'a', label: 'legit', scenario: 'routine', cents: 100, balanceBefore: 900, status: 'APPROVED', payment: null },
    { seq: 5, user: 'b', label: 'legit', scenario: 'routine', cents: 100, balanceBefore: 900, status: 'HELD', payment: null },
    { seq: 6, user: 'b', label: 'legit', scenario: 'routine', cents: 100, balanceBefore: 50, status: 'INSUFFICIENT_FUNDS', payment: null },
  ];
  const m = metrics(records, { payments: [] });
  assert.equal(m.fraud.paymentInterception, 2 / 3);
  assert.equal(m.fraud.approvedCents, 500);
  assert.equal(m.fraud.campaignsFullyStopped, 1);
  assert.equal(m.fraud.lossShareOfVictimBalance, 500 / 5900);
  assert.equal(m.legit.scored, 2, 'insufficient funds is not a fraud-control decision');
  assert.equal(m.legit.disruptionRate, .5);
  assert.equal(m.legit.customersDisrupted, 1);
});
