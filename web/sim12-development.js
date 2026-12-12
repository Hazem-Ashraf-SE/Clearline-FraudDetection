// Synthetic environment A: prospective account arithmetic, shared context, counterfactual intent.
export function developmentCases(seed, split, groups) {
  let state = seed >>> 0;
  const random = () => { state = (Math.imul(1664525, state) + 1013904223) >>> 0; return state / 4294967296; };
  const between = (a, b) => a + (b - a) * random();
  const cases = [];
  const start = { train: Date.UTC(2025, 0, 1), selection: Date.UTC(2025, 8, 1), calibration: Date.UTC(2026, 4, 1), final: Date.UTC(2027, 0, 1) }[split];
  if (!start) throw new Error('Unknown development partition');
  for (let g = 0; g < groups; g++) {
    const group = `A-${split}-${g}`, variable = g % 2 === 1;
    const at = start + g * 1800000, usual = Math.round(Math.exp(between(Math.log(1500), Math.log(70000))));
    const device = `${group}-device`, recipients = [0, 1, 2, 3].map(k => `${group}-payee-${k}`);
    const openingBalance = Math.round(usual * between(55, 90));
    let balance = openingBalance;
    const history = Array.from({ length: 24 }, (_, i) => {
      const cents = Math.max(100, Math.round(usual * between(variable ? .2 : .7, variable ? 2.2 : 1.3)));
      balance -= cents;
      return { at: at - (25 - i) * 86400000, observedAt: at - (25 - i) * 86400000, cents, device,
        recipient: recipients[i % 4], learn: 1, channel: 'TRANSFER', country: null, ip: null };
    });
    const age = random() < .25 ? Math.floor(between(0, 20)) : Math.floor(between(30, 2500));
    const auth = { failedBeforeSession: random() < .1 ? 3 : 0, credentialChangeHours: null, sessionAgeMinutes: between(1, 180) };
    const base = { history, balance, openingBalance, auth, resetCoverage: true, historyComplete: true,
      payment: { at, cents: usual, recipient: `${group}-new`, recipientAge: age, device, channel: 'TRANSFER', country: null, ip: null, verified: true } };
    function add(scenario, label, changes = {}) {
      const row = { ...structuredClone(base), ...structuredClone(changes) };
      row.payment = { ...base.payment, ...changes.payment };
      // Missingness is sampled from group context, shared across labels, not generated as fraud.
      if (g % 17 === 0) { row.auth = {}; row.resetCoverage = false; }
      if (g % 23 === 0) row.payment.device = null;
      if (g % 19 === 0) row.payment.recipientAge = null;
      row.payment.cents = Math.max(100, Math.min(Math.round(row.payment.cents), row.balance));
      cases.push({ ...row, group, caseId: `${group}-${scenario}`, recipientGroup: row.payment.recipient,
        environment: variable ? 'A_variable' : 'A_steady', split, scenario, label, synthetic: true });
    }
    add('L_ordinary', 0); add('F_social_engineering', 1);
    add('L_known_normal', 0, { payment: { recipient: recipients[0] } });
    add('F_familiar_compromise', 1, { payment: { recipient: recipients[0] } });
    add('L_small_aged_recipient', 0, { payment: { cents: usual * 1.2, recipientAge: 1500 } });
    add('F_small_aged_mule', 1, { payment: { cents: usual * 1.2, recipientAge: 1500 } });
    const larger = { cents: Math.min(balance * .5, usual * 7), recipientAge: age };
    add('L_spending_change', 0, { payment: larger }); add('F_large_same_context', 1, { payment: larger });
    const recovery = { failedBeforeSession: 2, credentialChangeHours: 2, sessionAgeMinutes: 8 };
    add('L_recovery', 0, { auth: recovery, payment: { cents: usual * 2, device: `${group}-new-device` } });
    add('F_reset_takeover', 1, { auth: recovery, payment: { cents: usual * 2, device: `${group}-new-device` } });
    add('L_new_wallet_rent', 0, { history: [], openingBalance: balance, payment: { cents: Math.min(balance * .25, 90000) } });
    add('F_new_wallet_cashout', 1, { history: [], openingBalance: balance, payment: { cents: balance * .9, device: `${group}-new-device` } });
    add('L_device_upgrade', 0, { payment: { cents: usual * .8, device: `${group}-new-device` } });
    add('F_corroborated_drain', 1, { auth: { failedBeforeSession: 6, credentialChangeHours: 1, sessionAgeMinutes: 3 },
      payment: { cents: balance * .85, device: `${group}-new-device`, verified: false } });
    const probe = { at: at - 300000, observedAt: at - 300000, cents: 100, device: `${group}-new-device`, recipient: `${group}-new`,
      channel: 'TRANSFER', country: null, ip: null, learn: 0 };
    add('F_untrusted_probe', 1, { history: [...history, probe], balance: balance - 100,
      payment: { cents: balance * .7, device: `${group}-new-device` } });
    add('L_probe_then_purchase', 0, { history: [...history, probe], balance: balance - 100, payment: { cents: usual * 1.8 } });
    add('L_full_balance_family', 0, { payment: { recipient: recipients[0], cents: balance * .9 } });
    add('F_familiar_drain', 1, { payment: { recipient: recipients[0], cents: balance * .9 } });
  }
  return cases;
}
