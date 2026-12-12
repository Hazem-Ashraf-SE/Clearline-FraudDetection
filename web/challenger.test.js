import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { existsSync } from 'node:fs';
import { test } from 'node:test';
import { DEFAULT_CHALLENGER, loadChallenger } from './challenger.js';
import { challengerFeatures, FEATURES_11 } from './features11.js';
import { accountScope, openLedger } from './ledger.js';

const available = existsSync(DEFAULT_CHALLENGER);
const password = 'fixture-auth-passphrase';
const person = (username, name) => ({ username, name, password });

async function run(challenger) {
  const ledger = openLedger(':memory:', { challenger });
  const a = await ledger.register(person('alice', 'Alice Name'), 'device-a', '127.0.0.1');
  for (const [u, n] of [['bob', 'Bob Name'], ['carol', 'Carol Name']]) await ledger.register(person(u, n), `device-${u}`, '127.0.0.1');
  ledger.credit({ username: 'alice', amount: '2000', key: randomUUID() }, 'admin');
  const session = ledger.access(a.token);
  const statuses = [['bob', '40'], ['carol', '300'], ['bob', '1500'], ['carol', '5']]
    .map(([to, amount]) => ledger.transfer(session, { recipient: to, amount, key: randomUUID(), note: '' }).status);
  return { ledger, statuses };
}

test('missing telemetry is explicit, never imputed as safe', () => {
  const features = challengerFeatures({ at: Date.now(), cents: 5000, recipient: 'x', device: 'd', channel: 'TRANSFER', verified: true },
    [], { balance: 10000, recipientAge: null, auth: {} });
  assert.equal(features.auth_telemetry, 0);
  assert.equal(features.failed_before_session, -1);
  assert.equal(features.session_age_minutes, -1);
  assert.equal(features.recipient_age_known, 0);
  assert.equal(features.recipient_age_days, -1);
  assert.equal(features.cold_start, 1);
  assert.deepEqual(Object.keys(features), FEATURES_11);
});

test('the shadow challenger never changes a decision or a balance, and records its recommendation', { skip: !available }, async () => {
  const off = await run(null);
  const on = await run(loadChallenger());
  try {
    assert.deepEqual(on.statuses, off.statuses);
    for (const user of ['alice', 'bob', 'carol']) {
      assert.equal(on.ledger.walletView(user).wallet.balance, off.ledger.walletView(user).wallet.balance);
    }
    const events = on.ledger.analyst(accountScope).events;
    assert.ok(events.every(event => event.risk.challenger && event.risk.challenger.enforced === false));
    assert.ok(events.every(event => event.risk.challenger.probability >= 0 && event.risk.challenger.probability <= 1));
    assert.ok(off.ledger.analyst(accountScope).events.every(event => !event.risk.challenger));
    assert.equal(on.ledger.challengerVersion.startsWith('shadow:phase11-'), true);
    assert.equal(off.ledger.challengerVersion, null);
  } finally { on.ledger.close(); off.ledger.close(); }
});

test('a failing shadow challenger is recorded and never fails or approves a payment by itself', async () => {
  const broken = { version: 'broken', score: () => { throw new Error('shadow failure'); } };
  const off = await run(null);
  const on = await run(broken);
  try {
    assert.deepEqual(on.statuses, off.statuses);
    assert.ok(on.ledger.analyst(accountScope).events.every(event => event.risk.challenger.error === true));
  } finally { on.ledger.close(); off.ledger.close(); }
});

test('a tampered challenger export is refused', { skip: !available }, () => {
  assert.throws(() => loadChallenger(DEFAULT_CHALLENGER.replace('challenger-model.json', 'missing-model.json')));
});
