// Seeded synthetic wallet scenarios (SIMULATION EVIDENCE ONLY, not real-world performance).
//
//   node web/scenarios.mjs --seed 202 --cases 400 --out models/research/wallet-audit-20261121/scenarios-seed202.json
//
// Each scenario draws randomized histories, amounts, balances, devices, recipients and
// authentication telemetry, then compares three decision systems on identical inputs:
// the frozen model alone, model + wallet-policy-1, and model + wallet-policy-2.
// The labels come from how each case was generated, so the metrics measure separation of
// these *assumed* behaviours, not fraud rates in any real population.
import { writeFileSync } from 'node:fs';
import { applyPolicy } from './policy.js';
import { extractFeatures, scorePayment } from './risk.js';

const args = Object.fromEntries(process.argv.slice(2).reduce((pairs, value, i, all) => (i % 2 ? pairs : [...pairs, [all[i].replace(/^--/, ''), all[i + 1]]]), []));
const seed = Number(args.seed ?? 101);
const cases = Number(args.cases ?? 300);

function rng(seedValue) {
  let a = seedValue >>> 0;
  return () => { a = (a + 0x6D2B79F5) >>> 0; let t = a; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
}
const random = rng(seed);
const uniform = (low, high) => low + (high - low) * random();
const int = (low, high) => Math.floor(uniform(low, high + 1));
const pick = values => values[Math.floor(random() * values.length)];
const DAY = 86_400_000, HOUR = 3_600_000, MINUTE = 60_000;
const device = 'phone-1';
const cents = dollars => Math.max(1, Math.round(dollars * 100));

function historyRows(n, average, end, { gapDays = [1, 4], recipients = ['r1', 'r2', 'r3'] } = {}) {
  const rows = [];
  let at = end - n * 3 * DAY;
  for (let i = 0; i < n; i++) {
    at += uniform(...gapDays) * DAY;
    if (at >= end - HOUR) break;
    rows.push({ at, cents: cents(average * Math.exp(uniform(-.35, .35))), channel: 'TRANSFER', device, country: null,
      ip: '10.0.0.1', recipient: pick(recipients), learn: 1 });
  }
  return rows;
}

function daytime(base) {
  const date = new Date(base);
  date.setUTCHours(int(7, 18), int(0, 59));        // 09:00-20:59 Cairo
  return date.getTime();
}

// Each generator returns { history, payment, balance, auth }.
const SCENARIOS = {
  // Legitimate
  L_NEW_WALLET_SMALL: () => { const at = daytime(Date.UTC(2026, 9, int(1, 28))); return { history: [], balance: cents(uniform(200, 2000)),
    payment: { at, cents: cents(uniform(5, 150)), recipient: 'new', recipientAge: int(0, 400) } }; },
  L_NEW_WALLET_RENT: () => { const at = daytime(Date.UTC(2026, 9, int(1, 28))); const amount = uniform(250, 1500);
    return { history: [], balance: cents(amount * uniform(1.3, 5)), payment: { at, cents: cents(amount), recipient: 'new', recipientAge: int(60, 3000) } }; },
  L_KNOWN_NORMAL: () => normalCase({ known: true }),
  L_NEW_PAYEE_NORMAL: () => normalCase({ known: false }),
  L_BIG_PURCHASE_NEW_PAYEE: () => normalCase({ known: false, multiple: [5, 15], minimum: 200, recipientAge: [100, 3000] }),
  L_DEVICE_UPGRADE: () => normalCase({ known: random() < .5, newDevice: true }),
  L_DEVICE_UPGRADE_BIGGER: () => normalCase({ known: false, newDevice: true, multiple: [3, 6], recipientAge: [200, 3000] }),
  L_DORMANT_RETURN: () => normalCase({ known: true, dormantDays: [120, 300] }),
  L_FAMILY_SUPPORT_FULL_BALANCE: () => normalCase({ known: true, drain: [.85, 1] }),
  L_SPLIT_BILL_THREE_FRIENDS: () => fanout({ legit: true }),
  // Fraudulent
  F_DOMESTIC_ATO_NEW_DEVICE_DRAIN: () => normalCase({ known: false, newDevice: true, drain: [.8, 1], recipientAge: [0, 5], fraud: true }),
  F_STOLEN_PHONE_DRAIN: () => normalCase({ known: false, drain: [.8, 1], recipientAge: [0, 30], fraud: true }),
  F_FAILED_LOGINS_THEN_ATO: () => normalCase({ known: false, newDevice: true, multiple: [2, 8], minimum: 50, recipientAge: [0, 60],
    auth: { failedBeforeSession: int(3, 8) }, fraud: true }),
  F_PASSWORD_RESET_ATO: () => normalCase({ known: false, newDevice: random() < .5, multiple: [1.5, 6], minimum: 50, recipientAge: [0, 60],
    auth: { credentialChangeHours: uniform(.2, 12) }, fraud: true }),
  F_MULE_FANOUT: () => fanout({ legit: false }),
  F_PROBE_THEN_LARGE: () => probeThenLarge(),
  F_LONG_HISTORY_SPIKE: () => normalCase({ known: false, n: [30, 60], multiple: [5, 20], minimum: 200, recipientAge: [0, 5], fraud: true }),
  F_NEW_ACCOUNT_CASHOUT: () => { const at = daytime(Date.UTC(2026, 9, int(1, 28))); const amount = uniform(250, 3000);
    return { history: [], balance: cents(amount / uniform(.85, 1)), payment: { at, cents: cents(amount), recipient: 'new', recipientAge: int(0, 3) } }; },
  F_DORMANT_TAKEOVER: () => normalCase({ known: false, newDevice: true, dormantDays: [120, 300], drain: [.7, 1], recipientAge: [0, 10], fraud: true }),
};

function normalCase({ known, newDevice = false, multiple = [.5, 2], minimum = 0, recipientAge = [30, 1500], drain, dormantDays,
  n = [5, 40], auth = {} }) {
  const average = uniform(20, 300);
  const end = Date.UTC(2026, 10, int(1, 25));
  const at = daytime(dormantDays ? end + uniform(...dormantDays) * DAY : end + uniform(.2, 3) * DAY);
  const history = historyRows(int(...n), average, end);
  const balance = cents(average * uniform(3, 20));
  let amount = drain ? balance / 100 * uniform(...drain) : Math.max(minimum, average * uniform(...multiple));
  amount = Math.min(amount, balance / 100);
  return { history, balance, auth,
    payment: { at, cents: cents(amount), recipient: known ? pick(['r1', 'r2', 'r3']) : 'new', recipientAge: int(...recipientAge),
      device: newDevice ? 'phone-2' : device } };
}

function fanout({ legit }) {
  const average = uniform(20, 200);
  const end = Date.UTC(2026, 10, int(1, 25));
  const at = daytime(end + uniform(.5, 3) * DAY);
  const history = historyRows(int(5, 30), average, end);
  const prior = legit ? 2 : int(2, 4);
  const amount = () => legit ? uniform(5, 40) : average * uniform(.5, 2);
  for (let i = prior; i >= 1; i--) history.push({ at: at - i * uniform(5, 18) * MINUTE, cents: cents(amount()), channel: 'TRANSFER', device,
    country: null, ip: '10.0.0.1', recipient: `fresh${i}`, learn: 1 });
  history.sort((a, b) => a.at - b.at);
  return { history, balance: cents(average * 20), payment: { at, cents: cents(amount()), recipient: 'new', recipientAge: legit ? int(30, 2000) : int(0, 20) } };
}

function probeThenLarge() {
  const average = uniform(20, 200);
  const end = Date.UTC(2026, 10, int(1, 25));
  const at = daytime(end + uniform(.5, 3) * DAY);
  const history = historyRows(int(0, 20), average, end);
  history.push({ at: at - uniform(2, 15) * MINUTE, cents: cents(uniform(1, 5)), channel: 'TRANSFER', device, country: null, ip: '10.0.0.1',
    recipient: 'new', learn: 1 });
  const balance = cents(average * uniform(5, 20) + 300);
  return { history, balance, payment: { at, cents: Math.min(balance, cents(Math.max(250, average * uniform(4, 12)))), recipient: 'new', recipientAge: int(0, 10) } };
}

function evaluate(generated) {
  const { history, balance, auth = {}, payment } = generated;
  const full = { channel: 'TRANSFER', device, country: null, ip: '10.0.0.1', verified: true, ...payment };
  const features = extractFeatures(full, history);
  const model = scorePayment(features);
  const context = { cents: full.cents, balance, recipient: full.recipient, recipientAge: full.recipientAge, history, at: full.at, auth };
  return { cents: full.cents, risk: model.risk, model: model.decision,
    v1: applyPolicy(model, features, context, 'wallet-policy-1').decision,
    v2: applyPolicy(model, features, context, 'wallet-policy-2').decision, missing: { country: true } };
}

const systems = ['model', 'v1', 'v2'];
const results = {};
const all = [];
for (const [name, generate] of Object.entries(SCENARIOS)) {
  const rows = Array.from({ length: cases }, () => evaluate(generate()));
  const fraud = name.startsWith('F_');
  all.push(...rows.map(row => ({ ...row, fraud })));
  results[name] = { fraud, cases: rows.length, review_band_model: rows.filter(row => row.risk >= .45 && row.risk < .455).length,
    median_risk: rows.map(row => row.risk).sort((a, b) => a - b)[Math.floor(rows.length / 2)],
    ...Object.fromEntries(systems.map(system => [system, ['ALLOW', 'FLAG', 'BLOCK'].reduce((out, decision) =>
      ({ ...out, [decision]: rows.filter(row => row[system] === decision).length }), {})])) };
}

function summary(system) {
  const fraud = all.filter(row => row.fraud), legit = all.filter(row => !row.fraud);
  const stopped = rows => rows.filter(row => row[system] !== 'ALLOW');
  const value = rows => rows.reduce((sum, row) => sum + row.cents, 0);
  return {
    fraud_intercept_rate: stopped(fraud).length / fraud.length, fraud_block_rate: fraud.filter(row => row[system] === 'BLOCK').length / fraud.length,
    fraud_value_intercepted: value(stopped(fraud)) / value(fraud),
    legit_hold_rate: legit.filter(row => row[system] === 'FLAG').length / legit.length,
    legit_block_rate: legit.filter(row => row[system] === 'BLOCK').length / legit.length,
    legit_value_disrupted: value(stopped(legit)) / value(legit),
    holds_per_1000_payments: 1000 * all.filter(row => row[system] === 'FLAG').length / all.length,
  };
}
const report = { seed, cases_per_scenario: cases, note: 'Synthetic scenarios; labels are generator assumptions. Not real-world performance.',
  review_band_share_model: all.filter(row => row.risk >= .45 && row.risk < .455).length / all.length,
  summary: Object.fromEntries(systems.map(system => [system, summary(system)])), scenarios: results };
if (args.out) writeFileSync(args.out, JSON.stringify(report, null, 1));
const pct = value => `${(value * 100).toFixed(1)}%`;
console.log(`seed ${seed}, ${cases} cases per scenario; model risk in [0.45, 0.455): ${pct(report.review_band_share_model)}`);
for (const [name, row] of Object.entries(results)) {
  console.log(name.padEnd(32), systems.map(s => `${s} A${row[s].ALLOW} H${row[s].FLAG} B${row[s].BLOCK}`).join(' | '));
}
for (const system of systems) console.log(system.padEnd(6), Object.entries(report.summary[system]).map(([k, v]) => `${k}=${k.startsWith('holds') ? v.toFixed(0) : pct(v)}`).join(' '));
