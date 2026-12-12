// Phase 11 synthetic wallet simulator (SIMULATION EVIDENCE ONLY; labels are generator assumptions).
//
// Each case reproduces what `ledger.authorize` sees: earlier history of the wallet, its balance,
// the payment, the recipient account's age and authentication telemetry. Fraud and legitimate
// cases share the same time-of-day, date, session-age and background login-failure/reset
// distributions (no generator shortcut). Recipient ages overlap: 30% of mule accounts are older
// rented or compromised accounts and 15% of legitimate new payees opened their wallet recently.
// Several legitimate types are deliberate look-alikes of fraud (dev v2; dev v1 was superseded
// because recipient age and session length were disjoint between classes). Typologies in FINAL_ONLY never appear in
// development or validation data. `variant: 'shifted'` changes amount scales, history lengths and
// telemetry rates for a distribution-shift test; `variant: 'aged_mules'` removes the young-recipient
// signal from every fraud case (an attacker using aged mule accounts).

const DAY = 86_400_000, HOUR = 3_600_000, MINUTE = 60_000;

export function rng(seed) {
  let a = seed >>> 0;
  return () => { a = (a + 0x6D2B79F5) >>> 0; let t = a; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
}

export function makeSimulator(seed, variant = 'base') {
  const random = rng(seed);
  const shifted = variant === 'shifted';
  const uniform = (low, high) => low + (high - low) * random();
  const int = (low, high) => Math.floor(uniform(low, high + 1));
  const pick = values => values[Math.floor(random() * values.length)];
  const cents = dollars => Math.max(1, Math.round(dollars * 100));
  const chance = p => random() < p;

  function customer() {
    const profile = pick(['student', 'salaried', 'family', 'business', 'saver']);
    const scale = { student: [8, 60], salaried: [30, 250], family: [40, 400], business: [80, 900], saver: [20, 150] }[profile];
    const average = uniform(...scale) * (shifted ? uniform(.5, 3) : 1);
    const n = shifted ? int(3, 90) : int(5, 45);
    const recipients = Array.from({ length: int(2, 7) }, (_, i) => `known${i}`);
    return { profile, average, n, recipients, device: 'device-1' };
  }

  function timeOfDay(base) {
    const date = new Date(base);
    date.setUTCHours(int(4, 21), int(0, 59));     // 06:00-23:59 Cairo for every class
    return date.getTime();
  }

  function history(person, end, { dormantDays = 0 } = {}) {
    const rows = [];
    let at = end - dormantDays * DAY - person.n * uniform(1.5, 4) * DAY;
    for (let i = 0; i < person.n; i++) {
      at += uniform(.3, 6) * DAY;
      if (at >= end - dormantDays * DAY - HOUR) break;
      rows.push({ at, cents: cents(person.average * Math.exp(uniform(-.5, .5))), channel: 'TRANSFER', device: person.device,
        country: null, ip: '10.0.0.1', recipient: pick(person.recipients), learn: 1 });
    }
    return rows;
  }

  function auth({ failed = [0, 0], failedChance = .08, resetHours = null, resetChance = .02 } = {}) {
    const typo = chance(shifted ? failedChance * 2 : failedChance);
    return {
      failedBeforeSession: failed[1] ? int(...failed) : typo ? int(1, 4) : 0,
      credentialChangeHours: resetHours ? uniform(...resetHours) : chance(resetChance) ? uniform(1, 600) : null,
      sessionAgeMinutes: uniform(.5, 180),
    };
  }

  // One payment for a customer, after an optional history and pre-payment sequence.
  // variant 'aged_mules' (adversarial final test): every mule is an older rented or compromised account.
  const ages = { mule: () => (variant === 'aged_mules' ? uniform(30, 2000) : chance(.7) ? uniform(0, 30) : uniform(30, 2000)),
    payee: () => (chance(.15) ? uniform(0, 30) : uniform(30, 3000)) };
  const ageOf = spec => Math.floor(typeof spec === 'string' ? ages[spec]() : uniform(...spec));

  function build({ fresh = false, dormantDays = 0, amount, share, known = false, recipientAge = [30, 3000], newDevice = false,
    authOptions = {}, before = [], balance }) {
    const person = customer();
    const end = Date.UTC(2026, int(0, 10), int(1, 26));
    const at = timeOfDay(end + uniform(.2, 2.5) * DAY + dormantDays * DAY);
    const rows = fresh ? [] : history(person, end, { dormantDays: 0 });
    for (const step of before) rows.push({ ...step(person, at), channel: 'TRANSFER', country: null, ip: '10.0.0.1', learn: 1 });
    rows.sort((a, b) => a.at - b.at);
    const wallet = balance ?? cents(person.average * uniform(3, 25) + (fresh ? uniform(50, 3000) : 0));
    const value = share ? wallet * uniform(...share) : cents(typeof amount === 'function' ? amount(person) : amount);
    const payment = { at, cents: Math.max(100, Math.min(Math.round(value), wallet)), channel: 'TRANSFER', country: null, ip: '10.0.0.1',
      device: newDevice ? 'device-2' : person.device, verified: true,
      recipient: known ? pick(person.recipients) : 'new-recipient', recipientAge: ageOf(recipientAge) };
    return { history: rows, balance: wallet, payment, auth: auth(authOptions), profile: person.profile };
  }

  const probe = (person, at) => ({ at: at - uniform(2, 20) * MINUTE, cents: cents(uniform(1, 5)), device: person.device, recipient: 'new-recipient' });
  const otherNew = count => Array.from({ length: count }, (_, i) => (person, at) =>
    ({ at: at - (i + 1) * uniform(4, 15) * MINUTE, cents: cents(person.average * uniform(.4, 1.5)), device: person.device, recipient: `fresh${i}` }));
  const smallNew = count => Array.from({ length: count }, (_, i) => (person, at) =>
    ({ at: at - (i + 1) * uniform(3, 12) * MINUTE, cents: cents(uniform(5, 40)), device: person.device, recipient: `friend${i}` }));
  const drainSteps = count => Array.from({ length: count }, (_, i) => (person, at) =>
    ({ at: at - (i + 1) * uniform(20, 60) * MINUTE, cents: cents(person.average * uniform(2, 5)), device: person.device, recipient: 'new-recipient' }));

  const legit = {
    L_NEW_WALLET_SMALL: () => build({ fresh: true, amount: () => uniform(5, 150), recipientAge: 'payee' }),
    L_NEW_WALLET_RENT: () => build({ fresh: true, amount: () => uniform(250, 1500), recipientAge: 'payee',
      balance: cents(uniform(1700, 6000)) }),
    L_KNOWN_NORMAL: () => build({ known: true, amount: p => p.average * uniform(.4, 2) }),
    L_NEW_PAYEE_NORMAL: () => build({ amount: p => p.average * uniform(.4, 2), recipientAge: 'payee' }),
    L_BIG_PURCHASE: () => build({ amount: p => Math.max(200, p.average * uniform(5, 15)), recipientAge: 'payee' }),
    L_DEVICE_UPGRADE: () => build({ newDevice: true, known: chance(.5), amount: p => p.average * uniform(.4, 2) }),
    L_DEVICE_UPGRADE_BIGGER: () => build({ newDevice: true, amount: p => p.average * uniform(3, 6), recipientAge: 'payee' }),
    L_DORMANT_RETURN: () => build({ dormantDays: uniform(90, 300), known: true, amount: p => p.average * uniform(.5, 2) }),
    L_FAMILY_FULL_BALANCE: () => build({ known: true, share: [.85, 1] }),
    L_SAVINGS_MOVE: () => build({ known: true, share: [.5, .95] }),
    L_SPLIT_BILL: () => build({ amount: () => uniform(5, 40), before: smallNew(2), recipientAge: 'payee' }),
    L_PAY_SUPPLIERS: () => build({ amount: p => p.average * uniform(.5, 1.5), before: otherNew(int(2, 3)), recipientAge: 'payee' }),
    L_PASSWORD_RESET_NORMAL: () => build({ known: chance(.5), amount: p => p.average * uniform(.4, 2), authOptions: { resetHours: [.2, 20] } }),
    L_TYPO_LOGINS_NORMAL: () => build({ known: chance(.5), amount: p => p.average * uniform(.4, 2), authOptions: { failed: [3, 5] } }),
  };
  const fraud = {
    F_DOMESTIC_ATO_DRAIN: () => build({ newDevice: true, share: [.75, 1], recipientAge: 'mule' }),
    F_STOLEN_PHONE_DRAIN: () => build({ share: [.75, 1], recipientAge: 'mule' }),
    F_FAILED_LOGINS_ATO: () => build({ newDevice: true, amount: p => Math.max(50, p.average * uniform(2, 8)), recipientAge: 'mule',
      authOptions: { failed: [3, 9] } }),
    F_RESET_ATO: () => build({ newDevice: chance(.5), amount: p => Math.max(50, p.average * uniform(1.5, 6)), recipientAge: 'mule',
      authOptions: { resetHours: [.1, 10] } }),
    F_MULE_FANOUT: () => build({ amount: p => p.average * uniform(.8, 2.5), before: otherNew(int(2, 4)), recipientAge: 'mule' }),
    F_PROBE_THEN_LARGE: () => build({ amount: p => Math.max(250, p.average * uniform(4, 12)), before: [probe], recipientAge: 'mule' }),
    F_LONG_HISTORY_SPIKE: () => build({ amount: p => Math.max(200, p.average * uniform(5, 20)), recipientAge: 'mule' }),
    F_NEW_ACCOUNT_CASHOUT: () => build({ fresh: true, share: [.85, 1], recipientAge: 'mule' }),
    F_DORMANT_TAKEOVER: () => build({ dormantDays: uniform(90, 300), newDevice: true, share: [.6, 1], recipientAge: 'mule' }),
    F_ATO_PARTIAL_DRAIN: () => build({ newDevice: true, amount: p => p.average * uniform(2, 4), recipientAge: 'mule' }),
  };
  const finalOnly = {
    F_SLOW_SPLIT_DRAIN: () => build({ amount: p => p.average * uniform(2, 5), before: drainSteps(int(2, 3)), recipientAge: 'mule' }),
    F_SAME_DEVICE_STEADY_THEFT: () => build({ amount: p => p.average * uniform(1.5, 3), recipientAge: 'mule' }),
    L_LOAN_REPAYMENT: () => build({ share: [.3, .6], recipientAge: 'payee' }),
    L_HOLIDAY_SPENDING: () => build({ amount: p => p.average * uniform(2, 5), before: otherNew(int(1, 2)), recipientAge: 'payee' }),
  };
  return { legit, fraud, finalOnly };
}

export const FINAL_ONLY = ['F_SLOW_SPLIT_DRAIN', 'F_SAME_DEVICE_STEADY_THEFT', 'L_LOAN_REPAYMENT', 'L_HOLIDAY_SPENDING'];
