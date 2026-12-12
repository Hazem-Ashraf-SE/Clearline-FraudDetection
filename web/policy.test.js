import assert from 'node:assert/strict';
import { test } from 'node:test';
import { applyPolicy, LIMITS } from './policy.js';
import { extractFeatures, scorePayment } from './risk.js';

const day = Date.parse('2026-11-10T12:00:00+02:00');
const base = { device: 'phone', country: null, ip: '127.0.0.1', channel: 'TRANSFER', verified: true };
const history = (n, dollars) => Array.from({ length: n }, (_, i) => ({
  ...base, at: day + i * 86_400_000, cents: dollars * 100, learn: 1, recipient: `friend${i % 2}`,
}));
const RANK = { ALLOW: 0, FLAG: 1, BLOCK: 2 };

function decide(past, cents, extra = {}, context = {}, version) {
  const at = (past.at(-1)?.at ?? day) + 2 * 86_400_000;
  const payment = { ...base, at, cents, recipient: 'stranger', recipientAge: 30, ...extra };
  const features = extractFeatures(payment, past);
  const model = scorePayment(features);
  const result = applyPolicy(model, features, { cents, balance: 10_000_000, recipient: payment.recipient,
    recipientAge: payment.recipientAge, history: past, at, ...context }, version);
  return { model, result, features };
}
const rules = run => run.result.policy.rules;

test('the policy never changes the model score and never lowers a model decision', () => {
  for (const cents of [500, 30_000, 400_000]) {
    const { model, result } = decide([], cents);
    assert.equal(result.risk, model.risk);
    assert.equal(result.modelDecision, model.decision);
    assert.ok(RANK[result.decision] >= RANK[model.decision]);
  }
  const blocked = { decision: 'BLOCK', risk: .99, reasons: [] };
  for (const version of ['wallet-policy-1', 'wallet-policy-2']) {
    assert.equal(applyPolicy(blocked, { is_new_recipient: 1 }, { cents: 100, recipient: 'x', history: [], at: day }, version).decision, 'BLOCK');
  }
  assert.throws(() => applyPolicy(blocked, {}, {}, 'unknown-policy'));
});

test('known recipients and card payments are outside the new-recipient policy', () => {
  assert.equal(rules(decide(history(5, 50), 400_000, { recipient: 'friend0' })).length, 0);
  const { model, features } = decide([], 30_000);
  assert.equal(applyPolicy(model, features, { cents: 30_000, recipient: null, history: [], at: day }).policy.rules.length, 0);
});

test('W1 new-wallet limit: boundary at $250 and three trusted payments', () => {
  assert.equal(rules(decide([], LIMITS.newWalletCents)).length, 0);                 // exactly $250 passes
  assert.deepEqual(rules(decide([], LIMITS.newWalletCents + 1)), ['W1_new_wallet_limit']);
  assert.deepEqual(rules(decide(history(2, 300), 30_000)), ['W1_new_wallet_limit']);
  assert.equal(rules(decide(history(3, 300), 30_000)).length, 0);                    // baseline exists
});

test('W2 balance drain needs a positive balance that covers the transfer (v2)', () => {
  const past = history(6, 100);
  assert.ok(rules(decide(past, 30_000, {}, { balance: 35_000 })).includes('W2_balance_drain'));
  assert.equal(rules(decide(past, 30_000, {}, { balance: 40_000 })).length, 0);      // 75% of balance
  assert.equal(rules(decide(past, 19_999, {}, { balance: 20_000 })).length, 0);      // under $200
  assert.equal(rules(decide(past, 30_000, {}, { balance: 0 })).length, 0);           // zero balance: insufficient funds
  assert.equal(rules(decide(past, 30_000, {}, { balance: 10_000 })).length, 0);      // larger than the balance
  assert.ok(rules(decide(past, 30_000, {}, { balance: 10_000 }, 'wallet-policy-1')).includes('W2_balance_drain'));
});

test('W3 spike holds in v2 (blocked only in v1) and needs a baseline of three payments', () => {
  const spike = decide(history(5, 50), 200_000, { device: 'other-laptop', recipientAge: 2 });
  assert.equal(spike.model.decision, 'ALLOW');                     // the model alone misses it
  assert.equal(spike.result.decision, 'FLAG');
  assert.ok(rules(spike).includes('W3B_spike_new_device_or_young_recipient'));
  assert.equal(decide(history(5, 50), 200_000, { device: 'other-laptop', recipientAge: 2 }, {}, 'wallet-policy-1').result.decision, 'BLOCK');
  assert.ok(rules(decide(history(5, 50), 200_000)).includes('W3_amount_spike'));
  assert.equal(rules(decide(history(5, 50), 24_000)).length, 0);                    // 4.8 times the usual
});

test('W4 new device and W5 fan-out; several rules can fire together', () => {
  assert.deepEqual(rules(decide(history(5, 50), 16_000, { device: 'other-laptop' })), ['W4_new_device_large']);
  assert.equal(rules(decide(history(5, 50), 9_999, { device: 'other-laptop' })).length, 0);
  const past = history(6, 40);
  const at = past.at(-1).at + 2 * 86_400_000;
  const fanout = dollars => {
    const recent = [1, 2].map(i => ({ ...base, at: at - i * 600_000, cents: dollars * 100, learn: 1, recipient: `new${i}` }));
    const all = [...past, ...recent];
    const features = extractFeatures({ ...base, at, cents: dollars * 100, recipient: 'new3', recipientAge: 30 }, all);
    return applyPolicy(scorePayment(features), features, { cents: dollars * 100, balance: 1e6, recipient: 'new3', recipientAge: 30, history: all, at });
  };
  assert.ok(fanout(60).policy.rules.includes('W5_new_recipient_fanout'));     // $180 to three new recipients
  assert.equal(fanout(30).policy.rules.length, 0);                              // $90: a split bill, not held
  const many = decide(history(5, 50), 300_000, { device: 'other-laptop', recipientAge: 1 }, { balance: 310_000 });
  assert.ok(rules(many).length >= 3 && many.result.decision === 'FLAG');
});

test('W6 failed sign-ins and W7 password reset use real telemetry, from $50; missing telemetry adds nothing', () => {
  const past = history(5, 50);
  assert.deepEqual(rules(decide(past, 6_000, {}, { auth: { failedBeforeSession: 3 } })), ['W6_failed_signins_before_session']);
  assert.equal(rules(decide(past, 6_000, {}, { auth: { failedBeforeSession: 2 } })).length, 0);
  assert.equal(rules(decide(past, 4_999, {}, { auth: { failedBeforeSession: 9 } })).length, 0);
  assert.deepEqual(rules(decide(past, 6_000, {}, { auth: { credentialChangeHours: 3 } })), ['W7_recent_credential_change']);
  assert.equal(rules(decide(past, 6_000, {}, { auth: { credentialChangeHours: 30 } })).length, 0);
  assert.equal(rules(decide(past, 6_000, {}, {})).length, 0);
  assert.equal(rules(decide(past, 6_000, {}, { auth: { failedBeforeSession: 5 } }, 'wallet-policy-1')).length, 0);
});

test('an unobserved sign-in country is unknown, never a new country', () => {
  const past = history(5, 50).map(row => ({ ...row, country: 'EG' }));
  assert.equal(decide(past, 5_000, { country: null }).features.is_new_country, 0);
  assert.equal(decide(past, 5_000, { country: 'GB' }).features.is_new_country, 1);
});

test('a $1 probe minutes earlier does not make the recipient known (v2), but a matured payment does', () => {
  const at = day + 2 * 86_400_000;
  const probe = { ...base, at: at - 300_000, cents: 100, learn: 1, recipient: 'mule' };
  const run = (rows, version) => {
    const features = extractFeatures({ ...base, at, cents: 60_000, recipient: 'mule', recipientAge: 2 }, rows);
    const model = scorePayment(features);
    return { model, result: applyPolicy(model, features, { cents: 60_000, balance: 1e7, recipient: 'mule', recipientAge: 2, history: rows, at }, version) };
  };
  const v1 = run([probe], 'wallet-policy-1');
  assert.equal(v1.model.decision, 'ALLOW');                                  // the model does not catch it
  assert.equal(v1.result.decision, 'ALLOW');                                 // the bypass in v1
  assert.equal(run([probe], 'wallet-policy-2').result.decision, 'FLAG');     // v2: W1 still applies
  assert.equal(run([{ ...probe, at: at - 30 * 3_600_000 }], 'wallet-policy-2').result.policy.rules.length, 0);
});
