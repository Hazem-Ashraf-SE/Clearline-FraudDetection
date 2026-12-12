import { writeFileSync } from 'node:fs';
import { features12, FEATURES_12 } from './features12.js';
import { developmentCases } from './sim12-development.js';
import { independentCases } from './sim12-independent.js';
import { challengerFeatures, vectorize11 } from './features11.js';
import { extractFeatures, scorePayment } from './risk.js';
import { applyPolicy } from './policy.js';
import { loadChallenger } from './challenger.js';

export function exportRow(row, challenger) {
  const { payment, history, balance, auth } = row;
  if (history.some(h => h.at >= payment.at || h.observedAt > payment.at)) throw new Error('Non-causal synthetic history');
  if (row.openingBalance - history.reduce((sum, h) => sum + h.cents, 0) !== balance) throw new Error('Synthetic balance arithmetic differs');
  const context = { balance, auth, cents: payment.cents, recipient: payment.recipient, recipientAge: payment.recipientAge,
    at: payment.at, history, resetCoverage: row.resetCoverage, historyComplete: row.historyComplete };
  const f = extractFeatures(payment, history), prod = scorePayment(f), live = applyPolicy(prod, f, context);
  const p11 = challenger.probability(vectorize11(challengerFeatures(payment, history, context)));
  return { group: row.group, recipientGroup: row.recipientGroup, caseId: row.caseId, environment: row.environment,
    scenario: row.scenario, label: row.label, cents: payment.cents, eventTime: payment.at, synthetic: true,
    x: features12(payment, history, context), prod: prod.decision, modelScore: prod.risk, v2: live.decision,
    p11, phase11: ['BLOCK', 'FLAG'].includes(prod.decision) ? prod.decision : p11 >= .05 ? 'FLAG' : 'ALLOW',
    pointInTimeChecked: true, accountingChecked: true };
}
if (process.argv[1]?.endsWith('phase12-data.mjs')) {
  const [split, seed, count, out] = process.argv.slice(2);
  const rows = split === 'independent_final' ? independentCases(Number(seed), Number(count)) : developmentCases(Number(seed), split, Number(count));
  const challenger = loadChallenger();
  writeFileSync(out, rows.map(row => JSON.stringify(exportRow(row, challenger))).join('\n') + '\n', { flag: 'wx' });
  console.log(JSON.stringify({ split, rows: rows.length, groups: Number(count), features: FEATURES_12.length, synthetic: true }));
}
