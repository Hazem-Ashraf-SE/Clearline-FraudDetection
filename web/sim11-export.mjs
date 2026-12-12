// Export a Phase 11 synthetic split as JSON Lines: challenger features, label, scenario, amount,
// and the decisions of the frozen model and of wallet-policy-1/-2 on the identical case.
//
//   node web/sim11-export.mjs --split train --seed 11001 --cases 600 --out <file>
//   node web/sim11-export.mjs --split final --seed 11101 --variant shifted --cases 400 --out <file>
//
// Final-only typologies are emitted only for --split final.
import { writeFileSync } from 'node:fs';
import { challengerFeatures, vectorize11 } from './features11.js';
import { applyPolicy } from './policy.js';
import { extractFeatures, scorePayment } from './risk.js';
import { makeSimulator } from './sim11.js';

const args = Object.fromEntries(process.argv.slice(2).reduce((pairs, value, i, all) =>
  (i % 2 ? pairs : [...pairs, [all[i].replace(/^--/, ''), all[i + 1]]]), []));
const split = args.split, seed = Number(args.seed), cases = Number(args.cases ?? 400), variant = args.variant ?? 'base';
if (!['train', 'validation', 'final'].includes(split) || !Number.isFinite(seed) || !args.out) throw new Error('Usage: --split --seed --out');
const { legit, fraud, finalOnly } = makeSimulator(seed, variant);
const generators = { ...legit, ...fraud, ...(split === 'final' ? finalOnly : {}) };
const lines = [];
const start = performance.now();
for (const [scenario, generate] of Object.entries(generators)) {
  for (let i = 0; i < cases; i++) {
    const { history, balance, payment, auth, profile } = generate();
    const context = { cents: payment.cents, balance, recipient: payment.recipient, recipientAge: payment.recipientAge, history, at: payment.at, auth };
    const base = extractFeatures(payment, history);
    const model = scorePayment(base);
    const features = challengerFeatures(payment, history, context);
    lines.push(JSON.stringify({ scenario, profile, label: Number(scenario.startsWith('F_')), cents: payment.cents, x: vectorize11(features),
      prod_risk: model.risk, prod: model.decision, prod_parts: [model.components.supervised, model.components.anomaly, model.components.rules], v1: applyPolicy(model, base, context, 'wallet-policy-1').decision,
      v2: applyPolicy(model, base, context, 'wallet-policy-2').decision,
      v2_rules: applyPolicy(model, base, context, 'wallet-policy-2').policy.rules }));
  }
}
writeFileSync(args.out, lines.join('\n') + '\n');
console.log(JSON.stringify({ split, seed, variant, rows: lines.length, scenarios: Object.keys(generators).length,
  ms_per_case: Number(((performance.now() - start) / lines.length).toFixed(3)) }));
