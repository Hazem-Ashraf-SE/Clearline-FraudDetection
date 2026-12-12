// Offline only: read minimized, point-in-time cases from stdin; never opens a ledger.
import { challengerFeatures, vectorize11 } from './features11.js';
import { extractFeatures, modelInfo, scorePayment } from './risk.js';
import { applyPolicy } from './policy.js';
import { loadChallenger } from './challenger.js';
import { missingFeatures, productionIdentity } from './shadow-monitor.js';

const chunks = [];
for await (const chunk of process.stdin) chunks.push(chunk);
const cases = JSON.parse(Buffer.concat(chunks).toString('utf8'));
const challenger = loadChallenger();
const rows = cases.map(({ reference, payment, history, context }) => {
  const features = extractFeatures(payment, history);
  const prod = scorePayment(features), live = applyPolicy(prod, features, { ...context, history });
  const score = challenger.score(payment, history, context);
  return { reference, x: vectorize11(challengerFeatures(payment, history, context)),
    productionVersion: modelInfo.version, productionIdentity, challengerVersion: challenger.version, challengerIdentity: challenger.identity,
    modelScore: prod.risk, modelDecision: prod.decision, liveDecision: live.decision, liveRules: live.policy.rules,
    challengerProbability: score.probability, challengerDecision: ['BLOCK', 'FLAG'].includes(prod.decision) ? prod.decision : score.recommendation,
    missingFeatures: missingFeatures(payment, context), enforced: false };
});
process.stdout.write(JSON.stringify(rows));
