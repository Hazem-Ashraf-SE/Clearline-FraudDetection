import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { w1Candidate } from './policy-candidate.js';

const digestSources = paths => createHash('sha256').update(JSON.stringify({ node: process.versions.node,
  files: paths.map(path => [path, createHash('sha256').update(readFileSync(new URL(path, import.meta.url))).digest('hex')]) })).digest('hex');
const productionSourceDigest = digestSources(['./risk.js', './policy.js', './serving-model.json', './ledger.js', './server.js', './passwords.js']);
export const identifyProduction = policy => `dsi-wallet-${createHash('sha256').update(productionSourceDigest).update(policy).digest('hex').slice(0, 16)}`;
export const productionIdentity = identifyProduction('wallet-policy-2');
export function challengerIdentity(path) {
  return `dsi-wallet-challenger-${createHash('sha256').update(readFileSync(path))
    .update(digestSources(['./challenger.js', './features11.js', './risk.js', './ledger.js', './server.js', './shadow-monitor.js', './policy-candidate.js'])).digest('hex').slice(0, 16)}`;
}

export function missingFeatures(payment, context) {
  const missing = [];
  if (context.recipientAge == null) missing.push('recipient_age_days');
  if (!payment.device) missing.push('device');
  for (const [key, name] of [['failedBeforeSession', 'failed_before_session'], ['sessionAgeMinutes', 'session_age_minutes']]) {
    if (context.auth?.[key] == null) missing.push(name);
  }
  // Null reset means no observed reset, not necessarily missing collection.
  if (!context.auth || context.auth.failedBeforeSession == null && context.auth.sessionAgeMinutes == null
    || context.auth.credentialChangeHours === -1) missing.push('credential_reset_hours');
  if (payment.country == null) missing.push('country');
  return missing;
}

export function observeShadow(challenger, payment, history, context, risk, features, candidateMode) {
  const start = performance.now();
  const base = { version: challenger.version ?? 'unavailable', identity: challenger.identity ?? 'unavailable',
    productionIdentity: identifyProduction(risk.policy?.version ?? 'unrecorded'), productionVersion: risk.model, modelScore: risk.risk, modelDecision: risk.modelDecision,
    livePolicy: risk.policy?.version, liveDecision: risk.decision, rules: risk.policy?.rules ?? [],
    missingFeatures: missingFeatures(payment, context), timestamp: new Date(payment.at).toISOString(),
    decisionLatencyMs: risk.inferenceMs, enforced: false };
  try {
    const result = challenger.score(payment, history.filter(row => row.at < payment.at), context);
    if (!Number.isFinite(result.probability) || result.probability < 0 || result.probability > 1
      || !['FLAG', 'ALLOW'].includes(result.recommendation) || result.version !== challenger.version) throw new Error('Invalid shadow result');
    return { ...base, probability: result.probability, recommendation: result.recommendation,
      effectiveRecommendation: risk.modelDecision === 'BLOCK' ? 'BLOCK' : risk.modelDecision === 'FLAG' ? 'FLAG' : result.recommendation,
      threshold: result.threshold, candidate: candidateMode !== 'off' && risk.policy?.version !== 'wallet-policy-2'
        ? { version: `wallet-policy-3-w1-${candidateMode}-candidate`, unavailable: true, reason: 'requires-wallet-policy-2', enforced: false }
        : w1Candidate({ decision: risk.modelDecision }, risk, features, context, candidateMode),
      latencyMs: performance.now() - start };
  } catch {
    return { ...base, error: true, failure: 'challenger_scoring_failed', latencyMs: performance.now() - start };
  }
}

export function shadowSummary(rows, enabled, counters = {}) {
  const successful = rows.filter(row => !row.error);
  const distribution = key => Array.from({ length: 10 }, (_, i) => ({ low: i / 10, high: (i + 1) / 10,
    count: (key === 'modelScore' ? rows : successful).filter(row => Number.isFinite(row[key]) && Math.min(9, Math.floor(row[key] * 10)) === i).length }));
  const count = (live, candidate) => successful.filter(row => row.liveDecision === live && row.recommendation === candidate).length;
  const agree = successful.filter(row => row.liveDecision === row.recommendation).length;
  const effectiveAgree = successful.filter(row => row.liveDecision === row.effectiveRecommendation).length;
  const missing = {};
  for (const row of rows) for (const feature of row.missingFeatures) missing[feature] = (missing[feature] ?? 0) + 1;
  const quantiles = values => {
    values = values.filter(Number.isFinite).sort((a, b) => a - b);
    const q = p => values.length ? values[Math.max(0, Math.ceil(p * values.length) - 1)] : null;
    return { p50: q(.5), p95: q(.95), p99: q(.99), max: values.at(-1) ?? null };
  };
  return { enabled, enforced: false, total: rows.length, successful: successful.length, failures: rows.length - successful.length,
    ...counters, agreementRate: successful.length ? agree / successful.length : null,
    disagreementRate: successful.length ? 1 - agree / successful.length : null,
    effectiveAgreementRate: successful.length ? effectiveAgree / successful.length : null,
    liveBlockChallengerAllow: count('BLOCK', 'ALLOW'), liveHoldChallengerAllow: count('FLAG', 'ALLOW'),
    liveAllowChallengerHold: count('ALLOW', 'FLAG'), modelScores: distribution('modelScore'), challengerScores: distribution('probability'),
    missing: Object.entries(missing).map(([feature, count]) => ({ feature, count, rate: rows.length ? count / rows.length : null })),
    latencyMs: quantiles(rows.map(row => row.latencyMs)), decisionLatencyMs: quantiles(rows.map(row => row.decisionLatencyMs)),
    identities: [...new Set(rows.map(row => `${row.productionIdentity} / ${row.identity}`))],
    recent: rows.slice(0, 100),
    caveat: 'Agreement does not establish correctness. Recommendations are not enforced. Payment outcomes are not fraud labels.' };
}
