// Phase 11 challenger scorer for the wallet. SHADOW ONLY: its result is recorded next to the
// live decision and never changes it (CLEARLINE_CHALLENGER=shadow to enable; off by default).
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { challengerFeatures, FEATURES_11, vectorize11 } from './features11.js';
import { challengerIdentity } from './shadow-monitor.js';

export const DEFAULT_CHALLENGER = fileURLToPath(new URL('../models/research/phase11-20261121/challenger/challenger-model.json', import.meta.url));
const LIMIT = Math.log((1 - 1e-6) / 1e-6);        // the Python reference clips probabilities to [1e-6, 1 - 1e-6]

export function loadChallenger(path = DEFAULT_CHALLENGER) {
  const raw = readFileSync(path);
  const expected = readFileSync(path.replace(/\.json$/, '.sha256'), 'utf8').trim();
  if (createHash('sha256').update(raw).digest('hex') !== expected) throw new Error('Challenger export checksum differs');
  const model = JSON.parse(raw);
  if (JSON.stringify(model.features) !== JSON.stringify(FEATURES_11)) throw new Error('Challenger feature schema differs');
  const [slope, intercept] = model.platt;

  function probability(vector) {
    if (!Array.isArray(vector) || vector.length !== FEATURES_11.length) throw new Error('Challenger vector length differs');
    const x = vector.map(value => Math.fround(value));
    if (!x.every(Number.isFinite)) throw new Error('A challenger feature is missing or invalid');
    let margin = Math.fround(model.base);
    for (const [left, right, indices, values] of model.xgb) {
      let node = 0;
      while (left[node] !== -1) node = x[indices[node]] < Math.fround(values[node]) ? left[node] : right[node];
      margin = Math.fround(margin + Math.fround(values[node]));
    }
    const logit = Math.max(-LIMIT, Math.min(LIMIT, margin));
    return 1 / (1 + Math.exp(-(slope * logit + intercept)));
  }

  function score(payment, history, context) {
    const p = probability(vectorize11(challengerFeatures(payment, history, context)));
    return { version: model.version, probability: Number(p.toFixed(6)), recommendation: p >= model.hold_threshold ? 'FLAG' : 'ALLOW',
      threshold: model.hold_threshold, enforced: false };
  }
  return { version: model.version, identity: challengerIdentity(path), probability, score };
}
