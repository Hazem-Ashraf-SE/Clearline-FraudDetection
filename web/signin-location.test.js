// Sign-in location: offline lookup, validation, storage, display data, and no effect on payment decisions.
import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { test } from 'node:test';
import { describeSignInLocation, locate } from './geo.js';
import { accountScope, openLedger } from './ledger.js';
import { createWalletServer } from './server.js';

const password = 'fixture-location-passphrase';

test('coordinates resolve offline to the right country and nearest city', () => {
  for (const [lat, lon, country, city] of [[30.0444, 31.2357, 'EG', 'Cairo'], [31.2001, 29.9187, 'EG', 'Alexandria'],
    [51.5072, -0.1276, 'GB', 'London'], [24.7136, 46.6753, 'SA', 'Riyadh'], [41.9029, 12.4534, 'IT', 'Rome']]) {
    const place = locate(lat, lon);
    assert.equal(place.country, country);
    assert.equal(place.city, city);
  }
  assert.equal(locate(30, -40).country, null);                       // open ocean: no country is invented
});

test('only a valid browser report is trusted', () => {
  assert.equal(describeSignInLocation({ latitude: 30.0444, longitude: 31.2357, accuracy: 35.4 }).accuracyM, 35);
  assert.deepEqual(describeSignInLocation({ status: 'denied' }), { status: 'denied' });
  for (const bad of [{ latitude: 'x', longitude: 1, accuracy: 1 }, { latitude: 91, longitude: 0, accuracy: 5 },
    { latitude: 1, longitude: 181, accuracy: 5 }, { latitude: 1, longitude: 1, accuracy: -1 }, { status: 'shared' }]) {
    assert.equal(describeSignInLocation(bad).status, 'invalid');
  }
  assert.deepEqual(describeSignInLocation(undefined), { status: 'not_shared' });
});

test('a sign-in over HTTP records country, city, accuracy and address, never coordinates', async () => {
  const folder = mkdtempSync(join(tmpdir(), 'clearline-loc-'));
  const database = join(folder, 'wallet.db');
  const server = createWalletServer({ database, challenger: null });
  await new Promise(done => server.listen(0, '127.0.0.1', done));
  const base = `http://127.0.0.1:${server.address().port}/api`;
  const post = (path, body) => fetch(`${base}/${path}`, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) });
  try {
    assert.equal((await post('auth/register', { username: 'layla', name: 'Layla Test', password,
      location: { latitude: 31.2001, longitude: 29.9187, accuracy: 18 } })).status, 201);
    assert.equal((await post('auth/login', { username: 'layla', password, location: { status: 'denied' } })).status, 200);
    assert.equal((await post('auth/login', { username: 'layla', password })).status, 200);
    const db = new DatabaseSync(database, { readOnly: true });
    try {
      const rows = db.prepare('SELECT * FROM signin_locations ORDER BY at, rowid').all();
      assert.equal(rows.length, 3);
      assert.deepEqual({ ...rows[0] }, { workspace: accountScope, wallet: 'layla', session: rows[0].session, at: rows[0].at, status: 'shared',
        country: 'EG', country_name: 'Egypt', city: 'Alexandria', accuracy_m: 18, ip: '127.0.0.1' });
      assert.deepEqual(rows.slice(1).map(r => r.status), ['denied', 'not_shared']);
      const columns = db.prepare('PRAGMA table_info(signin_locations)').all().map(c => c.name);
      assert.ok(!columns.some(name => /lat|lon|coord/i.test(name)), 'exact coordinates are never stored');
      assert.ok(db.prepare("SELECT COUNT(*) AS n FROM signins WHERE country != ''").get().n === 0, 'the scoring country stays unknown');
    } finally { db.close(); }
  } finally {
    await new Promise(done => server.close(done));
    rmSync(folder, { recursive: true, force: true });
  }
});

test('sharing a location never changes a payment decision or its features', async () => {
  const run = async location => {
    const ledger = openLedger(':memory:');
    try {
      const a = await ledger.register({ username: 'alice', name: 'Alice Test', password }, 'device-a', '127.0.0.1', location);
      await ledger.register({ username: 'bob', name: 'Bob Test', password }, 'device-b', '127.0.0.1');
      ledger.credit({ username: 'alice', amount: '900', key: randomUUID() }, 'admin');
      const access = ledger.access(a.token);
      const results = ['20', '35', '400', '700'].map(amount => ledger.transfer(access, { recipient: 'bob', amount, key: randomUUID(), note: '' }));
      const events = ledger.analyst(accountScope).events.filter(e => e.channel === 'TRANSFER');
      const session = ledger.analyst(accountScope).sessions.find(s => s.wallet === 'alice');
      return { statuses: results.map(r => r.status), risks: events.map(e => [e.risk.risk, e.risk.decision, e.risk.policy?.rules]), session };
    } finally { ledger.close(); }
  };
  const without = await run(undefined);
  const shared = await run(describeSignInLocation({ latitude: 51.5072, longitude: -0.1276, accuracy: 12 }));
  assert.deepEqual(shared.statuses, without.statuses);
  assert.deepEqual(shared.risks, without.risks);
  assert.equal(shared.session.location_country, 'GB');
  assert.equal(shared.session.city, 'London');
  assert.equal(without.session.location_status, 'not_requested');
});
