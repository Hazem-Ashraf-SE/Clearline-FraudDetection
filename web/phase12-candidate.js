// Offline scorer only. Not referenced by ledger.js/server.js or live policy configuration.
import { readFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { join } from 'node:path';
import { FEATURES_12 } from './features12.js';
export function loadResearchCandidate(directory) {
  const raw = readFileSync(join(directory, 'candidate.json'));
  const manifest = JSON.parse(readFileSync(join(directory, 'manifest.json'), 'utf8'));
  if (createHash('sha256').update(raw).digest('hex') !== manifest.candidate_sha256) throw new Error('Research candidate checksum differs');
  const model = JSON.parse(raw);
  if (JSON.stringify(model.features) !== JSON.stringify(FEATURES_12)) throw new Error('Research feature schema differs');
  function probability(vector) {
    if (vector.length !== FEATURES_12.length || !vector.every(Number.isFinite)) throw new Error('Invalid research vector');
    const x = model.indices.map(i => vector[i]);
    let margin;
    if (model.kind === 'logistic') {
      margin = model.intercept + x.reduce((sum, v, i) => sum + ((Math.sign(v) * Math.log1p(Math.abs(v)) - model.mean[i]) / model.scale[i]) * model.coef[i], 0);
    } else if (model.kind === 'xgb') {
      margin = Math.fround(model.base);
      for (const [left, right, indices, values] of model.xgb) {
        let node = 0, steps = 0;
        while (left[node] !== -1) {
          if (++steps > left.length) throw new Error('Invalid research tree');
          node = Math.fround(x[indices[node]]) < Math.fround(values[node]) ? left[node] : right[node];
        }
        margin = Math.fround(margin + Math.fround(values[node]));
      }
    } else throw new Error('Unsupported research model');
    const rawP = Math.max(1e-6, Math.min(1 - 1e-6, 1 / (1 + Math.exp(-Math.max(-60, Math.min(60, margin))))));
    const z = Math.max(-60, Math.min(60, model.platt[0] * Math.log(rawP / (1-rawP)) + model.platt[1]));
    return 1 / (1 + Math.exp(-z));
  }
  function score(vector, modelDecision = 'ALLOW') {
    const p = probability(vector);
    const abstain = [32, 33, 34, 35, 37].some(i => vector[i] === 0) || p >= .35 && p <= .65;
    return { identity: manifest.dsi, probability: p, evidenceStatus: abstain ? 'INSUFFICIENT_EVIDENCE' : 'NO_ABSTENTION_TRIGGER',
      rawRecommendation: p >= model.threshold ? 'FLAG' : 'ALLOW',
      conservativeRecommendation: ['BLOCK', 'FLAG'].includes(modelDecision) ? modelDecision : abstain || p >= model.threshold ? 'FLAG' : 'ALLOW', enforced: false };
  }
  return { version: model.version, identity: manifest.dsi, probability, score };
}
