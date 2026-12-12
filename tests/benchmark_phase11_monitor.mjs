// Synthetic CPU microbenchmark; excludes HTTP, database contention and queueing.
import { loadChallenger } from '../web/challenger.js';
import { extractFeatures, scorePayment, modelInfo } from '../web/risk.js';
import { applyPolicy } from '../web/policy.js';
import { observeShadow } from '../web/shadow-monitor.js';
const at = Date.UTC(2026, 10, 21, 12);
const history = Array.from({ length: 40 }, (_, i) => ({ at: at - (41 - i) * 86400000, cents: 5000 + i * 37,
  channel: 'TRANSFER', device: 'fixture-known', recipient: `fixture-payee-${i % 5}`, learn: 1, country: null, ip: null }));
const payment = { at, cents: 90000, channel: 'TRANSFER', device: 'fixture-new', recipient: 'fixture-new-payee', verified: true, country: null, ip: null };
const context = { at, cents: payment.cents, balance: 120000, recipient: payment.recipient, recipientAge: 3, history,
  auth: { failedBeforeSession: 0, credentialChangeHours: null, sessionAgeMinutes: 12 } };
const challenger = loadChallenger();
function measure(shadow, n) {
  const times = [];
  for (let i = 0; i < n; i++) {
    const start = performance.now();
    const features = extractFeatures(payment, history);
    const risk = { ...applyPolicy(scorePayment(features), features, context), model: modelInfo.version };
    risk.inferenceMs = performance.now() - start;
    if (shadow) observeShadow(challenger, payment, history, context, risk, features, 'disabled');
    times.push(performance.now() - start);
  }
  times.sort((a, b) => a - b);
  return Object.fromEntries([.5, .95, .99].map(q => [`p${Math.round(q * 100)}_ms`, times[Math.ceil(q * n) - 1]]));
}
measure(true, 500);
console.log(JSON.stringify({ node: process.versions.node, n: 3000, fixture_history: 40, live: measure(false, 3000),
  live_plus_monitor: measure(true, 3000), scope: 'synthetic CPU only, no network or database; not an operational SLA' }, null, 2));
