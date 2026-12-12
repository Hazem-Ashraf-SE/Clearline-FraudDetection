// Phase 17 research data generator. SIMULATION EVIDENCE ONLY.
//
//   node web/sim17.mjs --seed 1701 --customers 150 --mule-reuse 0.5 --out models/research/phase17-20261121/data/seed-1701
//
// Reuses the Phase 16 plan and the UNMODIFIED wallet ledger (web/sim16.mjs, web/ledger.js) and
// changes the plan in three documented ways, each removing a generator shortcut or making an
// assumption explicit:
//   1. legitimate customers sometimes mistype passwords (1-2 failures before ~4% of sign-ins,
//      3-4 before ~0.7%), so failed sign-ins are no longer a fraud-only artefact;
//   2. new sellers are shared: several genuine customers pay the same young seller account, so
//      inbound fan-in to a young account is not a fraud-only artefact;
//   3. --mule-reuse p: with probability p a fraud campaign pays a mule already used by an earlier
//      campaign (assumption: mule networks are reused). p = 0 removes the network signal entirely.
// One enforcing run (wallet-policy-2, no shadow). Outputs (write-once):
//   extract.json     Phase 15 contract extract (pseudonymous, what a real deployment would receive)
//   truth.json       generator labels, scenario and campaign: NEVER a model input
//   production.json  the production decision, score and 22 stored features per payment (baseline A/B)
import { createHmac } from 'node:crypto';
import { existsSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';
import { buildPlan, DAY, exportExtract, HISTORY_DAYS, MINUTE, readLedger, runPlan, START } from './sim16.mjs';

function rng(seed) {
  let a = seed >>> 0;
  return () => { a = (a + 0x6D2B79F5) >>> 0; let t = a; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
}

export function buildPlan17(seed, n, muleReuse) {
  const plan = buildPlan(seed, n);
  const random = rng(seed ^ 0x1717);
  const uniform = (low, high) => low + (high - low) * random();
  const registered = new Map(plan.events.filter(e => e.kind === 'register').map(e => [e.user, e.t]));
  const profile = new Map(plan.events.filter(e => e.kind === 'register').map(e => [e.user, e]));
  const added = [];
  // 1. legitimate password typos before home sign-ins
  for (const e of plan.events.filter(e => e.kind === 'batch_login')) {
    for (const user of e.users) {
      const u = random();
      const failures = u < .007 ? 3 + Math.floor(random() * 2) : u < .047 ? 1 + Math.floor(random() * 2) : 0;
      for (let f = 0; f < failures; f++) added.push({ t: e.t - uniform(1, 10) * MINUTE, kind: 'fail_login', user, device: profile.get(user).device, ip: profile.get(user).ip });
    }
  }
  // 2. shared sellers: each seller purchase may go to an earlier seller; sellers also get extra genuine buyers
  const sellers = plan.extras.filter(u => u.startsWith('sell'));
  const customers = plan.customers.map(c => c.user);
  const sellerPays = plan.events.filter(e => e.kind === 'pay' && e.scenario === 'L_new_seller').sort((a, b) => a.t - b.t);
  const usedSellers = [];
  for (const e of sellerPays) {
    const candidates = usedSellers.filter(s => registered.get(s) <= e.t - 30 * MINUTE);
    if (candidates.length && random() < .5) e.recipient = candidates[Math.floor(random() * candidates.length)];
    if (!usedSellers.includes(e.recipient)) usedSellers.push(e.recipient);
  }
  for (const seller of sellers) {
    for (let k = Math.floor(random() * 4); k > 0; k--) {
      const t = Math.max(registered.get(seller) + HOUR_OFFSET, START + HISTORY_DAYS * DAY) + uniform(.1, 6) * DAY;
      const buyer = customers[Math.floor(random() * customers.length)];
      const day = Math.floor((t - START) / DAY);
      const at = START + day * DAY + uniform(6, 19.5) * 3_600_000;
      if (at <= registered.get(seller)) continue;
      added.push({ t: at, kind: 'pay', session: 'home', user: buyer, recipient: seller, cents: Math.round(uniform(15, 120) * 100),
        label: 'legit', scenario: 'L_seller_repeat_buyer' });
    }
  }
  // 3. mule reuse across campaigns (explicit assumption)
  const firstPay = new Map();
  for (const e of plan.events.filter(e => e.kind === 'pay' && e.label === 'fraud').sort((a, b) => a.t - b.t)) {
    if (!firstPay.has(e.campaign)) firstPay.set(e.campaign, e);
  }
  const usedMules = [];
  const remap = new Map();
  for (const e of [...firstPay.values()].sort((a, b) => a.t - b.t)) {
    const own = e.recipient;
    const candidates = usedMules.filter(m => registered.get(m) <= e.t);
    if (e.scenario !== 'F_mule_fanout' && candidates.length && random() < muleReuse) remap.set(e.campaign, { from: own, to: candidates[Math.floor(random() * candidates.length)] });
    usedMules.push(own);
  }
  for (const e of plan.events) {
    const change = e.kind === 'pay' && e.label === 'fraud' && remap.get(e.campaign);
    if (change && e.recipient === change.from) e.recipient = change.to;
  }
  // Home sessions for added buyers: reuse the Phase 16 rule (morning 05:00Z / afternoon 12:30Z batch).
  for (const e of added.filter(e => e.kind === 'pay')) {
    const day = Math.floor((e.t - START) / DAY), slot = e.t - (START + day * DAY) < 12.5 * 3_600_000 ? 0 : 1;
    const at = START + day * DAY + (slot ? 12.5 : 5) * 3_600_000;
    e.session = `home:${e.user}:${at}`;
    let batch = plan.events.find(x => x.kind === 'batch_login' && x.t === at);
    if (!batch) { batch = { t: at, kind: 'batch_login', users: [] }; plan.events.push(batch); }
    if (!batch.users.includes(e.user)) batch.users.push(e.user);
  }
  plan.events.push(...added);
  const rank = { register: 0, credit: 1, fail_login: 2, batch_login: 3, reset: 4, login: 5, pay: 6 };
  plan.events.sort((x, y) => x.t - y.t || rank[x.kind] - rank[y.kind]);
  plan.events.forEach((e, i) => { e.seq = i; });
  plan.muleReuse = muleReuse;
  plan.reusedCampaigns = remap.size;
  return plan;
}
const HOUR_OFFSET = 30 * MINUTE;

export async function generate({ seed, customers, muleReuse, out }) {
  if (existsSync(out)) throw new Error(`${out} exists; research data is never overwritten`);
  const plan = buildPlan17(seed, customers, muleReuse);
  const folder = mkdtempSync(join(tmpdir(), 'sim17-'));
  try {
    const database = join(folder, 'wallet.db');
    const run = await runPlan(plan, database, { policy: 'wallet-policy-2' });
    const rows = readLedger(database);
    const { extract, truth } = exportExtract(plan, run.records, rows, seed);
    const pseudo = value => createHmac('sha256', `sim16-pseudonym-${seed}`).update(String(value)).digest('hex').slice(0, 32);
    const byPayment = new Map(rows.payments.map(p => [p.id, p]));
    const production = {}, campaigns = {};
    for (const r of run.records.filter(r => r.payment)) {
      const p = byPayment.get(r.payment), risk = JSON.parse(p.risk);
      production[pseudo(p.id)] = { status: p.status, risk: risk.risk ?? null, modelDecision: risk.modelDecision ?? null,
        rules: risk.policy?.rules ?? [], features: JSON.parse(p.features) };
      campaigns[pseudo(p.id)] = { campaign: r.campaign, customer: pseudo(r.user) };
    }
    for (const [id, c] of Object.entries(campaigns)) Object.assign(truth[id], c);
    mkdirSync(out, { recursive: true });
    const meta = { seed, customers, muleReuse, reusedCampaigns: plan.reusedCampaigns, payments: extract.payments.length,
      identity: run.identity, evaluationStart: new Date(START + HISTORY_DAYS * DAY).toISOString(),
      evidence: 'SIMULATION ONLY: generated customers, attacks and outcomes' };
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
  const meta = await generate({ seed: Number(args.seed), customers: Number(args.customers ?? 150), muleReuse: Number(args['mule-reuse'] ?? .5), out: args.out });
  console.log(JSON.stringify(meta));
}
