// Remediation simulator variants. SIMULATION EVIDENCE ONLY.
//
//   node web/sim-remediation.mjs --seed 1801 --variant realistic --out models/research/remediation-20261121/data/seed-1801
//
// Builds on the Phase 17 plan (web/sim17.mjs -> web/sim16.mjs) and the UNMODIFIED wallet ledger.
// Variants change the population, never the decision code:
//   realistic      ~35% of customers open their account 20-44 days into the period (new and sparse
//                  histories at fraud time); 12 new + 8 established merchant accounts with 2-10
//                  genuine repeat buyers each (in addition to the Phase 17 sellers)
//   seller_heavy   as realistic, with 35 new + 25 established merchants and 3-15 buyers each
//   overlap        as realistic, and the moderate scam is re-parameterised to look like a genuine
//                  purchase (amount $15-$120, mule opened 0-3 days earlier) to test whether any
//                  detection of it depended on generator parameters
// Outputs (write-once): meta.json, extract.json (Phase 15 contract), truth.json (labels, scenario,
// recipient kind; never a model input), production.json (production decision + 22 features).
import { createHmac } from 'node:crypto';
import { existsSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';
import { DAY, END, exportExtract, HISTORY_DAYS, MINUTE, readLedger, runPlan, START } from './sim16.mjs';
import { buildPlan17 } from './sim17.mjs';

const HOUR = 3_600_000;
export const VARIANTS = {
  realistic: { lateShare: .35, newMerchants: 12, establishedMerchants: 8, buyers: [2, 10], overlap: false },
  seller_heavy: { lateShare: .35, newMerchants: 35, establishedMerchants: 25, buyers: [3, 15], overlap: false },
  overlap: { lateShare: .35, newMerchants: 12, establishedMerchants: 8, buyers: [2, 10], overlap: true },
};

function rng(seed) {
  let a = seed >>> 0;
  return () => { a = (a + 0x6D2B79F5) >>> 0; let t = a; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
}
const sessionAt = t => { const day = Math.floor((t - START) / DAY); return START + day * DAY + (t - (START + day * DAY) < 12.5 * HOUR ? 5 : 12.5) * HOUR; };

export function buildVariant(seed, n, variantName) {
  const v = VARIANTS[variantName];
  if (!v) throw new Error(`Unknown variant ${variantName}`);
  const plan = buildPlan17(seed, n, .5);
  const random = rng(seed ^ 0x1818);
  const uniform = (a, b) => a + (b - a) * random();
  const recipientKind = {};
  // 1. late-joining customers: account opens on a day in [20, 44]; nothing of theirs exists before that
  const joined = new Map();
  for (const c of plan.customers) if (random() < v.lateShare) joined.set(c.user, START + uniform(20, 44) * DAY);
  plan.events = plan.events.filter(e => {
    if (e.kind === 'register' && joined.has(e.user)) { e.t = joined.get(e.user); return true; }
    if (e.kind === 'credit' && joined.has(e.user)) {
      if (e.t < joined.get(e.user) + HOUR) { e.t = joined.get(e.user) + HOUR; }    // opening credit right after joining
      return true;
    }
    if (e.kind === 'batch_login') { e.users = e.users.filter(u => !joined.has(u) || joined.get(u) < e.t); return e.users.length > 0; }
    if (['pay', 'login', 'fail_login', 'reset'].includes(e.kind)) {
      if (joined.has(e.user) && e.t < joined.get(e.user) + HOUR) return false;
      if (e.kind === 'pay' && joined.has(e.recipient) && e.t < joined.get(e.recipient) + HOUR) return false;
    }
    return true;
  });
  // A late joiner's salary before joining becomes part of the opening credit (dropped duplicates are harmless).
  // 2. merchants: genuine accounts that receive repeat purchases from many customers
  const customers = plan.customers.map(c => c.user);
  const exists = (user, t) => !joined.has(user) || joined.get(user) + HOUR <= t;
  const added = [];
  let m = 0;
  for (const [count, established] of [[v.newMerchants, false], [v.establishedMerchants, true]]) {
    for (let k = 0; k < count; k++, m++) {
      const user = `shop${String(m).padStart(4, '0')}`;
      const created = established ? START - uniform(60, 400) * DAY : START + uniform(28, 45) * DAY;
      recipientKind[user] = established ? 'established_merchant' : 'new_merchant';
      added.push({ t: created, kind: 'register', user, name: `Shop ${m}`, password: `sim-remediation-fixture-shop-${m}`, device: `shop-dev-${m}`, ip: `10.240.${m % 250}.7` });
      const from = Math.max(created + HOUR, START + (established ? 0 : 0) * DAY);
      for (let b = Math.floor(uniform(v.buyers[0], v.buyers[1] + 1)); b > 0; b--) {
        const day = Math.floor((from - START) / DAY) + Math.floor(uniform(0, Math.max(1, (END - from) / DAY - 1)));
        const t = START + day * DAY + uniform(6, 19.5) * HOUR;
        const buyer = customers[Math.floor(random() * customers.length)];
        if (t <= from || t >= END || !exists(buyer, t)) continue;
        added.push({ t, kind: 'pay', user: buyer, recipient: user, cents: Math.round(uniform(8, 150) * 100), label: 'legit',
          scenario: established ? 'L_established_merchant' : 'L_new_merchant_purchase', session: 'home' });
      }
    }
  }
  // 3. overlap variant: the moderate scam looks like a purchase from a young merchant
  if (v.overlap) {
    const used = new Map();
    for (const e of plan.events) if (e.kind === 'pay') used.set(e.recipient, (used.get(e.recipient) ?? 0) + 1);
    for (const e of plan.events.filter(e => e.kind === 'pay' && e.scenario === 'F_app_scam_moderate')) {
      e.cents = Math.round(uniform(15, 120) * 100);
      const reg = plan.events.find(x => x.kind === 'register' && x.user === e.recipient);
      if (reg && used.get(e.recipient) === 1) reg.t = e.t - uniform(0, 3) * DAY;
    }
  }
  // Home sessions for every payment whose session was re-timed or added.
  plan.events.push(...added);
  const batches = new Map(plan.events.filter(e => e.kind === 'batch_login').map(e => [e.t, e]));
  for (const e of plan.events.filter(e => e.kind === 'pay' && (e.session === 'home' || String(e.session).startsWith('home:')))) {
    const at = sessionAt(e.t);
    e.session = `home:${e.user}:${at}`;
    if (!batches.has(at)) { const batch = { t: at, kind: 'batch_login', users: [] }; batches.set(at, batch); plan.events.push(batch); }
    const batch = batches.get(at);
    if (!batch.users.includes(e.user)) batch.users.push(e.user);
  }
  for (const batch of batches.values()) batch.users = batch.users.filter(u => exists(u, batch.t)).sort();
  plan.events = plan.events.filter(e => e.kind !== 'batch_login' || e.users.length);
  const rank = { register: 0, credit: 1, fail_login: 2, batch_login: 3, reset: 4, login: 5, pay: 6 };
  plan.events.sort((x, y) => x.t - y.t || rank[x.kind] - rank[y.kind]);
  plan.events.forEach((e, i) => { e.seq = i; });
  plan.extras.push(...Object.keys(recipientKind));
  for (const c of customers) recipientKind[c] = 'person';
  for (const u of plan.extras) recipientKind[u] ??= u.startsWith('sell') ? 'new_merchant' : 'mule';
  plan.recipientKind = recipientKind;
  plan.joined = Object.fromEntries([...joined].map(([u, t]) => [u, t]));
  plan.variant = variantName;
  return plan;
}

export async function generate({ seed, customers = 150, variant, out }) {
  if (existsSync(out)) throw new Error(`${out} exists; research data is never overwritten`);
  const plan = buildVariant(seed, customers, variant);
  const folder = mkdtempSync(join(tmpdir(), 'simrem-'));
  try {
    const database = join(folder, 'wallet.db');
    const run = await runPlan(plan, database, { policy: 'wallet-policy-2' });
    const rows = readLedger(database);
    const { extract, truth } = exportExtract(plan, run.records, rows, seed);
    const pseudo = value => createHmac('sha256', `sim16-pseudonym-${seed}`).update(String(value)).digest('hex').slice(0, 32);
    const byPayment = new Map(rows.payments.map(p => [p.id, p]));
    const production = {};
    for (const r of run.records.filter(r => r.payment)) {
      const p = byPayment.get(r.payment), risk = JSON.parse(p.risk);
      const id = pseudo(p.id);
      production[id] = { status: p.status, risk: risk.risk ?? null, modelDecision: risk.modelDecision ?? null,
        rules: risk.policy?.rules ?? [], features: JSON.parse(p.features) };
      Object.assign(truth[id], { campaign: r.campaign, customer: pseudo(r.user), recipient_kind: plan.recipientKind[r.recipient] ?? 'unknown',
        sender_joined_late: r.user in plan.joined });
    }
    const errors = run.records.filter(r => String(r.status).startsWith('ERROR')).length;
    const meta = { seed, customers, variant, payments: extract.payments.length, errors, lateJoiners: Object.keys(plan.joined).length,
      merchants: Object.values(plan.recipientKind).filter(k => k.endsWith('merchant')).length, identity: run.identity,
      evaluationStart: new Date(START + HISTORY_DAYS * DAY).toISOString(), evidence: 'SIMULATION ONLY: generated customers, attacks and outcomes' };
    mkdirSync(out, { recursive: true });
    for (const [name, value] of [['meta.json', meta], ['extract.json', extract], ['truth.json', truth], ['production.json', production]]) {
      writeFileSync(join(out, name), JSON.stringify(value), { flag: 'wx' });
    }
    return meta;
  } finally {
    rmSync(folder, { recursive: true, force: true });
  }
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? '').href) {
  const args = Object.fromEntries(process.argv.slice(2).reduce((pairs, value, i, all) => (i % 2 ? pairs : [...pairs, [all[i].replace(/^--/, ''), all[i + 1]]]), []));
  console.log(JSON.stringify(await generate({ seed: Number(args.seed), customers: Number(args.customers ?? 150), variant: args.variant, out: args.out })));
}
