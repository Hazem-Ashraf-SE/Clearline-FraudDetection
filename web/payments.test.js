import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { accountScope, openLedger } from './ledger.js';

const password = 'fixture-auth-passphrase';
const person = (username, name) => ({ username, name, password });
const send = (ledger, access, recipient, amount, key = randomUUID()) => ledger.transfer(access, { recipient, amount, key, note: '' });
const balance = (ledger, username) => ledger.walletView(username).wallet.balance;

async function setup(ledger, credit = '1000') {
  const a = await ledger.register(person('alice', 'Alice Name'), 'device-a', '127.0.0.1');
  await ledger.register(person('bob', 'Bob Name'), 'device-b', '127.0.0.1');
  await ledger.register(person('carol', 'Carol Name'), 'device-c', '127.0.0.1');
  ledger.credit({ username: 'alice', amount: credit, key: randomUUID() }, 'admin');
  return ledger.access(a.token);
}

test('duplicate requests settle once and money is conserved across two connections to one database', async () => {
  const folder = mkdtempSync(join(tmpdir(), 'clearline-pay-'));
  const database = join(folder, 'pay.db');
  const first = openLedger(database);
  try {
    const alice = await setup(first, '100');
    const key = randomUUID();
    const once = send(first, alice, 'bob', '10', key);
    assert.equal(send(first, alice, 'bob', '10', key).id, once.id);
    assert.equal(balance(first, 'alice'), 9000);
    const second = openLedger(database);                       // a second process on the same file
    try {
      const statuses = [];
      for (let i = 0; i < 12; i++) statuses.push(send(i % 2 ? second : first, alice, i % 3 ? 'bob' : 'carol', '9').status);
      const total = ['alice', 'bob', 'carol'].reduce((sum, user) => sum + balance(first, user), 0);
      assert.equal(total, 10000);                               // only the $100 credit ever entered
      assert.ok(balance(first, 'alice') >= 0);
      assert.ok(statuses.includes('INSUFFICIENT_FUNDS') || statuses.some(s => s !== 'APPROVED'));
    } finally { second.close(); }
  } finally {
    first.close();
    rmSync(folder, { recursive: true, force: true });
  }
});

test('scoring or policy failure fails closed: nothing is recorded and no money moves', async () => {
  const ledger = openLedger(':memory:', { decide: () => { throw new Error('policy failure'); } });
  try {
    const alice = await setup(ledger);
    assert.throws(() => send(ledger, alice, 'bob', '20'), /policy failure/);
    assert.equal(balance(ledger, 'alice'), 100000);
    assert.equal(ledger.analyst(accountScope).events.length, 0);
  } finally { ledger.close(); }
  assert.throws(() => openLedger(':memory:', { policy: 'no-such-policy' }));
});

async function held(amount = '300') {
  const ledger = openLedger(':memory:');
  const alice = await setup(ledger);
  const result = send(ledger, alice, 'bob', amount);                 // W1: no baseline, above $250
  return { ledger, alice, result };
}

test('held payments move no money until an administrator releases them; release is one-way and audited', async () => {
  const { ledger, result } = await held();
  try {
    assert.equal(result.status, 'HELD');
    const event = ledger.analyst(accountScope).events.find(row => row.id === result.id);
    assert.equal(event.risk.modelDecision, 'ALLOW');
    assert.deepEqual(event.risk.policy.rules, ['W1_new_wallet_limit']);
    assert.equal(event.risk.policy.version, 'wallet-policy-2');
    assert.equal(event.risk.telemetry.country, null);
    assert.equal(balance(ledger, 'alice'), 100000);
    assert.equal(ledger.resolveHold(accountScope, result.id, { note: 'Called the customer' }, 'admin', 'release').status, 'APPROVED');
    assert.equal(balance(ledger, 'alice'), 70000);
    assert.equal(balance(ledger, 'bob'), 30000);
    assert.throws(() => ledger.resolveHold(accountScope, result.id, {}, 'admin', 'release'), { status: 409 });
    assert.throws(() => ledger.resolveHold(accountScope, result.id, {}, 'admin', 'reject'), { status: 409 });
    assert.ok(ledger.auditLog().some(row => row.action === 'payment_released' && row.target === result.id));
  } finally { ledger.close(); }
});

test('release is refused for reported payments and locked sessions; reject is final', async () => {
  let { ledger, result } = await held();
  try {
    ledger.review(accountScope, 'alice', result.id, { response: 'unrecognized' });
    assert.throws(() => ledger.resolveHold(accountScope, result.id, {}, 'admin', 'release'), { status: 409 });
    assert.equal(ledger.resolveHold(accountScope, result.id, { note: 'Customer reported it' }, 'admin', 'reject').status, 'DECLINED');
    assert.throws(() => ledger.resolveHold(accountScope, result.id, {}, 'admin', 'release'), { status: 409 });
    assert.equal(balance(ledger, 'alice'), 100000);
  } finally { ledger.close(); }
  ({ ledger, result } = await held());
  try {
    ledger.lockWallet(accountScope, 'alice', 'admin');
    assert.throws(() => ledger.resolveHold(accountScope, result.id, {}, 'admin', 'release'), { status: 409 });
    assert.equal(balance(ledger, 'alice'), 100000);
  } finally { ledger.close(); }
});

test('insufficient funds are reported, never held or settled', async () => {
  const ledger = openLedger(':memory:');
  try {
    const alice = await setup(ledger, '100');
    const result = send(ledger, alice, 'bob', '150');
    assert.equal(result.status, 'INSUFFICIENT_FUNDS');
    assert.equal(balance(ledger, 'alice'), 10000);
  } finally { ledger.close(); }
});

test('failed sign-ins before a session and a password reset feed W6 and W7', async () => {
  const ledger = openLedger(':memory:');
  try {
    await setup(ledger);
    for (let i = 0; i < 3; i++) await assert.rejects(ledger.login({ username: 'alice', password: 'wrong-password-fixture' }, 'device-x', '127.0.0.1'), { status: 401 });
    const session = ledger.access((await ledger.login(person('alice'), 'device-x', '127.0.0.1')).token);
    const result = send(ledger, session, 'bob', '60');
    const event = ledger.analyst(accountScope).events.find(row => row.id === result.id);
    assert.equal(event.risk.telemetry.failedBeforeSession, 3);
    assert.ok(event.risk.policy.rules.includes('W6_failed_signins_before_session'));
    assert.equal(result.status, 'HELD');
    await ledger.provisionCustomer({ username: 'dave', name: 'Dave Name', openingBalance: '500' });
    await ledger.setCustomerPassword('dave', password, 'admin');             // activation: not a reset
    let dave = ledger.access((await ledger.login(person('dave'), 'device-d', '127.0.0.1')).token);
    assert.equal(send(ledger, dave, 'bob', '60').status, 'APPROVED');
    await ledger.setCustomerPassword('dave', 'replacement-fixture-password', 'admin');
    dave = ledger.access((await ledger.login({ username: 'dave', password: 'replacement-fixture-password' }, 'device-d', '127.0.0.1')).token);
    const reset = send(ledger, dave, 'carol', '60');
    assert.equal(reset.status, 'HELD');
    assert.ok(ledger.analyst(accountScope).events.find(row => row.id === reset.id).risk.policy.rules.includes('W7_recent_credential_change'));
    assert.ok(ledger.analyst(accountScope).sessions.every(row => row.country === ''));     // never assumed
  } finally { ledger.close(); }
});

test('the rollback policy wallet-policy-1 is still selectable', async () => {
  const ledger = openLedger(':memory:', { policy: 'wallet-policy-1' });
  try {
    const alice = await setup(ledger);
    const held = send(ledger, alice, 'bob', '300');
    assert.equal(ledger.analyst(accountScope).events.find(row => row.id === held.id).risk.policy.version, 'wallet-policy-1');
  } finally { ledger.close(); }
});

test('HTTP: only administrators can release a hold, once; the health check reports the active policy', async () => {
  const { createWalletServer } = await import('./server.js');
  const { once } = await import('node:events');
  const folder = mkdtempSync(join(tmpdir(), 'clearline-http-'));
  const database = join(folder, 'http.db');
  const setupLedger = openLedger(database);
  await setupLedger.configureAdmin(password);
  setupLedger.close();
  const server = createWalletServer({ database });
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  const url = `http://127.0.0.1:${server.address().port}`;
  const call = (path, { cookie, body, method } = {}) => fetch(`${url}/api/${path}`, { method: method ?? (body ? 'POST' : 'GET'),
    headers: { ...(cookie && { cookie }), ...(body && { 'Content-Type': 'application/json', origin: url }) }, body: body && JSON.stringify(body) });
  const jar = response => response.headers.getSetCookie()[0].split(';')[0];
  try {
    const alice = jar(await call('auth/register', { body: person('alice', 'Alice Name') }));
    await call('auth/register', { body: person('bob', 'Bob Name') });
    const admin = jar(await call('auth/login', { body: { username: 'admin', password } }));
    assert.equal((await call('analyst/credits', { cookie: admin, body: { username: 'alice', amount: '1000', key: randomUUID() } })).status, 201);
    const held = await (await call('transfers', { cookie: alice, body: { recipient: 'bob', amount: '300', key: randomUUID(), note: '' } })).json();
    assert.equal(held.status, 'HELD');
    assert.equal((await call(`payments/${held.id}/release`, { cookie: alice, body: {} })).status, 403);
    assert.equal((await (await call(`payments/${held.id}/release`, { cookie: admin, body: { note: 'Verified by phone' } })).json()).status, 'APPROVED');
    assert.equal((await call(`payments/${held.id}/release`, { cookie: admin, body: {} })).status, 409);
    assert.equal((await (await call('wallet', { cookie: alice })).json()).wallet.balance, 70000);
    assert.equal((await (await fetch(`${url}/health`)).json()).policy, 'wallet-policy-2');
  } finally {
    await new Promise(resolve => server.close(resolve));
    rmSync(folder, { recursive: true, force: true });
  }
});
