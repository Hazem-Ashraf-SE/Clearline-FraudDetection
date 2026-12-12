// Independent synthetic challenges: no imports from the development simulator.
import { challengerFeatures, vectorize11 } from './features11.js';
import { extractFeatures, scorePayment } from './risk.js';
import { applyPolicy } from './policy.js';
import { loadChallenger } from './challenger.js';
import { w1Candidate } from './policy-candidate.js';

export function auditCases(seed = 211121, n = 250) {
  let state = seed >>> 0;
  const random = () => { state ^= state << 13; state ^= state >>> 17; state ^= state << 5; return (state >>> 0) / 4294967296; };
  const integer = (lo, hi) => Math.floor(lo + random() * (hi - lo + 1));
  const cases = [];
  for (let i = 0; i < n; i++) {
    const at = Date.UTC(2027, 0, 1) + i * 3_600_000;
    const usual = integer(3000, 50000);
    const history = Array.from({ length: integer(8, 45) }, (_, k) => ({ at: at - (60 - k) * 86_400_000,
      cents: Math.round(usual * (.5 + random())), device: 'known-device', recipient: `known-${k % 3}`, channel: 'TRANSFER',
      country: null, ip: '192.0.2.1', learn: 1 }));
    const balance = usual * integer(10, 35);
    const base = { history, balance, payment: { at, cents: usual, device: 'known-device', recipient: 'fresh-payee',
      recipientAge: integer(180, 2000), channel: 'TRANSFER', verified: true, country: null, ip: '192.0.2.1' },
      auth: { failedBeforeSession: 0, credentialChangeHours: null, sessionAgeMinutes: integer(1, 120) } };
    const add = (scenario, label, change = {}) => {
      const row = structuredClone(base);
      Object.assign(row, change); row.payment = { ...base.payment, ...change.payment };
      cases.push({ ...row, scenario, label, caseId: `${i}-${scenario}` });
    };
    add('ordinary_new_payee', 0);
    add('unseen_social_engineering_normal_payment', 1); // Identical to an ordinary payment: intent is unobserved.
    add('salary_change_large_legitimate', 0, { payment: { cents: Math.min(balance, usual * 8) } });
    add('aged_mule_large_theft', 1, { payment: { cents: Math.min(balance, usual * 8) } });
    add('young_legitimate_payee', 0, { payment: { recipientAge: integer(0, 6) } });
    add('aged_mule_small_theft', 1, { payment: { cents: Math.round(usual * 1.2) } });
    const reset = { failedBeforeSession: integer(0, 4), credentialChangeHours: 2, sessionAgeMinutes: 5 };
    const resetPayment = { cents: usual * 2, device: 'new-device' };
    add('reset_legitimate_recovery', 0, { auth: reset, payment: resetPayment });
    add('reset_takeover_aged_mule', 1, { auth: reset, payment: resetPayment });
    add('new_wallet_rent', 0, { history: [], balance: 500000, payment: { cents: integer(30000, 150000) } });
    add('new_wallet_cashout', 1, { history: [], balance: 100000, payment: { cents: 90000, recipientAge: 2, device: 'new-device' } });
    add('known_recipient_compromised_account', 1, { payment: { recipient: 'known-0', cents: usual } });
    add('known_recipient_ordinary', 0, { payment: { recipient: 'known-0', cents: usual } });
    add('young_mule_drain', 1, { payment: { cents: Math.round(balance * .9), recipientAge: 2, device: 'new-device' } });
    add('missing_auth_takeover', 1, { auth: {}, payment: { cents: usual * 2, device: undefined } });
  }
  return cases;
}

export function scoreCase(row, challenger = loadChallenger()) {
  const { payment, history, auth, balance } = row;
  const context = { cents: payment.cents, balance, recipient: payment.recipient, recipientAge: payment.recipientAge,
    history, at: payment.at, auth };
  const features = extractFeatures(payment, history);
  const model = scorePayment(features), live = applyPolicy(model, features, context);
  const result = challenger.score(payment, history, context);
  return { scenario: row.scenario, caseId: row.caseId, label: row.label, cents: payment.cents,
    x: vectorize11(challengerFeatures(payment, history, context)), probability: result.probability,
    prod: model.decision, v2: live.decision, v2_rules: live.policy.rules,
    w1Disabled: w1Candidate(model, live, features, context, 'disabled').decision,
    w1Selective: w1Candidate(model, live, features, context, 'selective').decision,
    challenger: model.decision === 'BLOCK' || model.decision === 'FLAG' ? model.decision : result.recommendation };
}

if (process.argv[1]?.endsWith('audit11-data.mjs')) {
  const model = loadChallenger();
  for (const row of auditCases()) process.stdout.write(`${JSON.stringify(scoreCase(row, model))}\n`);
}
