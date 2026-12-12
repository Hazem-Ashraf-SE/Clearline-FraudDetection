// Wallet transfer policies, applied after the frozen model (decisions D-022, D-023).
//
// The frozen model was trained on synthetic data in which account takeover always came from a
// new country. In this wallet the sign-in country is not observed, so the model alone scores a
// $5,000 transfer from a new device to a two-day-old account at about 0.38, below the 0.455 block
// line, and a first transfer has no baseline (its amount is its own average). These rules add
// new-recipient controls. They never lower the model's decision and never change its score.
//
// All limits are PROVISIONAL design choices. They were not fitted to labels, are not banking
// standards, and must be recalibrated on real outcomes. Amounts are USD cents (the only currency).
//
// wallet-policy-2 (default) differs from wallet-policy-1:
// * a policy rule can only HOLD a payment for review; only the model or a locked session blocks;
// * W2 (balance drain) needs a positive balance that covers the transfer;
// * W6 uses failed sign-in attempts before the session, W7 a recent password change;
// * a recipient counts as known only after an approved payment to them at least 24 hours old,
//   so a $1 probe cannot turn a mule account into a "known" recipient minutes before the theft.
// Select with CLEARLINE_POLICY=wallet-policy-1 to roll back.

export const POLICY_VERSION = 'wallet-policy-2';
export const POLICIES = ['wallet-policy-1', 'wallet-policy-2'];
export const LIMITS = {
  newWalletPayments: 3,        // fewer trusted payments than this = no reliable baseline
  newWalletCents: 25_000,      // $250 to a new recipient from a wallet without a baseline
  drainShare: .8,              // share of the available balance sent to a new recipient
  drainCents: 20_000,          // ... when the transfer is at least $200
  spikeRatio: 5,               // multiple of the wallet's usual amount
  spikeCents: 20_000,
  deviceRatio: 3,              // new device sending this multiple of the usual amount ...
  deviceCents: 10_000,         // ... of at least $100
  youngRecipientDays: 7,
  fanoutRecipients: 3,         // distinct new recipients within 60 minutes, current one included ...
  fanoutCents: 15_000,         // ... v2: with at least $150 sent to them in that hour (split bills stay small)
  failedSignins: 3,            // failed sign-ins in the hour before this session started
  credentialHours: 24,         // password set or reset this recently
  authCents: 5_000,            // W6/W7 apply from $50
  recipientMaturityHours: 24,  // v2: an approved payment must be this old before the recipient is trusted
};
const RANK = { ALLOW: 0, FLAG: 1, BLOCK: 2 };
export const MESSAGES = {
  W1_new_wallet_limit: 'This wallet has little payment history, and the amount is above the new-wallet limit for a new recipient.',
  W2_balance_drain: 'Most of the available balance is going to a recipient this wallet has never paid.',
  W3_amount_spike: 'The amount is far above what this wallet usually sends, to a new recipient.',
  W3B_spike_new_device_or_young_recipient: 'A large unusual transfer to a new recipient from a new device or to a recently opened account.',
  W4_new_device_large: 'A new device is sending an unusually large amount to a new recipient.',
  W5_new_recipient_fanout: 'Several new recipients were paid within an hour.',
  W6_failed_signins_before_session: 'Several sign-in attempts failed shortly before this session started.',
  W7_recent_credential_change: 'The password was set or changed recently, and this is a new recipient.',
};

function rulesFor(version, features, context) {
  const { cents, balance, recipientAge, history = [], at, recipient, auth = {} } = context;
  const trusted = history.filter(row => row.learn);
  const ratio = features.amount_over_user_avg;
  const young = recipientAge != null && recipientAge <= LIMITS.youngRecipientDays;
  const v2 = version === 'wallet-policy-2';
  const strong = v2 ? 'FLAG' : 'BLOCK';
  const hits = [];
  if (trusted.length < LIMITS.newWalletPayments && cents > LIMITS.newWalletCents) hits.push(['W1_new_wallet_limit', 'FLAG']);
  const drain = v2 ? balance > 0 && cents <= balance : balance != null;
  if (drain && cents >= LIMITS.drainCents && cents >= LIMITS.drainShare * balance) hits.push(['W2_balance_drain', 'FLAG']);
  if (trusted.length >= LIMITS.newWalletPayments && ratio >= LIMITS.spikeRatio && cents >= LIMITS.spikeCents) {
    hits.push(features.is_new_device || young ? ['W3B_spike_new_device_or_young_recipient', strong] : ['W3_amount_spike', 'FLAG']);
  }
  if (features.is_new_device && ratio >= LIMITS.deviceRatio && cents >= LIMITS.deviceCents) hits.push(['W4_new_device_large', 'FLAG']);
  const hour = history.filter(row => at - row.at <= 3_600_000 && row.recipient);
  const known = new Set(trusted.filter(row => at - row.at > 3_600_000).map(row => row.recipient));
  const fresh = new Set(hour.map(row => row.recipient).filter(key => !known.has(key)));
  fresh.add(recipient);
  const exposure = cents + hour.filter(row => fresh.has(row.recipient)).reduce((sum, row) => sum + row.cents, 0);
  if (fresh.size >= LIMITS.fanoutRecipients && (!v2 || exposure >= LIMITS.fanoutCents)) hits.push(['W5_new_recipient_fanout', 'FLAG']);
  if (v2 && cents >= LIMITS.authCents) {
    if (auth.failedBeforeSession >= LIMITS.failedSignins) hits.push(['W6_failed_signins_before_session', 'FLAG']);
    if (auth.credentialChangeHours != null && auth.credentialChangeHours <= LIMITS.credentialHours) {
      hits.push(['W7_recent_credential_change', 'FLAG']);
    }
  }
  return hits;
}

function newRecipient(version, features, { recipient, history = [], at }) {
  if (version === 'wallet-policy-1') return Boolean(features.is_new_recipient);
  const mature = LIMITS.recipientMaturityHours * 3_600_000;
  return !history.some(row => row.learn && row.recipient === recipient && at - row.at >= mature);
}

export function applyPolicy(model, features, context, version = POLICY_VERSION) {
  if (!POLICIES.includes(version)) throw new Error(`Unknown wallet policy ${version}`);
  const base = { ...model, modelDecision: model.decision };
  if (!context.recipient || !newRecipient(version, features, context) || model.decision === 'BLOCK') {
    return { ...base, policy: { version, rules: [], raised: false } };
  }
  const hits = rulesFor(version, features, context);
  const action = hits.reduce((worst, [, to]) => RANK[to] > RANK[worst] ? to : worst, 'ALLOW');
  const decision = RANK[action] > RANK[model.decision] ? action : model.decision;
  return { ...base, decision, reasons: [...hits.map(([rule]) => MESSAGES[rule]), ...model.reasons],
    policy: { version, rules: hits.map(([rule]) => rule), raised: decision !== model.decision } };
}
