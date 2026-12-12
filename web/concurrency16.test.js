// Phase 16: wallet concurrency, idempotency and money conservation across independent
// connections (worker threads) to one database file. Disposable database; fixture credentials.
import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { test } from 'node:test';
import { Worker } from 'node:worker_threads';
import { openLedger } from './ledger.js';

const WORKERS = 4;
const fixture = 'fixture-concurrency-passphrase';
const run = (database, token, transfers) => new Promise((resolve, reject) => {
  const worker = new Worker(new URL('./concurrency16-worker.mjs', import.meta.url), { workerData: { database, token, transfers } });
  worker.once('message', resolve);
  worker.once('error', reject);
});

async function wallet(database, credit) {
  const ledger = openLedger(database);
  const alice = await ledger.register({ username: 'alice', name: 'Alice Name', password: fixture }, 'device-a', '127.0.0.1');
  for (const user of ['bob', 'carol']) await ledger.register({ username: user, name: `${user} Name`, password: fixture }, `device-${user}`, '127.0.0.1');
  ledger.credit({ username: 'alice', amount: credit, key: randomUUID() }, 'admin');
  return { ledger, token: alice.token };
}

const balances = database => {
  const db = new DatabaseSync(database, { readOnly: true });
  try { return Object.fromEntries(db.prepare("SELECT id, balance FROM wallets WHERE workspace = 'clearline-accounts'").all().map(w => [w.id, w.balance])); }
  finally { db.close(); }
};

test('concurrent duplicates settle once, conflicting reuse is refused, and money is conserved', async () => {
  const folder = mkdtempSync(join(tmpdir(), 'clearline-p16-'));
  const database = join(folder, 'wallet.db');
  const { ledger, token } = await wallet(database, '1000');
  try {
    const shared = Array.from({ length: 10 }, () => randomUUID());
    const conflict = Array.from({ length: 5 }, () => randomUUID());
    const plans = Array.from({ length: WORKERS }, (_, w) => [
      ...shared.map(key => ({ key, recipient: 'bob', amount: '7.00' })),
      ...conflict.map(key => ({ key, recipient: 'bob', amount: `${5 + w}.00` })),
      ...Array.from({ length: 15 }, () => ({ key: randomUUID(), recipient: 'carol', amount: '3.00' })),
    ]);
    const results = (await Promise.all(plans.map(plan => run(database, token, plan)))).flat();
    assert.equal(results.filter(r => r.error && r.error !== 409).length, 0, 'no unexpected errors (busy database, crashes)');
    for (const key of shared) {
      const answers = results.filter(r => r.key === key);
      assert.equal(answers.length, WORKERS);
      assert.equal(new Set(answers.map(r => r.id)).size, 1, 'every replay returns the same payment');
      assert.equal(new Set(answers.map(r => r.status)).size, 1, 'and the same status');
    }
    for (const key of conflict) {
      const answers = results.filter(r => r.key === key);
      const winners = new Set(answers.filter(r => r.id).map(r => r.amount));
      assert.equal(winners.size, 1, 'exactly one amount owns a reference');
      assert.equal(answers.filter(r => r.error === 409).length + answers.filter(r => r.id).length, WORKERS);
    }
    const db = new DatabaseSync(database, { readOnly: true });
    let approved;
    try {
      const perKey = db.prepare("SELECT request_key, COUNT(*) AS n FROM payments WHERE channel = 'TRANSFER' GROUP BY request_key HAVING n > 1").all();
      assert.equal(perKey.length, 0, 'one payment row per request key');
      approved = db.prepare("SELECT COALESCE(SUM(cents), 0) AS s FROM payments WHERE channel = 'TRANSFER' AND status = 'APPROVED'").get().s;
    } finally { db.close(); }
    const after = balances(database);
    assert.equal(after.alice + after.bob + after.carol, 100_000, 'only the $1,000 credit ever entered');
    assert.equal(after.alice, 100_000 - approved, 'the sender lost exactly the approved amount');
    assert.ok(Object.values(after).every(value => value >= 0));
  } finally {
    ledger.close();
    rmSync(folder, { recursive: true, force: true });
  }
});

test('a concurrent drain race can never overdraw the wallet', async () => {
  const folder = mkdtempSync(join(tmpdir(), 'clearline-p16-'));
  const database = join(folder, 'wallet.db');
  const { ledger, token } = await wallet(database, '50');
  try {
    const plans = Array.from({ length: WORKERS }, () => [{ key: randomUUID(), recipient: 'bob', amount: '40.00' }]);
    const results = (await Promise.all(plans.map(plan => run(database, token, plan)))).flat();
    assert.ok(results.filter(r => r.status === 'APPROVED').length <= 1, 'at most one $40 transfer fits a $50 balance');
    const after = balances(database);
    assert.ok(after.alice >= 0);
    assert.equal(after.alice + after.bob, 5_000);
  } finally {
    ledger.close();
    rmSync(folder, { recursive: true, force: true });
  }
});
