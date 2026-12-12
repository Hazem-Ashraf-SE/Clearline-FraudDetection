// Synthetic environment B: separate PRNG, renewal timing and skewed amounts. Evaluation-only.
// Shared frozen feature extraction is intentional; no development generator is imported.
export function independentCases(seed, groups) {
  let s = BigInt(seed) + 1n;
  const uniform = () => { s = s * 48271n % 2147483647n; return Number(s) / 2147483647; };
  const pick = values => values[Math.floor(uniform() * values.length)];
  const rows = [];
  for (let i = 0; i < groups; i++) {
    const group = `B-final-${i}`, at = Date.UTC(2027, 3, 1) + i * 7200000;
    const typical = Math.round(1000 + 80000 * uniform() ** 2);
    const phone = `${group}-phone`, payees = [0, 1, 2].map(k => `${group}-r${k}`);
    const openingBalance = typical * (75 + Math.round(uniform() * 35));
    let remaining = openingBalance, clock = at - 100 * 86400000;
    const history = Array.from({ length: 40 }, (_, k) => {
      clock += Math.round((.2 + uniform() * 2) * 86400000);
      const cents = Math.max(100, Math.round(typical * (.3 + 2 * uniform() ** 2))); remaining -= cents;
      return { at: clock, observedAt: clock, cents, device: phone, recipient: payees[k % 3], learn: 1,
        channel: 'TRANSFER', country: null, ip: null };
    });
    const recipientAge = pick([2, 45, 365, 1800, 3000]);
    const template = { history, balance: remaining, openingBalance, resetCoverage: true, historyComplete: true,
      auth: { failedBeforeSession: 0, credentialChangeHours: null, sessionAgeMinutes: 15 + uniform() * 500 },
      payment: { at, cents: typical, recipient: `${group}-fresh`, recipientAge, device: phone, verified: true, channel: 'TRANSFER', country: null, ip: null } };
    function emit(scenario, label, patch = {}) {
      const row = { ...structuredClone(template), ...structuredClone(patch), payment: { ...template.payment, ...patch.payment } };
      if (i % 7 === 0) { row.auth = { sessionAgeMinutes: 10 }; row.resetCoverage = false; }
      if (i % 11 === 0) row.payment.device = null;
      if (i % 5 === 0) row.payment.recipientAge = null;
      row.payment.cents = Math.max(100, Math.min(Math.round(row.payment.cents), row.balance));
      rows.push({ ...row, group, recipientGroup: row.payment.recipient, caseId: `${group}-${scenario}`, environment: 'B_renewal',
        split: 'independent_final', scenario, label, synthetic: true });
    }
    emit('L_ordinary', 0); emit('F_social_engineering', 1);
    emit('L_known_normal', 0, { payment: { recipient: payees[0] } });
    emit('F_familiar_compromise', 1, { payment: { recipient: payees[0] } });
    emit('L_small_aged_recipient', 0, { payment: { cents: typical * 1.3, recipientAge: 1800 } });
    emit('F_small_aged_mule', 1, { payment: { cents: typical * 1.3, recipientAge: 1800 } });
    const big = { cents: Math.min(remaining * .6, typical * 10) };
    emit('L_spending_change', 0, { payment: big }); emit('F_large_same_context', 1, { payment: big });
    const reset = { failedBeforeSession: 1, credentialChangeHours: .5, sessionAgeMinutes: 4 };
    emit('L_recovery', 0, { auth: reset, payment: { cents: typical * 2.5, device: `${group}-replacement` } });
    emit('F_reset_takeover', 1, { auth: reset, payment: { cents: typical * 2.5, device: `${group}-replacement` } });
    emit('F_corroborated_drain', 1, { auth: { failedBeforeSession: 5, credentialChangeHours: 1, sessionAgeMinutes: 2 },
      payment: { cents: remaining * .9, device: `${group}-replacement`, verified: false } });
    emit('L_device_upgrade', 0, { payment: { cents: typical * .7, device: `${group}-replacement` } });
    emit('L_full_balance_family', 0, { payment: { recipient: payees[0], cents: remaining * .9 } });
    emit('F_familiar_drain', 1, { payment: { recipient: payees[0], cents: remaining * .9 } });
    // New final-only timing and deception profiles; no new independent verification is invented.
    emit('F_unseen_low_and_slow', 1, { payment: { cents: typical * .6, recipient: payees[1] } });
    emit('L_unseen_holiday_purchase', 0, { payment: { cents: typical * 4.2 } });
  }
  return rows;
}
