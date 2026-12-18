import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { once } from 'node:events';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { accountScope, openLedger } from './ledger.js';
import { createWalletServer } from './server.js';
import { modelInfo } from './risk.js';

const fixturePassword = 'fixture-auth-passphrase';
// Exact exercise scores per serving model; a new model must add its own row (the statuses below never change).
const EXERCISE_RISK = {
  '3c63142a5991': [.8797, .9993, undefined, .0547],   // synthetic-data model, archived in models/archive/
  'e4ce910fa0f5': [.3244, .4701, undefined, .0023],   // PaySim + TabFormer model (5-tree run1), archived
  'ca515ee0c88c': [.3404, .4529, undefined, .1683],   // PaySim + TabFormer best-fit model (119 XGB + 100 IF ms=4096), archived
  'f651db789b87': [.0118, .1083, undefined, .0006],   // Phase 6 C_str_recency (81t d3_reg + platt_unified + 100/0/0, FLAG>=0.1793, BLOCK>=0.8000)
};
const account = (username, name) => ({ username, name, password: fixturePassword });

test('account transfers are scored and settled once, with private history and restart persistence', async () => {
  const folder = mkdtempSync(join(tmpdir(), 'clearline-test-'));
  const database = join(folder, 'test.db');
  let ledger = openLedger(database);
  try {
    const from = await ledger.register(account('sender', 'Sender Name'), 'phone-a', '127.0.0.1');
    await ledger.register(account('recipient', 'Recipient Name'), 'phone-b', '127.0.0.1');
    await ledger.register(account('other', 'Another Name'), 'phone-c', '127.0.0.1');
    const session = ledger.access(from.token);
    const credit = { username: 'sender', amount: '1900', key: randomUUID() };
    assert.equal(ledger.credit(credit).id, ledger.credit(credit).id);
    const payment = { source: 'other', recipient: 'recipient', amount: '25.32', key: randomUUID(), note: 'Dinner' };
    const result = ledger.transfer(session, payment);
    assert.equal(result.status, 'APPROVED');
    assert.equal(ledger.transfer(session, payment).id, result.id);
    assert.throws(() => ledger.transfer(session, { ...payment, amount: '26' }), { status: 409 });
    const scored = ledger.analyst(accountScope).events.find(row => row.id === result.id);
    assert.equal(scored.source, 'sender');
    assert.equal(scored.risk.model, modelInfo.version);          // the serving model export
    assert.ok(Number.isFinite(scored.risk.components.supervised));
    assert.ok(Number.isFinite(scored.risk.components.anomaly));
    assert.doesNotThrow(() => ledger.explanation(accountScope, result.id));
    assert.equal(ledger.walletView('other').payments.length, 0);
    ledger.close();
    ledger = openLedger(database);
    assert.equal(ledger.access(from.token).username, 'sender');
    assert.equal(ledger.walletView('sender').wallet.balance, 187468);
    assert.equal(ledger.walletView('recipient').wallet.balance, 2532);
    assert.equal(ledger.walletView('recipient').payments[0].id, result.id);
    ledger.lockSession(accountScope, { wallet: 'sender', session: session.session });
    assert.equal(ledger.access(from.token), null);
  } finally {
    ledger.close();
    rmSync(folder, { recursive: true, force: true });
  }
});

test('risk exercise uses the frozen models, reconstructs SHAP and never creates user records', () => {
  const ledger = openLedger(':memory:');
  try {
    const first = ledger.scenario();
    const second = ledger.scenario();
    assert.equal(first.model, modelInfo.version);
    assert.equal(first.balance, 189700);
    assert.equal(first.frozen, true);
    assert.deepEqual(first.steps.map(step => step.status), ['HELD', 'DECLINED', 'DECLINED', 'APPROVED']);
    assert.deepEqual(first.steps.map(step => step.risk.risk), EXERCISE_RISK[modelInfo.version]);
    assert.deepEqual(second.steps.map(step => step.risk.risk), first.steps.map(step => step.risk.risk));
    const { risk, explanation } = first.steps[1];
    const reconstructed = explanation.baseline + explanation.contributions.reduce((sum, item) => sum + item.value, 0);
    assert.ok(Math.abs(risk.margin - reconstructed) < 1e-5);
    assert.equal(ledger.compare({ amount: '1200' }).length, 2);
    assert.equal(ledger.analyst(accountScope).events.length, 0);
    assert.equal(ledger.listAccounts().length, 0);
  } finally { ledger.close(); }
});

test('HTTP sign-in, admin access, ownership, password resets and logout are enforced', async () => {
  const folder = mkdtempSync(join(tmpdir(), 'clearline-auth-'));
  const database = join(folder, 'test.db');
  const setup = openLedger(database);
  await setup.configureAdmin(fixturePassword);
  await setup.provisionCustomer({ username: 'managed', name: 'Managed Name' });
  setup.close();
  const server = createWalletServer({ database });
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  const url = `http://127.0.0.1:${server.address().port}`;
  const request = (path, { cookie, body, method, origin } = {}) => fetch(`${url}/api/${path}`, {
    method: method ?? (body === undefined ? 'GET' : 'POST'),
    headers: { ...(cookie && { cookie }), ...(body !== undefined && { 'Content-Type': 'application/json', origin: origin ?? url }) },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const cookieFrom = response => response.headers.getSetCookie()[0].split(';')[0];
  try {
    assert.equal((await request('wallet')).status, 401);
    assert.equal((await request('auth/register', { body: account('admin', 'Reserved Name') })).status, 400);
    const registered = await request('auth/register', { body: { ...account('owner', 'Owner Name'), role: 'admin' } });
    assert.equal(registered.status, 201);
    const customerCookie = cookieFrom(registered);
    assert.equal((await registered.json()).account.role, 'customer');
    assert.match(registered.headers.getSetCookie()[0], /HttpOnly; SameSite=Strict/);
    assert.equal((await request('analyst', { cookie: customerCookie })).status, 403);
    assert.equal((await request('scenario', { cookie: customerCookie, body: {} })).status, 403);
    for (const path of ['analyst/overview', 'analyst/audit', 'analyst/shadow', 'analyst/accounts/owner']) {
      assert.equal((await request(path, { cookie: customerCookie })).status, 403);
    }
    assert.equal((await request('analyst/accounts/owner/lock', { cookie: customerCookie, body: {} })).status, 403);
    assert.equal((await request('auth/login', { body: { username: 'admin', password: 'wrong-password-fixture' } })).status, 401);
    const adminResponse = await request('auth/login', { body: { username: 'admin', password: fixturePassword } });
    assert.equal(adminResponse.status, 200);
    const adminCookie = cookieFrom(adminResponse);
    assert.equal((await request('wallet', { cookie: adminCookie })).status, 403);
    assert.equal((await request('analyst/overview', { cookie: adminCookie })).status, 200);
    const shadowResponse = await request('analyst/shadow', { cookie: adminCookie });
    assert.equal(shadowResponse.status, 200);
    assert.equal((await shadowResponse.json()).enforced, false);
    assert.equal((await request('analyst/accounts/owner', { cookie: adminCookie })).status, 200);
    assert.equal((await request('analyst/accounts/nobody', { cookie: adminCookie })).status, 404);
    const initial = await (await request('analyst/accounts', { cookie: adminCookie })).json();
    assert.equal(initial.find(item => item.username === 'managed').awaiting_password, 1);
    assert.equal((await request('analyst/accounts/managed/password', { method: 'PUT', cookie: customerCookie, body: { password: fixturePassword } })).status, 403);
    assert.equal((await request('analyst/accounts/managed/password', { method: 'PUT', cookie: adminCookie, body: { password: fixturePassword } })).status, 200);
    const managed = await request('auth/login', { body: { username: 'managed', password: fixturePassword } });
    assert.equal(managed.status, 200);
    const managedCookie = cookieFrom(managed);
    assert.equal((await request('transfers', { cookie: managedCookie, origin: 'http://example.org', body: {} })).status, 403);
    assert.equal((await request('analyst/credits', { cookie: adminCookie, body: { username: 'owner', amount: '40', key: randomUUID() } })).status, 201);
    assert.equal((await (await request('wallet', { cookie: managedCookie })).json()).wallet.balance, 0);
    assert.equal((await (await request('wallet', { cookie: customerCookie })).json()).wallet.balance, 4000);
    assert.equal((await request('analyst/accounts/managed/password', { method: 'PUT', cookie: adminCookie, body: { password: 'replacement-fixture-password' } })).status, 200);
    assert.equal((await request('wallet', { cookie: managedCookie })).status, 401);
    assert.equal((await request('auth/logout', { cookie: customerCookie, body: {} })).status, 200);
    assert.equal((await request('wallet', { cookie: customerCookie })).status, 401);
  } finally {
    await new Promise(resolve => server.close(resolve));
    rmSync(folder, { recursive: true, force: true });
  }
});

test('administrator overview, customer profile, wallet lock and audit log', async () => {
  const ledger = openLedger(':memory:');
  try {
    const sender = await ledger.register(account('sender', 'Sender Name'), 'phone-a', '127.0.0.1');
    await ledger.register(account('recipient', 'Recipient Name'), 'phone-b', '127.0.0.1');
    ledger.credit({ username: 'sender', amount: '500', key: randomUUID() }, 'admin');
    const session = ledger.access(sender.token);
    const sent = ledger.transfer(session, { recipient: 'recipient', amount: '12.50', key: randomUUID(), note: '' });
    const overview = ledger.overview(accountScope);
    assert.equal(overview.decided, 1);
    assert.equal(overview.byStatus[sent.status].count, 1);
    assert.equal(overview.days.length, 14);
    assert.equal(overview.histogram.reduce((sum, bin) => sum + bin.APPROVED + bin.HELD + bin.DECLINED, 0), sent.status === 'INSUFFICIENT_FUNDS' ? 0 : 1);
    assert.equal(overview.accounts.total, 2);
    const profile = ledger.customerProfile(accountScope, 'sender');
    assert.equal(profile.wallet.id, 'sender');
    assert.ok(profile.payments.some(row => row.id === sent.id && row.direction === 'out'));
    assert.equal(profile.stats.activeSessions, 1);
    assert.throws(() => ledger.customerProfile(accountScope, 'nobody'), { status: 404 });
    assert.equal(ledger.lockWallet(accountScope, 'sender', 'admin').locked, 1);
    assert.equal(ledger.access(sender.token), null);
    assert.equal(ledger.customerProfile(accountScope, 'sender').stats.activeSessions, 0);
    const log = ledger.auditLog();
    assert.deepEqual(log.map(row => row.action), ['wallet_sessions_locked', 'wallet_credited']);
    assert.ok(log.every(row => row.actor === 'admin'));
  } finally { ledger.close(); }
});
