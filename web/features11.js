// Phase 11 challenger features (research only; never used for live decisions).
//
// The 22 frozen-model features plus wallet signals the frozen model never received. Every value
// is computed from information available at decision time: the payment, earlier history of the
// same wallet, its balance before the payment, the recipient account's age, and authentication
// telemetry recorded by the wallet. Missing telemetry is explicit (-1 plus an availability flag),
// never imputed as "safe". The same function produces training data and shadow scores.
import { extractFeatures } from './risk.js';

export const FEATURES_11 = [
  'amount', 'hour', 'is_late_night', 'time_since_prev_txn_min', 'txns_last_10min', 'txns_last_1h', 'txns_last_24h',
  'user_avg_amount', 'amount_over_user_avg', 'amount_zscore', 'is_new_device', 'is_new_recipient', 'is_recent_recipient',
  'log_amount', 'balance_share', 'log_balance', 'trusted_payments', 'cold_start', 'max_ratio', 'recipient_mature',
  'recipient_prior_payments', 'minutes_since_first_to_recipient', 'recipient_age_days', 'recipient_age_known',
  'device_known_days', 'dormancy_days', 'new_recipients_1h', 'new_recipient_exposure_1h_share', 'auth_telemetry',
  'failed_before_session', 'credential_reset_hours', 'session_age_minutes',
];
const DAY = 86_400_000, HOUR = 3_600_000, MINUTE = 60_000;
const cap = (value, limit) => Math.min(value, limit);

export function challengerFeatures(payment, history, context) {
  const base = extractFeatures(payment, history);
  const { at, cents, recipient, device } = payment;
  const { balance, recipientAge, auth } = context;
  const trusted = history.filter(row => row.learn);
  const toRecipient = trusted.filter(row => recipient && row.recipient === recipient);
  const anyToRecipient = history.filter(row => recipient && row.recipient === recipient);
  const deviceRows = trusted.filter(row => row.device === device);
  const lastTrusted = trusted.at(-1);
  const hour = history.filter(row => at - row.at <= HOUR && row.recipient);
  const known = new Set(trusted.filter(row => at - row.at > HOUR).map(row => row.recipient));
  const fresh = new Set(hour.map(row => row.recipient).filter(key => !known.has(key)));
  if (recipient && !known.has(recipient)) fresh.add(recipient);
  const exposure = cents + hour.filter(row => fresh.has(row.recipient)).reduce((sum, row) => sum + row.cents, 0);
  const telemetry = auth && (auth.failedBeforeSession != null || auth.sessionAgeMinutes != null);
  const largest = trusted.reduce((max, row) => Math.max(max, row.cents), 0);
  return {
    amount: base.amount, hour: base.hour, is_late_night: base.is_late_night, time_since_prev_txn_min: base.time_since_prev_txn_min,
    txns_last_10min: base.txns_last_10min, txns_last_1h: base.txns_last_1h, txns_last_24h: base.txns_last_24h,
    user_avg_amount: base.user_avg_amount, amount_over_user_avg: base.amount_over_user_avg, amount_zscore: base.amount_zscore,
    is_new_device: base.is_new_device, is_new_recipient: base.is_new_recipient, is_recent_recipient: base.is_recent_recipient,
    log_amount: Math.log10(cents / 100 + 1),
    balance_share: balance > 0 ? cap(cents / balance, 5) : 5,
    log_balance: Math.log10(Math.max(balance, 0) / 100 + 1),
    trusted_payments: cap(trusted.length, 200),
    cold_start: Number(trusted.length < 3),
    max_ratio: largest ? cap(cents / largest, 100) : -1,
    recipient_mature: Number(toRecipient.some(row => at - row.at >= DAY)),
    recipient_prior_payments: cap(toRecipient.length, 50),
    minutes_since_first_to_recipient: anyToRecipient.length ? cap((at - anyToRecipient[0].at) / MINUTE, 43_200) : -1,
    recipient_age_days: recipientAge == null ? -1 : cap(recipientAge, 3650),
    recipient_age_known: Number(recipientAge != null),
    device_known_days: deviceRows.length ? cap((at - deviceRows[0].at) / DAY, 3650) : -1,
    dormancy_days: lastTrusted ? cap((at - lastTrusted.at) / DAY, 365) : -1,
    new_recipients_1h: cap(fresh.size, 20),
    new_recipient_exposure_1h_share: balance > 0 ? cap(exposure / balance, 5) : 5,
    auth_telemetry: Number(Boolean(telemetry)),
    failed_before_session: telemetry ? cap(auth.failedBeforeSession ?? 0, 20) : -1,
    credential_reset_hours: telemetry ? (auth.credentialChangeHours == null ? 720 : cap(auth.credentialChangeHours, 720)) : -1,
    session_age_minutes: telemetry && auth.sessionAgeMinutes != null ? cap(auth.sessionAgeMinutes, 1440) : -1,
  };
}

export const vectorize11 = features => FEATURES_11.map(key => features[key]);
