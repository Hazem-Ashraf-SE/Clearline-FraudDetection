// Offline research adapter. No serving import. Unknown measurements stay unknown.
import { challengerFeatures, FEATURES_11, vectorize11 } from './features11.js';
export const FEATURES_12 = [...FEATURES_11, 'device_observed', 'failed_observed', 'reset_observed', 'session_observed',
  'untrusted_attempts_1h', 'history_coverage_known'];
export function features12(payment, history, context) {
  const past = history.filter(row => row.at < payment.at && (row.observedAt ?? row.at) < payment.at).sort((a, b) => a.at - b.at);
  const f = challengerFeatures(payment, past, context);
  const auth = context.auth ?? {};
  const device = Boolean(payment.device), failed = Number.isFinite(auth.failedBeforeSession);
  const reset = Number.isFinite(auth.credentialChangeHours) && auth.credentialChangeHours >= 0 || context.resetCoverage === true;
  const session = Number.isFinite(auth.sessionAgeMinutes);
  if (!device) { f.is_new_device = -1; f.device_known_days = -1; }
  f.failed_before_session = failed ? Math.min(20, auth.failedBeforeSession) : -1;
  f.credential_reset_hours = reset ? Math.min(720, auth.credentialChangeHours ?? 720) : -1;
  f.session_age_minutes = session ? Math.min(1440, auth.sessionAgeMinutes) : -1;
  return [...vectorize11(f), Number(device), Number(failed), Number(reset), Number(session),
    Math.min(20, past.filter(row => !row.learn && payment.at - row.at <= 3600000).length), Number(context.historyComplete === true)];
}
