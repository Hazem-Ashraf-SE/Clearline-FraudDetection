// Phase 16 seeded wallet fraud simulation. SIMULATION EVIDENCE ONLY: every label comes from how
// the case was generated, so the results measure these assumed behaviours against the system,
// not fraud rates or detection performance in any real population.
//
//   node web/sim16.mjs --seed 1601 --customers 80 --out models/research/phase16-20261121/sim-1601
//
// The UNMODIFIED wallet ledger (web/ledger.js) is driven only through its public functions
// (register, login, credit, transfer, setCustomerPassword) under a simulated clock, in disposable
// databases, three times on one plan:
//   p2shadow  wallet-policy-2 (production) + Phase 11 challenger + W1-selective candidate, both shadow
//   p2plain   wallet-policy-2 with no shadow at all            -> non-enforcement check
//   p1        wallet-policy-1 (rollback) + challenger shadow
// Nothing reads or writes data/clearline.db.
import { createHmac, randomUUID } from 'node:crypto';
import { existsSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { pathToFileURL } from 'node:url';
import { loadChallenger } from './challenger.js';
import { openLedger } from './ledger.js';
import { extractFeatures } from './risk.js';

export const DAY = 86_400_000, HOUR = 3_600_000, MINUTE = 60_000;
export const START = Date.parse('2026-01-05T00:00:00Z');
export const HISTORY_DAYS = 35, EVAL_DAYS = 14;
export const END = START + (HISTORY_DAYS + EVAL_DAYS) * DAY;
export const FRAUD = ['F_ato_failed_logins', 'F_reset_takeover', 'F_app_scam', 'F_mule_fanout', 'F_seasoned_mule', 'F_session_hijack',
  'F_ato_low_amount', 'F_app_scam_moderate'];   // the last two are adaptive: amounts kept near the victim's normal
export const LEGIT = ['L_large_known_recipient', 'L_new_seller', 'L_new_phone', 'L_password_reset', 'L_split_bill', 'L_travel_new_ip',
  'L_gift_new_recipient'];

// ---------- simulated clock (process-local; restored after every run) ----------
const realNow = Date.now;
let clock = START;
const setClock = value => { clock = value; };

function rng(seed) {
  let a = seed >>> 0;
  return () => { a = (a + 0x6D2B79F5) >>> 0; let t = a; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
}

// ---------- plan: a pure function of the seed, independent of any decision ----------
export function buildPlan(seed, n) {
  const random = rng(seed);
  const uniform = (low, high) => low + (high - low) * random();
  const int = (low, high) => Math.floor(uniform(low, high + 1));
  const normal = () => Math.sqrt(-2 * Math.log(1 - random())) * Math.cos(2 * Math.PI * random());
  const poisson = mean => { let k = 0, p = Math.exp(-mean), s = p; const u = random(); while (u > s) { k++; p *= mean / k; s += p; } return k; };
  const daytime = day => START + day * DAY + uniform(6 * HOUR, 19.5 * HOUR);   // 08:00–21:30 Cairo
  const customers = Array.from({ length: n }, (_, i) => {
    const median = Math.exp(uniform(Math.log(12), Math.log(180)));
    const perWeek = uniform(1.5, 6);
    return { user: `cust${String(i).padStart(4, '0')}`, name: `Customer ${i}`, created: START - int(40, 900) * DAY - int(0, 20) * HOUR,
      median, perWeek, device: `phone-${i}`, ip: `10.${i >> 8}.${i & 255}.${int(2, 250)}`, password: `sim16-fixture-pass-${i}`,
      opening: Math.round(median * perWeek * 8 * 100), salary: Math.round(median * perWeek * 4.3 * uniform(1.2, 1.7) * 100) };
  });
  for (const c of customers) {
    const others = customers.filter(o => o !== c);
    c.contacts = [];
    while (c.contacts.length < int(2, 5)) { const o = others[int(0, others.length - 1)].user; if (!c.contacts.includes(o)) c.contacts.push(o); }
  }
  const byUser = Object.fromEntries(customers.map(c => [c.user, c]));
  const stranger = c => { for (;;) { const o = customers[int(0, n - 1)]; if (o.user !== c.user && !c.contacts.includes(o.user)) return o.user; } };
  const events = [];
  const extras = [];             // mules and sellers: { user, created }
  const add = event => events.push(event);
  const dollars = value => Math.max(100, Math.round(value * 100));
  for (const c of customers) {
    add({ t: c.created, kind: 'register', user: c.user, name: c.name, password: c.password, device: c.device, ip: c.ip });
    add({ t: c.created + HOUR, kind: 'credit', user: c.user, cents: Math.min(c.opening, 9_999_999) });
    for (const day of [0, 30]) add({ t: START + day * DAY + 4 * HOUR, kind: 'credit', user: c.user, cents: Math.min(c.salary, 9_999_999) });
    for (let day = 0; day < HISTORY_DAYS + EVAL_DAYS; day++) {
      for (let k = poisson(c.perWeek / 7); k > 0; k--) {
        const known = random() < .93;
        add({ t: daytime(day), kind: 'pay', session: 'home', user: c.user, recipient: known ? c.contacts[int(0, c.contacts.length - 1)] : stranger(c),
          cents: dollars(c.median * Math.exp(.45 * normal())), label: 'legit', scenario: known ? 'routine' : 'routine_new_recipient' });
      }
    }
  }
  // Special scenarios use distinct customers during the evaluation window.
  const order = customers.map(c => c.user).sort(() => random() - .5);
  const per = Math.max(2, Math.round(n * .05));
  let next = 0, mules = 0;
  const take = () => byUser[order[next++ % n]];
  const evalTime = () => daytime(HISTORY_DAYS + int(1, EVAL_DAYS - 2));
  const mule = (t, ageDays) => { const user = `mule${String(mules++).padStart(4, '0')}`; extras.push(user);
    add({ t: t - ageDays * DAY, kind: 'register', user, name: `Mule ${mules}`, password: `sim16-fixture-mule-${mules}`, device: `mule-dev-${mules}`, ip: `198.51.100.${mules % 250 + 1}` });
    return user; };
  const attacker = (campaign, k) => ({ device: `atk-dev-${k}`, ip: `203.0.113.${k % 250 + 1}`, session: `atk:${campaign}` });
  let k = 0;
  for (const scenario of FRAUD) for (let i = 0; i < per; i++, k++) {
    const v = take(), t = evalTime(), campaign = `${scenario}:${v.user}`, a = attacker(campaign, k);
    const fraud = extra => add({ kind: 'pay', user: v.user, label: 'fraud', scenario, campaign, ...extra });
    if (scenario === 'F_ato_failed_logins') {
      const to = mule(t, uniform(0, 2));
      for (let f = int(3, 8); f > 0; f--) add({ t: t - uniform(5, 40) * MINUTE, kind: 'fail_login', user: v.user, device: a.device, ip: a.ip });
      add({ t: t - 3 * MINUTE, kind: 'login', user: v.user, ...a });
      fraud({ t, session: a.session, recipient: to, fraction: uniform(.7, .95) });
      fraud({ t: t + 4 * MINUTE, session: a.session, recipient: to, fraction: .4 });
    } else if (scenario === 'F_reset_takeover') {
      const to = mule(t, uniform(0, 3));
      add({ t: t - uniform(.2, 6) * HOUR, kind: 'reset', user: v.user, password: `sim16-fixture-reset-${k}` });
      add({ t: t - 2 * MINUTE, kind: 'login', user: v.user, ...a });
      fraud({ t, session: a.session, recipient: to, fraction: uniform(.6, .9) });
      fraud({ t: t + 5 * MINUTE, session: a.session, recipient: to, fraction: .4 });
    } else if (scenario === 'F_app_scam') {
      const to = mule(t, uniform(1, 10)), share = uniform(.3, .9);
      if (random() < .4) {
        fraud({ t, session: 'home', recipient: to, fraction: share / 2 });
        fraud({ t: t + uniform(3, 30) * MINUTE, session: 'home', recipient: to, fraction: .5 });
      } else fraud({ t, session: 'home', recipient: to, fraction: share });
    } else if (scenario === 'F_mule_fanout') {
      add({ t: t - 2 * MINUTE, kind: 'login', user: v.user, ...a });
      let at = t;
      for (let m = 0; m < 4; m++) { fraud({ t: at, session: a.session, recipient: mule(t, uniform(0, 2)), fraction: uniform(.15, .25) }); at += uniform(2, 6) * MINUTE; }
    } else if (scenario === 'F_seasoned_mule') {
      const to = mule(START, uniform(60, 200));
      add({ t: t - 2 * MINUTE, kind: 'login', user: v.user, ...a });
      for (const offset of [0, 2 * HOUR, 5 * HOUR]) fraud({ t: t + offset, session: a.session, recipient: to, cents: dollars(v.median * uniform(1, 2.5)) });
    } else if (scenario === 'F_ato_low_amount') {
      const to = mule(t, uniform(0, 3));
      for (let f = int(3, 6); f > 0; f--) add({ t: t - uniform(5, 40) * MINUTE, kind: 'fail_login', user: v.user, device: a.device, ip: a.ip });
      add({ t: t - 3 * MINUTE, kind: 'login', user: v.user, ...a });
      for (const offset of [0, 7 * MINUTE, 15 * MINUTE]) fraud({ t: t + offset, session: a.session, recipient: to, cents: dollars(Math.max(55, v.median * uniform(1, 1.6))) });
    } else if (scenario === 'F_app_scam_moderate') {
      fraud({ t, session: 'home', recipient: mule(t, uniform(1, 10)), cents: dollars(v.median * uniform(1.5, 3)) });
    } else if (scenario === 'F_session_hijack') {
      fraud({ t, session: 'home', recipient: mule(t, uniform(0, 5)), fraction: uniform(.5, .85) });
    }
  }
  let s = 0;
  for (const scenario of LEGIT) for (let i = 0; i < per; i++, s++) {
    const c = take(), t = evalTime();
    const legit = extra => add({ kind: 'pay', user: c.user, label: 'legit', scenario, ...extra });
    const own = { device: `${c.device}-new`, ip: `10.200.${s % 250}.${int(2, 250)}`, session: `new:${scenario}:${c.user}` };
    if (scenario === 'L_large_known_recipient') legit({ t, session: 'home', recipient: c.contacts[0], fraction: uniform(.35, .6) });
    else if (scenario === 'L_new_seller') {
      const seller = `sell${String(s).padStart(4, '0')}`; extras.push(seller);
      add({ t: t - uniform(0, 3) * DAY, kind: 'register', user: seller, name: `Seller ${s}`, password: `sim16-fixture-seller-${s}`, device: `sell-dev-${s}`, ip: `10.250.${s % 250}.9` });
      legit({ t, session: 'home', recipient: seller, fraction: uniform(.3, .7) });
    } else if (scenario === 'L_new_phone') {
      add({ t: t - 10 * MINUTE, kind: 'login', user: c.user, ...own });
      legit({ t, session: own.session, recipient: c.contacts[0], cents: dollars(c.median * uniform(1, 2)) });
    } else if (scenario === 'L_password_reset') {
      add({ t: t - uniform(.2, 4) * HOUR, kind: 'reset', user: c.user, password: `sim16-fixture-own-reset-${s}` });
      add({ t: t - 5 * MINUTE, kind: 'login', user: c.user, ...own });
      legit({ t, session: own.session, recipient: random() < .5 ? c.contacts[0] : stranger(c), cents: dollars(Math.max(50, c.median * uniform(1, 2))) });
    } else if (scenario === 'L_split_bill') {
      const to = [c.contacts[0], c.contacts[1], stranger(c), stranger(c)];
      to.forEach((recipient, m) => legit({ t: t + m * uniform(2, 7) * MINUTE, session: 'home', recipient, cents: dollars(uniform(8, 40)) }));
    } else if (scenario === 'L_travel_new_ip') {
      add({ t: t - 10 * MINUTE, kind: 'login', user: c.user, ...own, device: c.device });
      legit({ t, session: own.session, recipient: c.contacts[0], cents: dollars(c.median * uniform(.8, 1.5)) });
    } else if (scenario === 'L_gift_new_recipient') {
      legit({ t, session: 'home', recipient: stranger(c), cents: dollars(c.median * uniform(3, 6)) });
    }
  }
  // Morning (05:00Z, until 13:00Z) and afternoon (12:30Z, until 20:30Z) sign-ins on the home device.
  const needs = new Map();
  for (const e of events.filter(e => e.kind === 'pay' && e.session === 'home')) {
    const day = Math.floor((e.t - START) / DAY), slot = e.t - (START + day * DAY) < 12.5 * HOUR ? 0 : 1;
    const at = START + day * DAY + (slot ? 12.5 : 5) * HOUR;
    e.session = `home:${e.user}:${at}`;
    if (!needs.has(at)) needs.set(at, new Set());
    needs.get(at).add(e.user);
  }
  for (const [at, users] of needs) add({ t: at, kind: 'batch_login', users: [...users].sort() });
  const rank = { register: 0, credit: 1, batch_login: 2, reset: 3, fail_login: 4, login: 5, pay: 6 };
  events.sort((x, y) => x.t - y.t || rank[x.kind] - rank[y.kind]);
  events.forEach((e, i) => { e.seq = i; });
  return { seed, customers, extras, events };
}

// ---------- execution against one disposable ledger ----------
const money = cents => `${Math.floor(cents / 100)}.${String(cents % 100).padStart(2, '0')}`;

export async function runPlan(plan, database, options) {
  const ledger = openLedger(database, options);
  const passwords = new Map(), profile = new Map(), sessions = new Map();
  const records = [];
  let relogins = 0, lockedLegitSessions = 0;
  const login = async (user, device, ip) => {
    const { token } = await ledger.login({ username: user, password: passwords.get(user) }, device, ip);
    return { token, user, device, ip };
  };
  Date.now = () => clock;
  try {
    for (const e of plan.events) {
      setClock(Math.round(e.t));
      if (e.kind === 'register') {
        passwords.set(e.user, e.password);
        profile.set(e.user, { device: e.device, ip: e.ip });
        await ledger.register({ username: e.user, name: e.name, password: e.password }, e.device, e.ip);
      } else if (e.kind === 'credit') ledger.credit({ username: e.user, amount: money(e.cents), key: randomUUID() }, 'sim16');
      else if (e.kind === 'batch_login') {
        const opened = await Promise.all(e.users.map(user => login(user, profile.get(user).device, profile.get(user).ip)));
        for (const s of opened) sessions.set(`home:${s.user}:${e.t}`, s);
      } else if (e.kind === 'login') sessions.set(e.session, await login(e.user, e.device, e.ip));
      else if (e.kind === 'fail_login') {
        await ledger.login({ username: e.user, password: 'sim16-fixture-wrong-guess' }, e.device, e.ip).catch(() => null);
      } else if (e.kind === 'reset') {
        passwords.set(e.user, e.password);
        await ledger.setCustomerPassword(e.user, e.password, 'sim16-support');
      } else if (e.kind === 'pay') {
        let s = sessions.get(e.session) ?? { user: e.user, ...profile.get(e.user) };
        let access = s.token && ledger.access(s.token);
        if (!access) {                     // expired, removed by a reset, or locked: sign in again once
          relogins++;
          s = await login(e.user, s.device, s.ip);
          sessions.set(e.session, s);
          access = ledger.access(s.token);
        }
        const balanceBefore = ledger.walletView(e.user).wallet.balance;
        const cents = Math.min(9_999_999, Math.max(1, e.cents ?? Math.floor(balanceBefore * e.fraction)));
        const record = { seq: e.seq, t: Math.round(e.t), user: e.user, recipient: e.recipient, label: e.label, scenario: e.scenario,
          campaign: e.campaign ?? null, cents, balanceBefore };
        try {
          const result = ledger.transfer(access, { recipient: e.recipient, amount: money(cents), key: randomUUID(), note: '' });
          Object.assign(record, { payment: result.id, status: result.status, sessionLocked: result.sessionLocked });
          if (e.label === 'legit' && result.sessionLocked) lockedLegitSessions++;
        } catch (error) {
          Object.assign(record, { payment: null, status: `ERROR_${error.status ?? 'internal'}` });
        }
        records.push(record);
      }
    }
    const monitor = ledger.shadowMonitor('clearline-accounts');
    return { records, relogins, lockedLegitSessions, shadow: { enabled: monitor.enabled, total: monitor.total, failures: monitor.failures,
      agreementRate: monitor.agreementRate, latencyMs: monitor.latencyMs, identities: monitor.identities },
    identity: ledger.productionIdentity };
  } finally {
    Date.now = realNow;
    ledger.close();
  }
}

// ---------- read back what the ledger recorded ----------
export function readLedger(database) {
  const db = new DatabaseSync(database, { readOnly: true });
  try {
    const payments = db.prepare(`SELECT rowid, id, source, destination, cents, at, channel, status, context, features, risk, learn, session
      FROM payments WHERE workspace = 'clearline-accounts' ORDER BY rowid`).all();
    const wallets = Object.fromEntries(db.prepare("SELECT id, created, country FROM wallets WHERE workspace = 'clearline-accounts'").all().map(w => [w.id, w]));
    const signins = db.prepare("SELECT wallet, session, at, device FROM signins WHERE workspace = 'clearline-accounts'").all();
    const failures = db.prepare('SELECT username, at, device FROM auth_failures').all();
    const credentials = db.prepare('SELECT username, at, kind FROM credential_events').all();
    return { payments, wallets, signins, failures, credentials };
  } finally { db.close(); }
}

// Decision-time availability: re-derive every stored feature vector from rows inserted before the
// payment (the ledger's own history rule) and the recipient's creation time. A mismatch would mean
// a feature used information that did not exist when the decision was made.
export function featureAudit({ payments, wallets }) {
  let checked = 0, mismatched = 0, frozen = 0;
  const seen = [];
  for (const row of payments) {
    if (row.channel === 'TRANSFER') {
      const stored = JSON.parse(row.features);
      if (!Object.keys(stored).length) frozen++;
      else {
        const context = JSON.parse(row.context);
        const history = seen.filter(p => p.source === row.source && p.at <= row.at)
          .sort((a, b) => a.at - b.at || a.rowid - b.rowid)
          .map(p => ({ ...JSON.parse(p.context), at: p.at, cents: p.cents, channel: p.channel, learn: p.learn, recipient: p.destination }));
        const destination = wallets[row.destination];
        const recipientAge = destination ? Math.max(0, Math.floor((row.at - destination.created) / DAY)) : null;
        const rebuilt = extractFeatures({ ...context, session: row.session, verified: true, source: row.source, recipient: row.destination,
          at: row.at, cents: row.cents, channel: row.channel, recipientCountry: destination?.country, recipientAge }, history);
        checked++;
        if (JSON.stringify(rebuilt) !== JSON.stringify(stored)) mismatched++;
      }
    }
    if (row.features !== '{}') seen.push(row);
  }
  return { checked, mismatched, frozenSessionPayments: frozen,
    rule: 'features rebuilt only from rows inserted earlier and recipient creation time; labels never available to the ledger' };
}

// ---------- metrics ----------
const intercepted = status => status === 'HELD' || status === 'DECLINED';
const share = (part, whole) => whole ? part / whole : null;

export function metrics(records, ledgerRows) {
  const byPayment = new Map(ledgerRows.payments.map(p => [p.id, p]));
  const rows = records.map(r => {
    const risk = r.payment ? JSON.parse(byPayment.get(r.payment)?.risk ?? '{}') : {};
    return { ...r, rules: risk.policy?.rules ?? [], modelDecision: risk.modelDecision ?? null, risk: risk.risk ?? null,
      inferenceMs: risk.inferenceMs ?? null, gate: risk.gate ?? null,
      challenger: risk.challenger ? { recommendation: risk.challenger.recommendation ?? null, effective: risk.challenger.effectiveRecommendation ?? null,
        candidate: risk.challenger.candidate?.decision ?? null, error: Boolean(risk.challenger.error) } : null };
  });
  const scenarios = {};
  for (const r of rows) {
    const s = scenarios[r.scenario] ??= { label: r.label, payments: 0, statuses: {}, attemptedCents: 0, approvedCents: 0, sessionLocks: 0, rules: {} };
    s.payments++; s.statuses[r.status] = (s.statuses[r.status] ?? 0) + 1;
    s.attemptedCents += r.cents; if (r.status === 'APPROVED') s.approvedCents += r.cents;
    if (r.sessionLocked) s.sessionLocks++;
    for (const rule of r.rules) s.rules[rule] = (s.rules[rule] ?? 0) + 1;
  }
  for (const s of Object.values(scenarios)) s.interceptionRate = share((s.statuses.HELD ?? 0) + (s.statuses.DECLINED ?? 0), s.payments);
  const fraud = rows.filter(r => r.label === 'fraud'), legit = rows.filter(r => r.label === 'legit');
  const campaigns = {};
  for (const r of fraud) {
    const c = campaigns[r.campaign] ??= { scenario: r.scenario, startBalance: r.balanceBefore, moved: 0, attempts: 0, stopped: 0 };
    c.attempts++; if (r.status === 'APPROVED') c.moved += r.cents; if (intercepted(r.status)) c.stopped++;
  }
  const campaignList = Object.values(campaigns);
  const fundsNotAffected = r => r.status !== 'INSUFFICIENT_FUNDS' && !r.status.startsWith('ERROR');
  const legitScored = legit.filter(fundsNotAffected);
  const disrupted = legitScored.filter(r => intercepted(r.status));
  const customers = new Set(legitScored.map(r => r.user)), hit = new Set(disrupted.map(r => r.user));
  const counterfactual = pick => {
    const f = fraud.filter(r => r.challenger && !r.challenger.error), l = legitScored.filter(r => r.challenger && !r.challenger.error);
    const stop = r => ['FLAG', 'BLOCK'].includes(pick(r));
    return f.length ? { fraudPayments: f.length, fraudIntercepted: share(f.filter(stop).length, f.length),
      fraudValueIntercepted: share(f.filter(stop).reduce((a, r) => a + r.cents, 0), f.reduce((a, r) => a + r.cents, 0)),
      legitPayments: l.length, legitDisrupted: share(l.filter(stop).length, l.length) } : null;
  };
  const latency = rows.map(r => r.inferenceMs).filter(Number.isFinite).sort((a, b) => a - b);
  const q = p => latency.length ? latency[Math.min(latency.length - 1, Math.ceil(p * latency.length) - 1)] : null;
  return {
    payments: rows.length,
    fraud: { payments: fraud.length, campaigns: campaignList.length,
      paymentInterception: share(fraud.filter(r => intercepted(r.status)).length, fraud.length),
      attemptedCents: fraud.reduce((a, r) => a + r.cents, 0), approvedCents: fraud.reduce((a, r) => a + (r.status === 'APPROVED' ? r.cents : 0), 0),
      campaignsFullyStopped: campaignList.filter(c => c.moved === 0).length,
      campaignsWithLoss: campaignList.filter(c => c.moved > 0).length,
      lossShareOfVictimBalance: share(campaignList.reduce((a, c) => a + c.moved, 0), campaignList.reduce((a, c) => a + c.startBalance, 0)) },
    legit: { payments: legit.length, scored: legitScored.length, insufficientFunds: legit.filter(r => r.status === 'INSUFFICIENT_FUNDS').length,
      held: legitScored.filter(r => r.status === 'HELD').length, declined: legitScored.filter(r => r.status === 'DECLINED').length,
      disruptionRate: share(disrupted.length, legitScored.length), customersDisrupted: hit.size, customers: customers.size,
      errors: legit.filter(r => r.status.startsWith('ERROR')).length },
    scenarios,
    shadow: { challengerEffective: counterfactual(r => r.challenger.effective), challengerAlone: counterfactual(r => r.challenger.recommendation),
      w1Selective: counterfactual(r => r.challenger.candidate) },
    inferenceMs: { p50: q(.5), p95: q(.95), p99: q(.99), max: latency.at(-1) ?? null },
    statuses: rows.map(r => r.status),
  };
}

// ---------- export to the Phase 15 data contract (labels separate from the extract) ----------
export function exportExtract(plan, records, ledgerRows, seed) {
  const key = `sim16-pseudonym-${seed}`;
  const pseudo = value => createHmac('sha256', key).update(String(value)).digest('hex').slice(0, 32);
  const random = rng(seed ^ 0x16_16);
  const iso = ms => new Date(Math.round(ms)).toISOString();
  const byPayment = new Map(ledgerRows.payments.map(p => [p.id, p]));
  const sessionStart = new Map(ledgerRows.signins.map(s => [s.session, s.at]));
  const payments = [], truth = {};
  for (const r of records.filter(r => r.payment)) {
    const p = byPayment.get(r.payment), context = JSON.parse(p.context);
    const recipient = ledgerRows.wallets[p.destination], source = ledgerRows.wallets[p.source];
    const delay = random() < .8 ? random() * 2_000 : random() < .75 ? 2_000 + random() * 58_000 : 300_000 + random() * 1_500_000;
    const row = { id: pseudo(p.id), wallet_id: pseudo(p.source), recipient_id: pseudo(p.destination), device_id: context.device ? pseudo(context.device) : null,
      event_time: iso(p.at), observed_at: iso(p.at + delay), cents: p.cents, currency: 'USD', balance_cents: r.balanceBefore,
      recipient_created_at: iso(recipient.created), recipient_observed_at: iso(recipient.created),
      session_verified: true, account_tenure_days: Math.floor((p.at - source.created) / DAY), payment_type: 'wallet_transfer', cohort: 'consumer' };
    const started = sessionStart.get(p.session);
    if (started != null && started <= p.at) Object.assign(row, { session_started_at: iso(started), session_observed_at: iso(started) });
    if (p.status !== 'HELD') Object.assign(row, { authorization_outcome: p.status === 'APPROVED' ? 'APPROVED' : 'DECLINED', authorization_known_at: iso(p.at) });
    // Outcomes as a wallet would learn them: victims report most approved fraud after a delay, some never;
    // blocked fraud is confirmed less often; legitimate payments are almost never confirmed.
    const outcomes = [];
    if (r.label === 'fraud') {
      const reported = random() < (p.status === 'APPROVED' ? .75 : .5);
      if (reported) outcomes.push({ kind: 'confirmed_fraud', known_at: iso(p.at + Math.exp(Math.log(6) + random() * 2.6 - 1.3) * DAY) });
    } else if (p.status === 'HELD' && random() < .7) outcomes.push({ kind: 'confirmed_legitimate', known_at: iso(p.at + (.2 + random() * 2) * DAY) });
    if (outcomes.length) row.outcomes = outcomes;
    payments.push(row);
    truth[row.id] = { label: r.label, scenario: r.scenario, status: p.status };
  }
  const authEvents = [
    ...ledgerRows.failures.map(f => ({ wallet_id: pseudo(f.username), device_id: pseudo(f.device), event_time: iso(f.at), observed_at: iso(f.at + 1_000), kind: 'failure' })),
    ...ledgerRows.credentials.filter(c => c.kind === 'reset').map(c => ({ wallet_id: pseudo(c.username), device_id: null, event_time: iso(c.at), observed_at: iso(c.at + 1_000), kind: 'password_reset' })),
    ...ledgerRows.signins.map(s => ({ wallet_id: pseudo(s.wallet), device_id: pseudo(s.device), event_time: iso(s.at), observed_at: iso(s.at + 1_000), kind: 'success' })),
  ].filter(e => Date.parse(e.event_time) >= START - DAY);
  const users = [...plan.customers.map(c => c.user), ...plan.extras];
  const coverage = users.map(u => ({ wallet_id: pseudo(u), start: iso(START - DAY), end: iso(END), known_at: iso(END + HOUR) }));
  return { extract: { provenance: { kind: 'synthetic_fixture', description: `Phase 16 wallet simulation seed ${seed}; invented customers and outcomes` },
    payments, auth_events: authEvents, auth_coverage: coverage }, truth };
}

// ---------- one complete seed ----------
export async function simulate({ seed = 1601, customers = 80, out = null, challengerPath } = {}) {
  const plan = buildPlan(seed, customers);
  const challenger = loadChallenger(challengerPath);
  const folder = mkdtempSync(join(tmpdir(), 'sim16-'));
  try {
    const runs = {};
    for (const [name, options] of [['p2shadow', { policy: 'wallet-policy-2', challenger, w1Candidate: 'selective' }],
      ['p2plain', { policy: 'wallet-policy-2' }], ['p1', { policy: 'wallet-policy-1', challenger }]]) {
      const database = join(folder, `${name}.db`);
      const run = await runPlan(plan, database, options);
      const rows = readLedger(database);
      runs[name] = { ...run, rows, metrics: metrics(run.records, rows) };
    }
    const a = runs.p2shadow.metrics.statuses, b = runs.p2plain.metrics.statuses;
    const nonEnforcement = { compared: a.length, identical: a.length === b.length && a.every((s, i) => s === b[i]),
      differing: a.filter((s, i) => s !== b[i]).length };
    const audit = featureAudit(runs.p2shadow.rows);
    const { extract, truth } = exportExtract(plan, runs.p2shadow.records, runs.p2shadow.rows, seed);
    const summary = { seed, customers, mules: plan.extras.filter(u => u.startsWith('mule')).length,
      window: { start: new Date(START).toISOString(), evaluationStart: new Date(START + HISTORY_DAYS * DAY).toISOString(), end: new Date(END).toISOString() },
      evidence: 'SIMULATION ONLY: generated labels and behaviours; not real-world performance',
      nonEnforcement, featureAudit: audit,
      runs: Object.fromEntries(Object.entries(runs).map(([name, run]) => {
        const { statuses, ...m } = run.metrics;
        // `shadowMonitor` (live monitor counters) is kept apart from `m.shadow` (enforcement counterfactuals).
        // Seeds 1601-1603 were produced before this split, so their summaries hold only the counterfactuals.
        return [name, { identity: run.identity, relogins: run.relogins, lockedLegitSessions: run.lockedLegitSessions, shadowMonitor: run.shadow, ...m }];
      })) };
    if (out) {
      if (existsSync(out)) throw new Error(`Output ${out} already exists; simulation outputs are never overwritten`);
      mkdirSync(out, { recursive: true });
      writeFileSync(join(out, 'summary.json'), JSON.stringify(summary, null, 1), { flag: 'wx' });
      writeFileSync(join(out, 'extract.json'), JSON.stringify(extract), { flag: 'wx' });
      writeFileSync(join(out, 'truth.json'), JSON.stringify(truth), { flag: 'wx' });
    }
    return { summary, extract, truth };
  } finally {
    rmSync(folder, { recursive: true, force: true });
  }
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? '').href) {
  const args = Object.fromEntries(process.argv.slice(2).reduce((pairs, value, i, all) => (i % 2 ? pairs : [...pairs, [all[i].replace(/^--/, ''), all[i + 1]]]), []));
  const begin = realNow();
  const { summary } = await simulate({ seed: Number(args.seed ?? 1601), customers: Number(args.customers ?? 80), out: args.out ?? null });
  const brief = Object.fromEntries(Object.entries(summary.runs).map(([k, r]) => [k, { fraud: r.fraud, legit: r.legit }]));
  console.log(JSON.stringify({ seconds: (realNow() - begin) / 1000, nonEnforcement: summary.nonEnforcement, featureAudit: summary.featureAudit, ...brief }, null, 1));
}
