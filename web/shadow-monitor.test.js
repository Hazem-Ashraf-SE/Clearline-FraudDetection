import assert from 'node:assert/strict';
import { once } from 'node:events';
import { randomUUID } from 'node:crypto';
import { mkdtempSync, readFileSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { test } from 'node:test';
import { accountScope, openLedger } from './ledger.js';
import { DEFAULT_CHALLENGER, loadChallenger } from './challenger.js';
import { createWalletServer } from './server.js';
import { shadowSummary, observeShadow, productionIdentity, identifyProduction } from './shadow-monitor.js';
import { w1Candidate } from './policy-candidate.js';
import { modelInfo } from './risk.js';

const password = 'fixture-auth-passphrase';
async function setup(options = {}) {
  const ledger = openLedger(':memory:', options);
  const alice = await ledger.register({ username: 'alice', name: 'Alice Fixture', password }, 'fixture-device', '192.0.2.1');
  await ledger.register({ username: 'bob', name: 'Bob Fixture', password }, 'fixture-b', '192.0.2.2');
  ledger.credit({ username: 'alice', amount: '1000', key: randomUUID() }, 'admin');
  return { ledger, access: ledger.access(alice.token) };
}
const send = (ledger, access, amount, key = randomUUID()) => ledger.transfer(access, { recipient: 'bob', amount, key, note: 'Private note must not be copied' });

test('monitor records identities, rules, failures and outcomes without personal fields; release joins current outcome', async () => {
  const { ledger, access } = await setup({ challenger: loadChallenger(), w1Candidate: 'disabled' });
  try {
    const key = randomUUID(), payment = send(ledger, access, '300', key);
    send(ledger, access, '300', key);
    const before = ledger.shadowMonitor(accountScope);
    assert.equal(before.total, 1); assert.equal(before.successful, 1);
    const row = before.recent[0];
    assert.equal(row.transactionReference, payment.id); assert.equal(row.actualOutcome, 'HELD');
    assert.equal(row.productionVersion, modelInfo.version); assert.equal(row.productionIdentity, productionIdentity);
    assert.match(row.identity, /^dsi-wallet-challenger-/); assert.equal(row.version, 'phase11-7d3aea78656a');
    assert.equal(row.liveDecision, 'FLAG'); assert.deepEqual(row.rules, ['W1_new_wallet_limit']);
    assert.equal(row.candidate.decision, 'ALLOW'); assert.equal(row.candidate.enforced, false);
    assert.ok(row.latencyMs >= 0 && row.decisionLatencyMs >= 0); assert.ok(row.missingFeatures.includes('country'));
    assert.ok(!JSON.stringify(before).includes('192.0.2')); assert.ok(!JSON.stringify(before).includes('Private note'));
    assert.ok(!JSON.stringify(before).includes('Alice Fixture')); assert.ok(!JSON.stringify(before).includes('fixture-device'));
    ledger.resolveHold(accountScope, payment.id, {}, 'admin', 'release');
    const after = ledger.shadowMonitor(accountScope);
    assert.equal(after.total, 1); assert.equal(after.recent[0].actualOutcome, 'APPROVED');
    assert.equal(after.recent[0].liveDecision, 'FLAG');
    assert.equal(ledger.walletView('alice').wallet.balance, 70000); assert.equal(ledger.walletView('bob').wallet.balance, 30000);
    assert.equal(ledger.shadowMonitor('different-workspace').total, 0);
  } finally { ledger.close(); }
});

test('disabled by default; rejected holds and insufficient funds stay actual outcomes; locked sessions are ineligible', async () => {
  let { ledger, access } = await setup();
  try { send(ledger, access, '300'); assert.equal(ledger.shadowMonitor(accountScope).total, 0); assert.equal(ledger.shadowMonitor(accountScope).enabled, false); }
  finally { ledger.close(); }
  ({ ledger, access } = await setup({ challenger: loadChallenger() }));
  try {
    const payment = send(ledger, access, '300');
    ledger.resolveHold(accountScope, payment.id, {}, 'admin', 'reject');
    assert.equal(ledger.shadowMonitor(accountScope).recent[0].actualOutcome, 'DECLINED');
    const total = ledger.shadowMonitor(accountScope).total;
    // Locking revokes the access token, and the internal sign-in gate still blocks a stale session.
    ledger.lockWallet(accountScope, 'alice', 'admin');
    assert.throws(() => send(ledger, access, '5'), { status: 401 });
    assert.equal(ledger.shadowMonitor(accountScope).total, total);
  } finally { ledger.close(); }
});

test('insufficient funds is reported separately from a model or policy decision', async () => {
  const { ledger, access } = await setup({ challenger: loadChallenger(), decide: model => ({ ...model,
    decision: 'ALLOW', modelDecision: 'ALLOW', policy: { version: 'fixture', rules: [] } }) });
  try {
    assert.equal(send(ledger, access, '1001').status, 'INSUFFICIENT_FUNDS');
    const row = ledger.shadowMonitor(accountScope).recent[0];
    assert.equal(row.liveDecision, 'ALLOW'); assert.equal(row.actualOutcome, 'INSUFFICIENT_FUNDS');
    assert.equal(ledger.walletView('alice').wallet.balance, 100000);
  } finally { ledger.close(); }
});

test('monitor failures and invalid challenger replies cannot change money or live decisions', async () => {
  for (const options of [
    { challenger: loadChallenger(), observe() { throw new Error('Private exception'); } },
    { challenger: { version: 'bad', score: () => ({ version: 'bad', probability: NaN, recommendation: 'ALLOW' }) } },
    { challenger: { version: 'expected', score: () => ({ version: 'wrong', probability: 0, recommendation: 'ALLOW' }) } },
  ]) {
    const { ledger, access } = await setup(options);
    try {
      const payment = send(ledger, access, '300');
      assert.equal(payment.status, 'HELD'); assert.equal(ledger.walletView('alice').wallet.balance, 100000);
      const summary = ledger.shadowMonitor(accountScope);
      assert.equal(summary.failures, 1); assert.equal(summary.successful, 0); assert.equal(summary.agreementRate, null);
      assert.equal(summary.recent[0].error, true); assert.ok(!JSON.stringify(summary).includes('Private exception'));
    } finally { ledger.close(); }
  }
});

test('raw and effective disagreement denominators, missing rates and histograms are explicit', () => {
  const rows = [
    { liveDecision: 'BLOCK', recommendation: 'ALLOW', effectiveRecommendation: 'BLOCK', modelScore: .9, probability: 0, missingFeatures: ['device'], latencyMs: 1 },
    { liveDecision: 'FLAG', recommendation: 'ALLOW', effectiveRecommendation: 'ALLOW', modelScore: .1, probability: .01, missingFeatures: [] },
    { liveDecision: 'ALLOW', recommendation: 'FLAG', effectiveRecommendation: 'FLAG', modelScore: .2, probability: 1, missingFeatures: [] },
    { error: true, missingFeatures: ['device'] },
  ];
  const summary = shadowSummary(rows, true);
  assert.equal(summary.total, 4); assert.equal(summary.successful, 3); assert.equal(summary.failures, 1);
  assert.equal(summary.agreementRate, 0); assert.equal(summary.effectiveAgreementRate, 1 / 3);
  assert.equal(summary.liveBlockChallengerAllow, 1); assert.equal(summary.liveHoldChallengerAllow, 1); assert.equal(summary.liveAllowChallengerHold, 1);
  assert.equal(summary.missing[0].rate, .5); assert.equal(summary.challengerScores[9].count, 1);
  assert.equal(summary.latencyMs.p95, 1);
});

test('W1 candidate is isolated, selective and versioned; cannot lower a production block', () => {
  const live = { policy: { rules: ['W1_new_wallet_limit'] } };
  const context = { cents: 30000, balance: 50000, recipientAge: 2 };
  assert.equal(w1Candidate({ decision: 'ALLOW' }, live, { is_new_device: 1 }, context, 'selective').decision, 'FLAG');
  assert.equal(w1Candidate({ decision: 'ALLOW' }, live, { is_new_device: 0 }, context, 'selective').decision, 'ALLOW');
  assert.equal(w1Candidate({ decision: 'BLOCK' }, live, {}, context, 'disabled').decision, 'BLOCK');
  assert.equal(w1Candidate({ decision: 'FLAG' }, live, {}, context, 'disabled').decision, 'FLAG');
  assert.throws(() => openLedger(':memory:', { policy: 'wallet-policy-3-w1-disabled-candidate' }));
  assert.throws(() => openLedger(':memory:', { w1Candidate: 'enabled' }));
});

test('missing features are recorded and only strict past rows reach the shadow scorer', () => {
  let seen;
  const challenger = { version: 'fixture', score(payment, history) { seen = history; return { version: 'fixture', probability: .1, recommendation: 'FLAG' }; } };
  const result = observeShadow(challenger, { at: 100, cents: 10 }, [{ at: 99 }, { at: 100 }, { at: 101 }],
    { recipientAge: null, auth: {} }, { modelDecision: 'BLOCK', decision: 'BLOCK' }, {}, 'off');
  assert.deepEqual(seen, [{ at: 99 }]); assert.equal(result.effectiveRecommendation, 'BLOCK');
  assert.ok(result.missingFeatures.includes('recipient_age_days')); assert.ok(result.missingFeatures.includes('device'));
  const rollback = observeShadow(challenger, { at: 100 }, [], { auth: {} },
    { modelDecision: 'ALLOW', decision: 'BLOCK', policy: { version: 'wallet-policy-1', rules: [] } }, {}, 'disabled');
  assert.equal(rollback.candidate.unavailable, true);
});

test('shadow HTTP endpoint is administrator-only', async () => {
  const server = createWalletServer({ database: ':memory:', challenger: null });
  server.listen(0, '127.0.0.1'); await once(server, 'listening');
  const base = `http://127.0.0.1:${server.address().port}/api`;
  const post = (path, body) => fetch(`${base}/${path}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  try {
    assert.equal((await fetch(`${base}/analyst/shadow`)).status, 401);
    const response = await post('auth/register', { username: 'alice', name: 'Alice Fixture', password });
    const cookie = response.headers.getSetCookie()[0].split(';')[0];
    assert.equal((await fetch(`${base}/analyst/shadow`, { headers: { cookie } })).status, 403);
  } finally { await new Promise(resolve => server.close(resolve)); }
});

test('challenger identity is reproducible and malformed feature vectors are refused', () => {
  const a = loadChallenger(), b = loadChallenger();
  assert.equal(a.identity, b.identity); assert.throws(() => a.probability([1]));
  assert.throws(() => a.probability(Array(32).fill(Infinity)));
  assert.notEqual(identifyProduction('wallet-policy-1'), identifyProduction('wallet-policy-2'));
});

test('changed challenger bytes with the original checksum are refused', () => {
  const folder = mkdtempSync(join(tmpdir(), 'phase11-tamper-'));
  try {
    const file = join(folder, 'challenger.json');
    const model = JSON.parse(readFileSync(DEFAULT_CHALLENGER));
    model.hold_threshold = .99;
    writeFileSync(file, JSON.stringify(model));
    writeFileSync(file.replace('.json', '.sha256'), readFileSync(DEFAULT_CHALLENGER.replace('.json', '.sha256')));
    assert.throws(() => loadChallenger(file), /checksum differs/);
  } finally { rmSync(folder, { recursive: true, force: true }); }
});

test('legacy shadow records reconstruct known decisions and mark unavailable metadata honestly', async () => {
  const folder = mkdtempSync(join(tmpdir(), 'phase11-legacy-'));
  const database = join(folder, 'fixture.db');
  const ledger = openLedger(database, { challenger: loadChallenger() });
  try {
    const alice = await ledger.register({ username: 'alice', name: 'Alice Fixture', password }, 'fixture-device', '192.0.2.1');
    await ledger.register({ username: 'bob', name: 'Bob Fixture', password }, 'fixture-other', '192.0.2.2');
    ledger.credit({ username: 'alice', amount: '1000', key: randomUUID() }, 'admin');
    const result = send(ledger, ledger.access(alice.token), '300');
    const connection = new DatabaseSync(database);
    try {
      const risk = JSON.parse(connection.prepare('SELECT risk FROM payments WHERE id = ?').get(result.id).risk);
      risk.challenger = { version: 'phase11-7d3aea78656a', probability: 0, recommendation: 'ALLOW', enforced: false };
      connection.prepare('UPDATE payments SET risk = ? WHERE id = ?').run(JSON.stringify(risk), result.id);
    } finally { connection.close(); }
    const summary = ledger.shadowMonitor(accountScope);
    assert.equal(summary.total, 1); assert.equal(summary.liveHoldChallengerAllow, 1);
    assert.equal(summary.recent[0].productionIdentity, 'legacy_unrecorded');
    assert.ok(summary.missing.some(row => row.feature === 'legacy_monitor_metadata'));
    assert.equal(summary.latencyMs.p50, null);
  } finally { ledger.close(); rmSync(folder, { recursive: true, force: true }); }
});
