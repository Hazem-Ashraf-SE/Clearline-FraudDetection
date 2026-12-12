// Decision latency on one core: frozen model + wallet policy, with and without the Phase 11 shadow.
//   node web/latency-bench.mjs
import { loadChallenger } from './challenger.js';
import { applyPolicy } from './policy.js';
import { extractFeatures, scorePayment } from './risk.js';

const DAY = 86_400_000;
const start = Date.UTC(2026, 9, 1, 9);
const history = Array.from({ length: 40 }, (_, i) => ({ at: start + i * DAY, cents: 5000 + i * 37, channel: 'TRANSFER', device: 'd1',
  country: null, ip: '10.0.0.1', recipient: `r${i % 5}`, learn: 1 }));
const payment = { at: start + 42 * DAY, cents: 90_000, channel: 'TRANSFER', device: 'd2', country: null, ip: '10.0.0.1', verified: true,
  recipient: 'new', recipientAge: 3 };
const context = { cents: payment.cents, balance: 120_000, recipient: 'new', recipientAge: 3, history, at: payment.at,
  auth: { failedBeforeSession: 0, credentialChangeHours: null, sessionAgeMinutes: 12 } };
const challenger = loadChallenger();
function measure(withShadow, n = 3000) {
  const times = [];
  for (let i = 0; i < n; i++) {
    const begin = performance.now();
    const features = extractFeatures(payment, history);
    applyPolicy(scorePayment(features), features, context);
    if (withShadow) challenger.score(payment, history, context);
    times.push(performance.now() - begin);
  }
  times.sort((a, b) => a - b);
  const q = p => Number(times[Math.floor(p * (n - 1))].toFixed(3));
  return { p50_ms: q(.5), p95_ms: q(.95), p99_ms: q(.99) };
}
measure(true, 300);                                   // warm-up
console.log(JSON.stringify({ model_and_policy: measure(false), with_phase11_shadow: measure(true) }));
