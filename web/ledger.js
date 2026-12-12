import { createHash, randomBytes, randomUUID } from 'node:crypto';
import { DatabaseSync } from 'node:sqlite';
import { extractFeatures, modelInfo, scorePayment, treeShap } from './risk.js';
import { passwordHash, validPassword, verifyPassword } from './passwords.js';
import { applyPolicy, POLICIES, POLICY_VERSION } from './policy.js';
import { identifyProduction, observeShadow, shadowSummary } from './shadow-monitor.js';
import { W1_CANDIDATES } from './policy-candidate.js';

const hash = value => createHash('sha256').update(value).digest('hex');
const id = () => randomUUID();
const home = { device: 'trusted-phone', country: 'EG', ip: '192.0.2.10', session: 'exercise-trusted' };
const remote = { device: 'unfamiliar-device', country: 'GB', ip: '198.51.100.25', session: 'exercise-unfamiliar' };
const at = value => Date.parse(value);
export const accountScope = 'clearline-accounts';
export const sessionSeconds = 8 * 60 * 60;
const usernameOf = value => typeof value === 'string' ? value.trim().toLowerCase() : '';
const validUsername = value => /^[a-z][a-z0-9_.-]{2,31}$/.test(value);
const reserve = '@reserve';
const usd = cents => `$${(cents / 100).toFixed(2)}`;

export class RequestError extends Error {
  constructor(status, message) { super(message); this.status = status; }
}

export function readAmount(value) {
  if (typeof value !== 'string' || !/^\d{1,5}(?:\.\d{1,2})?$/.test(value)) {
    throw new RequestError(400, 'Enter a dollar amount with up to two decimal places.');
  }
  const [dollars, cents = ''] = value.split('.');
  const total = Number(dollars) * 100 + Number(cents.padEnd(2, '0'));
  if (total < 1) throw new RequestError(400, 'Enter an amount greater than zero.');
  return total;
}

// `policy` selects the wallet policy (rollback: wallet-policy-1); `decide` is replaceable only for failure tests.
// `challenger`: an optional Phase 11 shadow scorer (web/challenger.js); it is recorded, never enforced.
export function openLedger(path, { policy: policyVersion = POLICY_VERSION, decide = applyPolicy, challenger = null,
  w1Candidate: candidateMode = 'off', observe = observeShadow } = {}) {
  if (!POLICIES.includes(policyVersion)) throw new Error(`Unknown wallet policy ${policyVersion}`);
  if (!W1_CANDIDATES.includes(candidateMode)) throw new Error('Unknown W1 shadow candidate');
  let monitorFailures = 0;
  const db = new DatabaseSync(path, { timeout: 5000 });
  db.exec(`
    PRAGMA journal_mode = WAL;
    PRAGMA foreign_keys = ON;
    CREATE TABLE IF NOT EXISTS workspaces (id TEXT PRIMARY KEY, token_hash TEXT UNIQUE NOT NULL);
    CREATE TABLE IF NOT EXISTS wallets (
      workspace TEXT NOT NULL REFERENCES workspaces(id), id TEXT NOT NULL, name TEXT NOT NULL,
      initials TEXT NOT NULL, country TEXT NOT NULL, balance INTEGER NOT NULL CHECK(balance >= 0),
      kind TEXT NOT NULL, created INTEGER NOT NULL, PRIMARY KEY(workspace, id)
    );
    CREATE TABLE IF NOT EXISTS payments (
      workspace TEXT NOT NULL REFERENCES workspaces(id), id TEXT PRIMARY KEY, source TEXT NOT NULL,
      destination TEXT, label TEXT NOT NULL, cents INTEGER NOT NULL CHECK(cents > 0), at INTEGER NOT NULL,
      channel TEXT NOT NULL, status TEXT NOT NULL, note TEXT NOT NULL, context TEXT NOT NULL, features TEXT NOT NULL,
      risk TEXT NOT NULL, learn INTEGER NOT NULL, request_key TEXT, session TEXT NOT NULL,
      FOREIGN KEY(workspace, source) REFERENCES wallets(workspace, id),
      FOREIGN KEY(workspace, destination) REFERENCES wallets(workspace, id),
      UNIQUE(workspace, source, request_key)
    );
    CREATE TABLE IF NOT EXISTS alerts (
      payment TEXT PRIMARY KEY REFERENCES payments(id), response TEXT,
      case_status TEXT NOT NULL DEFAULT 'OPEN', analyst_note TEXT NOT NULL DEFAULT ''
    );
    CREATE TABLE IF NOT EXISTS signins (
      workspace TEXT NOT NULL, wallet TEXT NOT NULL, session TEXT NOT NULL, at INTEGER NOT NULL,
      country TEXT NOT NULL, device TEXT NOT NULL, verified INTEGER NOT NULL, frozen INTEGER NOT NULL DEFAULT 0,
      PRIMARY KEY(workspace, wallet, session), FOREIGN KEY(workspace, wallet) REFERENCES wallets(workspace, id)
    );
    CREATE INDEX IF NOT EXISTS wallet_source ON payments(workspace, source, at);
    CREATE INDEX IF NOT EXISTS wallet_destination ON payments(workspace, destination, at);
    CREATE TABLE IF NOT EXISTS accounts (
      username TEXT PRIMARY KEY, name TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('customer', 'admin')),
      salt BLOB NOT NULL, digest BLOB NOT NULL
    );
    CREATE TABLE IF NOT EXISTS access_sessions (
      token_hash TEXT PRIMARY KEY, id TEXT NOT NULL UNIQUE, username TEXT NOT NULL REFERENCES accounts(username),
      device TEXT NOT NULL, ip TEXT NOT NULL, expires INTEGER NOT NULL
    );
    CREATE TABLE IF NOT EXISTS account_enrollment (username TEXT PRIMARY KEY REFERENCES accounts(username));
    CREATE TABLE IF NOT EXISTS admin_audit (
      id TEXT PRIMARY KEY, at INTEGER NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL,
      target TEXT NOT NULL, detail TEXT NOT NULL DEFAULT ''
    );
    CREATE INDEX IF NOT EXISTS audit_time ON admin_audit(at);
    CREATE TABLE IF NOT EXISTS auth_failures (username TEXT NOT NULL, at INTEGER NOT NULL, ip TEXT NOT NULL, device TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS auth_failure_time ON auth_failures(username, at);
    CREATE TABLE IF NOT EXISTS credential_events (username TEXT NOT NULL, at INTEGER NOT NULL, kind TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS payment_reviews (
      payment TEXT NOT NULL REFERENCES payments(id), at INTEGER NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL,
      note TEXT NOT NULL DEFAULT ''
    );
    -- Where a customer signed in, as reported by their browser with permission (web/geo.js). Record and
    -- display only: fraud scoring does not read this table. Exact coordinates are never stored.
    CREATE TABLE IF NOT EXISTS signin_locations (
      workspace TEXT NOT NULL, wallet TEXT NOT NULL, session TEXT NOT NULL, at INTEGER NOT NULL,
      status TEXT NOT NULL, country TEXT, country_name TEXT, city TEXT, accuracy_m INTEGER, ip TEXT NOT NULL,
      PRIMARY KEY(workspace, wallet, session)
    );
  `);

  // Authentication telemetry for the session that submits a payment (only what this wallet observes).
  function authContext(payment) {
    if (!payment.session) return {};
    const session = db.prepare('SELECT username, expires FROM access_sessions WHERE id = ?').get(payment.session);
    if (!session) return {};
    const started = session.expires - sessionSeconds * 1000;
    const failed = db.prepare('SELECT COUNT(*) AS n FROM auth_failures WHERE username = ? AND at BETWEEN ? AND ?')
      .get(session.username, started - 3_600_000, started).n;
    const reset = db.prepare("SELECT MAX(at) AS at FROM credential_events WHERE username = ? AND kind = 'reset'").get(session.username).at;
    return { failedBeforeSession: failed, credentialChangeHours: reset == null ? null : Math.max(0, (payment.at - reset) / 3_600_000),
      sessionAgeMinutes: Math.max(0, Math.round((payment.at - started) / 60_000)) };
  }

  // Every administrator change is recorded; the log is append-only through this module.
  function audit(actor, action, target, detail = '') {
    db.prepare('INSERT INTO admin_audit VALUES (?, ?, ?, ?, ?, ?)').run(id(), Date.now(), actor, action, target, detail);
  }

  const wallet = (scope, key) => db.prepare('SELECT * FROM wallets WHERE workspace = ? AND id = ?').get(scope, key);
  const walletFields = 'id, name, initials, country, balance, kind';
  const details = `SELECT p.*, a.response, a.case_status, a.analyst_note FROM payments p LEFT JOIN alerts a ON a.payment = p.id`;

  function atomic(work) {
    db.exec('BEGIN IMMEDIATE');
    try {
      const result = work();
      db.exec('COMMIT');
      return result;
    } catch (error) {
      db.exec('ROLLBACK');
      throw error;
    }
  }

  function createWallet(scope, [key, name, initials, country, balance], kind = 'contact', created = Date.now()) {
    db.prepare('INSERT INTO wallets VALUES (?, ?, ?, ?, ?, ?, ?, ?)').run(scope, key, name, initials, country, balance, kind, created);
  }

  function signin(scope, key, context, time, verified) {
    db.prepare('INSERT INTO signins VALUES (?, ?, ?, ?, ?, ?, ?, 0)').run(scope, key, context.session, time, context.country, context.device, Number(verified));
  }

  function history(scope, source, time) {
    return db.prepare("SELECT at, cents, channel, destination, context, learn FROM payments WHERE workspace = ? AND source = ? AND at <= ? AND features != '{}' ORDER BY at, rowid")
      .all(scope, source, time).map(({ context, destination, ...row }) => ({ ...JSON.parse(context), ...row, recipient: destination }));
  }

  function settle(scope, source, destination, cents) {
    const changed = db.prepare('UPDATE wallets SET balance = balance - ? WHERE workspace = ? AND id = ? AND balance >= ?')
      .run(cents, scope, source, cents);
    if (!changed.changes) return false;
    if (destination) db.prepare('UPDATE wallets SET balance = balance + ? WHERE workspace = ? AND id = ?')
      .run(cents, scope, destination);
    return true;
  }

  function authorize(scope, payment) {
    const source = wallet(scope, payment.source);
    const destination = payment.recipient && wallet(scope, payment.recipient);
    const active = db.prepare('SELECT frozen FROM signins WHERE workspace = ? AND wallet = ? AND session = ?')
      .get(scope, source.id, payment.session);
    const recipientAge = destination ? Math.max(0, Math.floor((payment.at - destination.created) / 86_400_000)) : null;
    const past = active?.frozen ? [] : history(scope, payment.source, payment.at);
    const features = active?.frozen ? {} : extractFeatures({ ...payment, recipientCountry: destination?.country, recipientAge }, past);
    const start = performance.now();
    const context = { cents: payment.cents, balance: source.balance, recipient: destination?.id, recipientAge, history: past,
      at: payment.at, auth: authContext(payment) };
    // Any exception here propagates and rolls back the enclosing transaction: no unscored payment can settle.
    const risk = active?.frozen ? { decision: 'BLOCK', modelDecision: null, reasons: ['This sign-in session was already locked.'],
      gate: 'locked_session' } : {
      ...decide(scorePayment(features), features, context, policyVersion),
      model: modelInfo.version, inferenceMs: Number((performance.now() - start).toFixed(3)),
      telemetry: { country: payment.country ?? null, device: payment.device ? 'observed' : null,
        ...(payment.session && authContext(payment)) },
    };
    // Phase 11 shadow: recorded for comparison only. It never changes the decision, and its own
    // failure is recorded instead of failing the payment.
    if (challenger && !active?.frozen) {
      try { risk.challenger = observe(challenger, { ...payment, recipient: destination?.id }, past, context, risk, features, candidateMode); }
      catch { monitorFailures++; risk.challenger = { version: challenger.version, error: true, failure: 'shadow_monitor_failed', enforced: false }; }
    }
    let status = risk.decision === 'BLOCK' ? 'DECLINED' : risk.decision === 'FLAG' ? 'HELD' : 'APPROVED';
    if (status === 'APPROVED' && !settle(scope, source.id, destination?.id, payment.cents)) status = 'INSUFFICIENT_FUNDS';
    if (risk.takeover) db.prepare('UPDATE signins SET frozen = 1 WHERE workspace = ? AND wallet = ? AND session = ?').run(scope, source.id, payment.session);
    const key = id();
    const learn = Number(status === 'APPROVED' && payment.verified && !features.recent_location_change &&
      !(features.is_new_country && (features.is_new_device || features.is_new_ip)));
    db.prepare(`INSERT INTO payments VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`).run(scope, key,
      source.id, destination?.id ?? null, destination?.name ?? payment.label, payment.cents, payment.at,
      payment.channel, status, payment.note ?? '', JSON.stringify({ device: payment.device, country: payment.country, ip: payment.ip }),
      JSON.stringify(features), JSON.stringify(risk), learn, payment.requestKey ?? null, payment.session);
    if (status === 'DECLINED' || status === 'HELD') db.prepare('INSERT INTO alerts(payment) VALUES (?)').run(key);
    return { id: key, status, label: destination?.name ?? payment.label, cents: payment.cents, at: payment.at,
      sessionLocked: Boolean(risk.takeover || active?.frozen) };
  }

  function shadowMonitor(scope) {
    const rows = db.prepare("SELECT id, status, at, risk FROM payments WHERE workspace = ? AND json_type(risk, '$.challenger') = 'object' ORDER BY at DESC, rowid DESC")
      .all(scope).map(row => {
        const risk = JSON.parse(row.risk), shadow = risk.challenger;
        return { productionVersion: risk.model, productionIdentity: 'legacy_unrecorded', identity: 'legacy_unrecorded',
          modelScore: risk.risk, modelDecision: risk.modelDecision, liveDecision: risk.decision, livePolicy: risk.policy?.version,
          rules: risk.policy?.rules ?? [], missingFeatures: ['legacy_monitor_metadata'], decisionLatencyMs: risk.inferenceMs,
          effectiveRecommendation: ['BLOCK', 'FLAG'].includes(risk.modelDecision) ? risk.modelDecision : shadow.recommendation,
          ...shadow, transactionReference: row.id, actualOutcome: row.status, timestamp: new Date(row.at).toISOString() };
      });
    return shadowSummary(rows, Boolean(challenger), { monitorFailures, candidateMode });
  }

  function provisionScope() {
    db.prepare('INSERT OR IGNORE INTO workspaces VALUES (?, ?)').run(accountScope, hash(accountScope));
  }

  function createAccess(account, device, ip, location = { status: 'not_requested' }) {
    const token = randomBytes(32).toString('hex');
    const session = id();
    const now = Date.now();
    db.prepare('DELETE FROM access_sessions WHERE expires <= ?').run(now);
    db.prepare('INSERT INTO access_sessions VALUES (?, ?, ?, ?, ?, ?)')
      .run(hash(token), session, account.username, device, ip, now + sessionSeconds * 1000);
    // The scoring country stays unknown (''): browser location is recorded separately and does not feed decisions.
    if (account.role === 'customer') {
      signin(accountScope, account.username, { session, country: '', device }, now, true);
      db.prepare('INSERT INTO signin_locations VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)').run(accountScope, account.username, session, now,
        location.status, location.country ?? null, location.countryName ?? null, location.city ?? null, location.accuracyM ?? null, ip);
    }
    return { token, account };
  }

  async function register(body, device, ip, location) {
    const username = usernameOf(body.username);
    const name = typeof body.name === 'string' ? body.name.trim() : '';
    if (!validUsername(username) || username === 'admin' || name.length < 2 || name.length > 60 || /[\p{Cc}\p{Cf}]/u.test(name) || !validPassword(body.password)) {
      throw new RequestError(400, 'Enter a name, an available username (3–32 characters), and a password of at least 12 characters.');
    }
    const { salt, digest } = await passwordHash(body.password);
    return atomic(() => {
      provisionScope();
      if (db.prepare('SELECT 1 FROM accounts WHERE username = ?').get(username)) throw new RequestError(409, 'This username is unavailable.');
      db.prepare("INSERT INTO accounts VALUES (?, ?, 'customer', ?, ?)").run(username, name, salt, digest);
      const initials = name.split(/\s+/).slice(0, 2).map(part => Array.from(part)[0]).join('').toUpperCase();
      createWallet(accountScope, [username, name, initials, 'EG', 0], 'account');
      return createAccess({ username, name, role: 'customer' }, device, ip, location);
    });
  }

  async function configureAdmin(password) {
    if (!validPassword(password)) throw new RequestError(400, 'Use at least 12 characters and at most 256 bytes.');
    const { salt, digest } = await passwordHash(password);
    atomic(() => {
      provisionScope();
      db.prepare("INSERT INTO accounts VALUES ('admin', 'Administrator', 'admin', ?, ?) ON CONFLICT(username) DO UPDATE SET salt = excluded.salt, digest = excluded.digest")
        .run(salt, digest);
      db.prepare("DELETE FROM access_sessions WHERE username = 'admin'").run();
    });
  }

  async function login(body, device, ip, location) {
    const username = usernameOf(body.username);
    const password = validPassword(body.password) ? body.password : '';
    const row = validUsername(username) ? db.prepare('SELECT * FROM accounts WHERE username = ?').get(username) : null;
    if (!await verifyPassword(password, row)) {
      if (row) db.prepare('INSERT INTO auth_failures VALUES (?, ?, ?, ?)').run(username, Date.now(), ip, device);
      throw new RequestError(401, 'The username or password is incorrect.');
    }
    return atomic(() => {
      const account = db.prepare('SELECT username, name, role FROM accounts WHERE username = ? AND digest = ?').get(username, row.digest);
      if (!account) throw new RequestError(401, 'The username or password is incorrect.');
      return createAccess(account, device, ip, location);
    });
  }

  function access(token) {
    if (typeof token !== 'string' || !/^[a-f\d]{64}$/.test(token)) return null;
    return db.prepare(`SELECT a.username, a.name, a.role, s.id AS session, s.device, s.ip FROM access_sessions s
      JOIN accounts a ON a.username = s.username
      LEFT JOIN signins i ON i.workspace = ? AND i.wallet = s.username AND i.session = s.id
      WHERE s.token_hash = ? AND s.expires > ? AND COALESCE(i.frozen, 0) = 0`).get(accountScope, hash(token), Date.now()) ?? null;
  }

  function logout(token) {
    if (typeof token === 'string') db.prepare('DELETE FROM access_sessions WHERE token_hash = ?').run(hash(token));
  }

  function walletView(username) {
    const own = db.prepare(`SELECT ${walletFields} FROM wallets WHERE workspace = ? AND id = ?`).get(accountScope, username);
    const rows = db.prepare(`${details} WHERE p.workspace = ? AND (p.source = ? OR (p.destination = ? AND p.status = 'APPROVED'))
      ORDER BY p.at DESC, p.rowid DESC LIMIT 300`).all(accountScope, username, username);
    const safe = rows.map(({ id, source, destination, label, cents, at, channel, status, note, case_status, response }) =>
      ({ id, source, destination, label, cents, at, channel, status, note, alerted: source === username && Boolean(case_status),
        response: source === username ? response : null, senderName: destination === username ? wallet(accountScope, source)?.name : undefined }));
    const contacts = [...new Set(safe.filter(row => row.source === username && row.destination && row.status === 'APPROVED').map(row => row.destination))]
      .slice(0, 4).map(key => recipientView(username, key));
    return { wallet: own, contacts, payments: safe };
  }

  function recipientView(sender, handle) {
    const username = usernameOf(handle);
    const row = username !== sender && validUsername(username) ? wallet(accountScope, username) : null;
    if (!row || row.kind !== 'account') throw new RequestError(404, 'No other wallet matches that username.');
    return { id: row.id, name: row.name, initials: row.initials };
  }

  function transfer(access, body) {
    const scope = accountScope;
    const source = access.username;
    const recipient = usernameOf(body.recipient);
    const { key, note = '' } = body;
    if (!validUsername(recipient) || typeof key !== 'string' || !/^[\da-f-]{36}$/i.test(key) ||
      typeof note !== 'string' || note.length > 100) throw new RequestError(400, 'Check the wallet, recipient and transfer details.');
    const cents = readAmount(body.amount);
    return atomic(() => {
      recipientView(source, recipient);
      if (!db.prepare('SELECT 1 FROM access_sessions WHERE id = ? AND expires > ?').get(access.session, Date.now())) {
        throw new RequestError(401, 'Sign in again to continue.');
      }
      const existing = db.prepare('SELECT id, destination, cents, status, label, at, note FROM payments WHERE workspace = ? AND source = ? AND request_key = ?')
        .get(scope, source, key);
      if (existing) {
        if (existing.destination !== recipient || existing.cents !== cents || existing.note !== note.trim()) {
          throw new RequestError(409, 'That reference was already used. Start a new transfer.');
        }
        const { id, status, label, at } = existing;
        return { id, cents, status, label, at, sessionLocked: false };
      }
      return authorize(scope, { session: access.session, device: access.device, ip: access.ip, country: null,
        verified: true, source, recipient, at: Date.now(), cents,
        note: note.trim(), channel: 'TRANSFER', requestKey: key });
    });
  }

  function analyst(scope) {
    const events = db.prepare(`${details} WHERE p.workspace = ? AND p.channel != 'LEDGER_CREDIT' ORDER BY p.at DESC, p.rowid DESC LIMIT 300`).all(scope).map(row => {
      const { features, context, risk, workspace, request_key, learn, ...event } = row;
      return { ...event, risk: JSON.parse(risk), country: JSON.parse(context).country };
    });
    const sessions = db.prepare(`SELECT s.wallet, s.session, s.at, s.country, substr(s.device, 1, 8) AS device, s.verified, s.frozen,
      l.status AS location_status, l.country AS location_country, l.country_name, l.city, l.accuracy_m, l.ip
      FROM signins s LEFT JOIN signin_locations l ON l.workspace = s.workspace AND l.wallet = s.wallet AND l.session = s.session
      WHERE s.workspace = ? ORDER BY s.at DESC`).all(scope);
    const totals = Object.fromEntries(db.prepare("SELECT status, COUNT(*) AS total FROM payments WHERE workspace = ? AND channel != 'LEDGER_CREDIT' GROUP BY status").all(scope).map(row => [row.status, row.total]));
    return { events, sessions, totals, model: modelInfo };
  }

  function explanation(scope, key) {
    const row = db.prepare(`${details} WHERE p.workspace = ? AND p.id = ?`).get(scope, key);
    if (!row) throw new RequestError(404, 'This payment could not be found.');
    const features = JSON.parse(row.features);
    return Object.hasOwn(features, 'amount') ? treeShap(features) : null;
  }

  function review(scope, username, key, body) {
    if (!['recognized', 'unrecognized'].includes(body.response)) throw new RequestError(400, 'Choose whether you recognize this activity.');
    return atomic(() => {
      const row = db.prepare(`${details} WHERE p.workspace = ? AND p.id = ?`).get(scope, key);
      if (!row?.case_status || row.source !== username) throw new RequestError(404, 'This alert could not be found.');
      if (row.response) {
        if (row.response !== body.response) throw new RequestError(409, 'A response has already been recorded.');
        return { status: row.status };
      }
      // A report records what the customer said. Settlement would require renewed authorization.
      db.prepare('UPDATE alerts SET response = ? WHERE payment = ?').run(body.response, key);
      return { status: row.status };
    });
  }

  function updateCase(scope, key, body, actor = 'system') {
    if (!['OPEN', 'IN_REVIEW', 'RESOLVED'].includes(body.status) || typeof body.note !== 'string' || body.note.length > 500) {
      throw new RequestError(400, 'Choose a case status and use up to 500 characters for the notes.');
    }
    return atomic(() => {
      if (!db.prepare('UPDATE alerts SET case_status = ?, analyst_note = ? WHERE payment = ? AND payment IN (SELECT id FROM payments WHERE workspace = ?)')
        .run(body.status, body.note.trim(), key, scope).changes) throw new RequestError(404, 'This case could not be found.');
      audit(actor, 'case_updated', key, body.status);
      return { status: body.status };
    });
  }

  function lockSession(scope, body, actor = 'system') {
    if (typeof body.wallet !== 'string' || typeof body.session !== 'string') throw new RequestError(400, 'Choose a session.');
    return atomic(() => {
      if (!db.prepare('UPDATE signins SET frozen = 1 WHERE workspace = ? AND wallet = ? AND session = ?').run(scope, body.wallet, body.session).changes) {
        throw new RequestError(404, 'This session could not be found.');
      }
      audit(actor, 'session_locked', body.wallet, body.session.slice(0, 8));
      return { locked: true };
    });
  }

  // A HELD payment never moved money. An administrator may release it (it then settles now, with
  // the balance re-checked in the same transaction) or reject it (final). A payment the customer
  // reported as not theirs, or one from a locked session, cannot be released. Both actions are
  // one-way, idempotent by state (only HELD can change), and audited.
  function resolveHold(scope, key, body, actor, action) {
    const note = typeof body.note === 'string' ? body.note.trim() : '';
    if (note.length > 500) throw new RequestError(400, 'Use up to 500 characters for the note.');
    return atomic(() => {
      const row = db.prepare(`${details} WHERE p.workspace = ? AND p.id = ?`).get(scope, key);
      if (!row) throw new RequestError(404, 'This payment could not be found.');
      if (row.status !== 'HELD') throw new RequestError(409, 'Only a payment that is under review can be released or rejected.');
      let status = 'DECLINED';
      if (action === 'release') {
        if (row.response === 'unrecognized') throw new RequestError(409, 'The customer reported this payment. It cannot be released.');
        const frozen = db.prepare('SELECT frozen FROM signins WHERE workspace = ? AND wallet = ? AND session = ?').get(scope, row.source, row.session);
        if (frozen?.frozen) throw new RequestError(409, 'The sign-in that made this payment is locked. It cannot be released.');
        if (!settle(scope, row.source, row.destination, row.cents)) throw new RequestError(409, 'The wallet no longer has enough balance for this payment.');
        status = 'APPROVED';
      }
      db.prepare('UPDATE payments SET status = ? WHERE id = ? AND status = ?').run(status, key, 'HELD');
      db.prepare("UPDATE alerts SET case_status = 'RESOLVED', analyst_note = CASE WHEN ? = '' THEN analyst_note ELSE ? END WHERE payment = ?")
        .run(note, note, key);
      db.prepare('INSERT INTO payment_reviews VALUES (?, ?, ?, ?, ?)').run(key, Date.now(), actor, action, note);
      audit(actor, action === 'release' ? 'payment_released' : 'payment_rejected', key, usd(row.cents));
      return { status };
    });
  }

  function lockWallet(scope, username, actor = 'system') {
    const key = usernameOf(username);
    return atomic(() => {
      if (!wallet(scope, key)) throw new RequestError(404, 'This wallet could not be found.');
      const { changes } = db.prepare('UPDATE signins SET frozen = 1 WHERE workspace = ? AND wallet = ? AND frozen = 0').run(scope, key);
      db.prepare('DELETE FROM access_sessions WHERE username = ?').run(key);
      audit(actor, 'wallet_sessions_locked', key, `${changes} session(s)`);
      return { locked: changes };
    });
  }

  const riskOf = row => { try { return JSON.parse(row.risk); } catch { return {}; } };
  const cairoDay = new Intl.DateTimeFormat('en-CA', { timeZone: 'Africa/Cairo', year: 'numeric', month: '2-digit', day: '2-digit' });

  function overview(scope, now = Date.now()) {
    const rows = db.prepare(`${details} WHERE p.workspace = ? AND p.channel != 'LEDGER_CREDIT' ORDER BY p.at DESC, p.rowid DESC LIMIT 5000`).all(scope);
    const byStatus = { APPROVED: { count: 0, cents: 0 }, HELD: { count: 0, cents: 0 }, DECLINED: { count: 0, cents: 0 }, INSUFFICIENT_FUNDS: { count: 0, cents: 0 } };
    const histogram = Array.from({ length: 10 }, (_, i) => ({ from: i / 10, to: (i + 1) / 10, APPROVED: 0, HELD: 0, DECLINED: 0 }));
    const days = Array.from({ length: 14 }, (_, i) => ({ day: cairoDay.format(now - (13 - i) * 86_400_000), APPROVED: 0, HELD: 0, DECLINED: 0, INSUFFICIENT_FUNDS: 0 }));
    const dayIndex = Object.fromEntries(days.map((entry, i) => [entry.day, i]));
    const reasons = new Map();
    const wallets = new Map();
    const cases = { OPEN: 0, IN_REVIEW: 0, RESOLVED: 0 };
    let scored = 0, riskSum = 0, latencySum = 0, latencyCount = 0, takeovers = 0, reported = 0;
    const queue = [];
    for (const row of rows) {
      const risk = riskOf(row);
      const bucket = byStatus[row.status];
      if (bucket) { bucket.count++; bucket.cents += row.cents; }
      if (Number.isFinite(risk.risk)) {
        scored++; riskSum += risk.risk;
        const cell = histogram[Math.min(9, Math.floor(risk.risk * 10))];
        if (row.status in cell) cell[row.status]++;
      }
      if (Number.isFinite(risk.inferenceMs)) { latencySum += risk.inferenceMs; latencyCount++; }
      if (risk.takeover) takeovers++;
      const day = dayIndex[cairoDay.format(row.at)];
      if (day !== undefined && row.status in days[day]) days[day][row.status]++;
      if (row.status !== 'APPROVED') for (const reason of risk.reasons ?? []) reasons.set(reason, (reasons.get(reason) ?? 0) + 1);
      const entry = wallets.get(row.source) ?? { wallet: row.source, payments: 0, blocked: 0, held: 0, cents: 0, maxRisk: 0, lastAt: 0 };
      entry.payments++; entry.cents += row.cents; entry.lastAt = Math.max(entry.lastAt, row.at);
      if (row.status === 'DECLINED') entry.blocked++;
      if (row.status === 'HELD') entry.held++;
      if (Number.isFinite(risk.risk)) entry.maxRisk = Math.max(entry.maxRisk, risk.risk);
      wallets.set(row.source, entry);
      if (row.case_status) {
        cases[row.case_status] = (cases[row.case_status] ?? 0) + 1;
        if (row.response === 'unrecognized') reported++;
        if (row.case_status !== 'RESOLVED') {
          const { features, context, risk: _, workspace, request_key, learn, ...event } = row;
          queue.push({ ...event, risk, ageMinutes: Math.max(0, Math.round((now - row.at) / 60_000)) });
        }
      }
    }
    // Customer-reported first, then highest risk, then oldest: what an analyst should open next.
    queue.sort((a, b) => (b.response === 'unrecognized') - (a.response === 'unrecognized')
      || (b.risk.risk ?? 1) - (a.risk.risk ?? 1) || a.at - b.at);
    const sessions = db.prepare('SELECT COUNT(*) AS total, SUM(frozen) AS locked, SUM(1 - verified) AS unverified FROM signins WHERE workspace = ?').get(scope);
    const accounts = db.prepare("SELECT COUNT(*) AS total, COALESCE(SUM(balance), 0) AS balance FROM wallets WHERE workspace = ? AND kind = 'account'").get(scope);
    const decided = byStatus.APPROVED.count + byStatus.HELD.count + byStatus.DECLINED.count + byStatus.INSUFFICIENT_FUNDS.count;
    const lastHour = rows.filter(row => now - row.at <= 3_600_000).length;
    return {
      generatedAt: now, byStatus, decided, lastHour, histogram, days, cases, reported, takeovers,
      averageRisk: scored ? riskSum / scored : null, averageLatencyMs: latencyCount ? latencySum / latencyCount : null,
      blockRate: decided ? byStatus.DECLINED.count / decided : 0, interventionRate: decided ? (byStatus.DECLINED.count + byStatus.HELD.count) / decided : 0,
      reasons: [...reasons].map(([reason, count]) => ({ reason, count })).sort((a, b) => b.count - a.count).slice(0, 8),
      wallets: [...wallets.values()].filter(entry => entry.blocked || entry.held || entry.maxRisk >= .45)
        .sort((a, b) => b.blocked - a.blocked || b.held - a.held || b.maxRisk - a.maxRisk).slice(0, 8),
      queue: queue.slice(0, 12),
      sessions: { total: sessions.total ?? 0, locked: sessions.locked ?? 0, unverified: sessions.unverified ?? 0 },
      accounts: { total: accounts.total, balance: accounts.balance },
      model: { version: modelInfo.version, threshold: modelInfo.threshold },
    };
  }

  function customerProfile(scope, username) {
    const key = usernameOf(username);
    const own = db.prepare(`SELECT ${walletFields}, created FROM wallets WHERE workspace = ? AND id = ?`).get(scope, key);
    if (!own || own.kind !== 'account') throw new RequestError(404, 'This customer could not be found.');
    const account = db.prepare('SELECT a.username, a.name, e.username IS NOT NULL AS awaiting_password FROM accounts a LEFT JOIN account_enrollment e ON e.username = a.username WHERE a.username = ?').get(key);
    const payments = db.prepare(`${details} WHERE p.workspace = ? AND (p.source = ? OR p.destination = ?) ORDER BY p.at DESC, p.rowid DESC LIMIT 100`)
      .all(scope, key, key).map(({ features, context, workspace, request_key, learn, risk, ...row }) =>
        ({ ...row, risk: JSON.parse(risk), direction: row.source === key ? 'out' : 'in', country: JSON.parse(context).country }));
    const sessions = db.prepare(`SELECT s.session, s.at, s.country, substr(s.device, 1, 8) AS device, s.verified, s.frozen,
      l.status AS location_status, l.country AS location_country, l.country_name, l.city, l.accuracy_m, l.ip
      FROM signins s LEFT JOIN signin_locations l ON l.workspace = s.workspace AND l.wallet = s.wallet AND l.session = s.session
      WHERE s.workspace = ? AND s.wallet = ? ORDER BY s.at DESC LIMIT 50`).all(scope, key);
    const outgoing = payments.filter(row => row.direction === 'out' && row.channel !== 'LEDGER_CREDIT');
    const risks = outgoing.map(row => row.risk.risk).filter(Number.isFinite);
    return {
      account: { ...account, awaiting_password: Boolean(account?.awaiting_password) }, wallet: own, payments, sessions,
      stats: {
        sent: outgoing.filter(row => row.status === 'APPROVED').reduce((sum, row) => sum + row.cents, 0),
        received: payments.filter(row => row.direction === 'in' && row.status === 'APPROVED').reduce((sum, row) => sum + row.cents, 0),
        blocked: outgoing.filter(row => row.status === 'DECLINED').length, held: outgoing.filter(row => row.status === 'HELD').length,
        openCases: payments.filter(row => row.case_status && row.case_status !== 'RESOLVED').length,
        maxRisk: risks.length ? Math.max(...risks) : null, averageRisk: risks.length ? risks.reduce((a, b) => a + b, 0) / risks.length : null,
        activeSessions: sessions.filter(row => !row.frozen).length,
      },
    };
  }

  function auditLog(limit = 200) {
    return db.prepare('SELECT at, actor, action, target, detail FROM admin_audit ORDER BY at DESC, rowid DESC LIMIT ?').all(Math.min(500, Math.max(1, limit)));
  }

  function scenario() {
    const scope = id();
    db.exec('SAVEPOINT risk_exercise');
    try {
      db.prepare('INSERT INTO workspaces VALUES (?, ?)').run(scope, hash(scope));
      const key = `OMAR-${id().slice(0, 8).toUpperCase()}`;
      const recipient = `EXT-${key}`;
      createWallet(scope, [key, 'Omar · scenario', 'OA', 'EG', 250000], 'scenario', at('2025-01-01T00:00:00+02:00'));
      createWallet(scope, [recipient, 'New overseas recipient', 'NR', 'GB', 0], 'external', at('2025-01-13T00:00:00+02:00'));
      signin(scope, key, home, at('2025-01-01T07:00:00+02:00'), true);
      const pay = (context, date, cents, label, channel = 'CARD_PRESENT', extra = {}) => authorize(scope,
        { ...context, source: key, at: at(date), cents, label, channel, verified: context === home, ...extra });
      [9000, 10500, 12000, 13500, 15000].forEach((amount, i) => {
        const hour = ['08', '11', '13', '18', '10'][i];
        pay(home, `2025-01-0${i + 2}T${hour}:00:00+02:00`, amount, 'Earlier card payment');
      });
      signin(scope, key, { ...home, session: 'exercise-cairo' }, at('2025-01-14T02:13:00+02:00'), true);
      signin(scope, key, remote, at('2025-01-14T02:15:00+02:00'), false);
      const purchase = pay(remote, '2025-01-14T02:16:00+02:00', 500, 'Gaming code', 'CARD_NOT_PRESENT', { locationChange: true });
      const wire = pay(remote, '2025-01-14T02:18:00+02:00', 120000, '', 'WIRE_TRANSFER', { locationChange: true, recipient });
      const retry = pay(remote, '2025-01-14T02:19:00+02:00', 300, 'Follow-up payment', 'CARD_PRESENT', { locationChange: true });
      const morning = { ...home, session: 'exercise-morning' };
      signin(scope, key, morning, at('2025-01-14T06:59:00+02:00'), true);
      const coffee = pay(morning, '2025-01-14T07:00:00+02:00', 300, 'Morning coffee', 'CARD_PRESENT', { verified: true });
      const frozen = db.prepare('SELECT frozen FROM signins WHERE workspace = ? AND wallet = ? AND session = ?').get(scope, key, remote.session).frozen;
      return { balance: wallet(scope, key).balance, model: modelInfo.version, frozen: Boolean(frozen),
        steps: [purchase, wire, retry, coffee].map(row => ({ ...row,
          risk: JSON.parse(db.prepare('SELECT risk FROM payments WHERE id = ?').get(row.id).risk),
          explanation: explanation(scope, row.id),
        })) };
    } finally { db.exec('ROLLBACK TO risk_exercise; RELEASE risk_exercise'); }
  }

  function compare(body) {
    const cents = readAmount(body.amount);
    const previous = [90, 105, 120, 135, 150].map((amount, i) => ({ ...home, learn: true,
      channel: 'CARD_PRESENT', cents: amount * 100, at: at(`2025-01-0${i + 2}T10:00:00+02:00`) }));
    const normal = { ...home, cents, channel: 'TRANSFER', at: at('2025-01-14T10:00:00+02:00'), recipient: 'example-contact', recipientCountry: 'EG' };
    const unusual = { ...normal, ...remote, at: at('2025-01-14T02:18:00+02:00'), recipientCountry: 'GB', recipientAge: 1, locationChange: true, verified: false };
    const prior = { ...remote, cents: 500, channel: 'CARD_NOT_PRESENT', at: at('2025-01-14T02:16:00+02:00') };
    return [
      { label: 'Usual device and local recipient', features: extractFeatures(normal, previous) },
      { label: 'Unfamiliar sign-in and new overseas recipient', features: extractFeatures(unusual, [...previous, prior]) },
    ].map(({ label, features }) => ({ label, ...scorePayment(features), explanation: treeShap(features) }));
  }

  function listAccounts() {
    return db.prepare(`SELECT a.username, a.name, w.balance, e.username IS NOT NULL AS awaiting_password
      FROM accounts a JOIN wallets w ON w.workspace = ? AND w.id = a.username
      LEFT JOIN account_enrollment e ON e.username = a.username ORDER BY a.name`).all(accountScope);
  }

  function credit(body, actor = 'system') {
    const recipient = usernameOf(body.username);
    const cents = readAmount(body.amount);
    const { key } = body;
    if (typeof key !== 'string' || !/^[\da-f-]{36}$/i.test(key)) throw new RequestError(400, 'A credit reference is required.');
    return atomic(() => {
      const posted = db.prepare('SELECT 1 FROM payments WHERE workspace = ? AND source = ? AND request_key = ?').get(accountScope, reserve, key);
      const result = postCredit(recipient, cents, key);
      if (!posted) audit(actor, 'wallet_credited', recipient, usd(cents));
      return result;
    });
  }

  function postCredit(recipient, cents, key) {
    recipientView(null, recipient);
    const previous = db.prepare('SELECT id, cents, destination FROM payments WHERE workspace = ? AND source = ? AND request_key = ?').get(accountScope, reserve, key);
    if (previous) {
      if (previous.cents !== cents || previous.destination !== recipient) throw new RequestError(409, 'That credit reference is already used.');
      return { id: previous.id };
    }
    if (!wallet(accountScope, reserve)) createWallet(accountScope, [reserve, 'Clearing reserve', 'CR', 'EG', 0], 'internal');
    const reference = id();
    db.prepare('UPDATE wallets SET balance = balance + ? WHERE workspace = ? AND id = ?').run(cents, accountScope, recipient);
    db.prepare('INSERT INTO payments VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)').run(accountScope,
      reference, reserve, recipient, 'Wallet credit', cents, Date.now(), 'LEDGER_CREDIT', 'APPROVED', '', '{"country":"EG"}', '{}', '{}', 0, key, 'admin-adjustment');
    return { id: reference };
  }

  async function provisionCustomer({ username, name, openingBalance }) {
    if (!validUsername(username) || username === 'admin' || typeof name !== 'string' || name.length < 2 || name.length > 60) throw new RequestError(400, 'Enter a valid account name and username.');
    const cents = openingBalance === undefined ? 0 : readAmount(openingBalance);
    if (db.prepare('SELECT 1 FROM accounts WHERE username = ?').get(username)) return false;
    const { salt, digest } = await passwordHash(randomBytes(32).toString('hex'));
    return atomic(() => {
      provisionScope();
      if (db.prepare('SELECT 1 FROM accounts WHERE username = ?').get(username)) return false;
      db.prepare("INSERT INTO accounts VALUES (?, ?, 'customer', ?, ?)").run(username, name, salt, digest);
      createWallet(accountScope, [username, name, name.split(/\s+/).slice(0, 2).map(part => part[0]).join('').toUpperCase(), 'EG', 0], 'account');
      db.prepare('INSERT INTO account_enrollment VALUES (?)').run(username);
      if (cents) postCredit(username, cents, id());
      return true;
    });
  }

  async function setCustomerPassword(username, password, actor = 'system') {
    if (!validUsername(username) || !validPassword(password)) throw new RequestError(400, 'Choose a password of at least 12 characters.');
    const { salt, digest } = await passwordHash(password);
    return atomic(() => {
      const result = db.prepare("UPDATE accounts SET salt = ?, digest = ? WHERE username = ? AND role = 'customer'").run(salt, digest, username);
      if (!result.changes) throw new RequestError(404, 'This customer account could not be found.');
      const activation = db.prepare('SELECT 1 FROM account_enrollment WHERE username = ?').get(username);
      db.prepare('INSERT INTO credential_events VALUES (?, ?, ?)').run(username, Date.now(), activation ? 'activation' : 'reset');
      db.prepare('DELETE FROM account_enrollment WHERE username = ?').run(username);
      db.prepare('DELETE FROM access_sessions WHERE username = ?').run(username);
      audit(actor, 'password_reset', username);
      return { updated: true };
    });
  }

  return { close: () => db.close(), configureAdmin, register, login, access, logout, walletView, recipientView, transfer,
    analyst, explanation, review, updateCase, lockSession, lockWallet, resolveHold, scenario, compare, listAccounts, credit, provisionCustomer,
    setCustomerPassword, overview, customerProfile, auditLog, shadowMonitor, policyVersion,
    productionIdentity: identifyProduction(policyVersion), challengerIdentity: challenger?.identity ?? null,
    challengerVersion: challenger ? `shadow:${challenger.version}` : null };
}
