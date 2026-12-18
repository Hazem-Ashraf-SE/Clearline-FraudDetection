import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';

const raw = readFileSync(new URL('./serving-model.json', import.meta.url));
const checksum = readFileSync(new URL('./serving-model.sha256', import.meta.url), 'utf8').trim();
if (createHash('sha256').update(raw).digest('hex') !== checksum) throw new Error('Model export checksum differs');
const model = JSON.parse(raw);
export const modelInfo = { version: model.version, metrics: model.metrics, threshold: model.policy.block_threshold,
  flagThreshold: model.policy.flag_threshold ?? .1793,
  featureCount: model.features.length, xgboostTrees: model.xgb.length, isolationTrees: model.iso.length,
  weights: model.policy.weights ?? [1.0, 0.0, 0.0] };
const clamp = (value, low, high) => Math.max(low, Math.min(high, value));
const round = (value, digits) => Number(value.toFixed(digits));

const localClock = new Intl.DateTimeFormat('en-US', {
  timeZone: 'Africa/Cairo', weekday: 'short', hour: '2-digit', hourCycle: 'h23',
});

function cairoTime(at) {
  const parts = Object.fromEntries(localClock.formatToParts(at).map(({ type, value }) => [type, value]));
  return { hour: Number(parts.hour), day: ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].indexOf(parts.weekday) };
}

const minutesBetween = (later, earlier) => (later - earlier) / 60_000;
const novel = (values, value) => Number(values.size > 0 && !values.has(value));

export function extractFeatures(payment, history) {
  const { at, cents, channel, country, recipient, device, ip, locationChange, failedAuth = 0, verified = true } = payment;
  const { hour, day } = cairoTime(at);
  const amount = cents / 100;
  const trusted = history.filter(row => row.learn);
  const recent = history.filter(row => minutesBetween(at, row.at) <= 1440);
  const pastHour = recent.filter(row => minutesBetween(at, row.at) <= 60);
  const pastTen = pastHour.filter(row => minutesBetween(at, row.at) <= 10);
  let mean = 0;
  let m2 = 0;
  trusted.forEach((row, index) => {
    const delta = row.cents / 100 - mean;
    mean += delta / (index + 1);
    m2 += delta * (row.cents / 100 - mean);
  });
  const average = trusted.length ? mean : amount;
  const deviation = trusted.length > 1 ? Math.sqrt(Math.max(0, m2) / (trusted.length - 1)) : 0;
  const last = history.at(-1);
  const newRecipient = Boolean(recipient && !trusted.some(row => row.recipient === recipient));
  return {
    amount, hour, day_of_week: day, is_weekend: Number(day >= 5), is_late_night: Number(hour <= 5 || hour >= 23),
    time_since_prev_txn_min: last ? Math.min(minutesBetween(at, last.at), 1440) : 1440,
    txns_last_10min: pastTen.length, txns_last_1h: pastHour.length, txns_last_24h: recent.length,
    user_avg_amount: round(average, 2), amount_over_user_avg: round(amount / average, 3),
    amount_zscore: deviation ? round((amount - mean) / deviation, 3) : 0,
    is_new_device: novel(new Set(trusted.map(row => row.device)), device),
    // An unobserved country (null) is unknown, not evidence of a new country. With a country, this matches Python.
    is_new_country: country == null ? 0 : novel(new Set(trusted.map(row => row.country).filter(value => value != null)), country),
    is_channel_switch: Number(trusted.length > 0 && trusted.at(-1).channel !== channel),
    is_unusual_hour: Number(trusted.length >= 3 && !trusted.some(row => cairoTime(row.at).hour === hour)),
    is_new_recipient: Number(newRecipient),
    is_new_overseas_recipient: Number(newRecipient && Boolean(payment.recipientCountry) && payment.recipientCountry !== 'EG'),
    is_recent_recipient: Number(payment.recipientAge != null && payment.recipientAge <= 7),
    is_new_ip: ip ? novel(new Set(trusted.map(row => row.ip).filter(Boolean)), ip) : 0,
    recent_location_change: Number(Boolean(locationChange)),
    recent_small_purchase: Number(pastTen.some(row => row.cents <= 1000 && row.channel.startsWith('CARD') && minutesBetween(at, row.at) <= 5)),
    failed_auth_15m: verified ? 0 : failedAuth,
    session_verified: Number(verified),
  };
}

function vectorize(features) {
  const vector = model.features.map(key => Math.fround(features[key]));
  if (!vector.every(Number.isFinite)) throw new Error('A model feature is missing or invalid');
  return vector;
}

function terminal(tree, vector, goesLeft) {
  const [left, right, indices, values] = tree;
  let node = 0;
  while (left[node] !== -1) node = goesLeft(vector[indices[node]], values[node]) ? left[node] : right[node];
  return node;
}

const xgbLeft = (value, cut) => value < Math.fround(cut);
const isoLeft = (value, cut) => value <= cut;

function ruleSignals(f, auth) {
  const reasons = [];
  let score = 0;
  function add(weight, reason) { score += weight; reasons.push(reason); }
  if (f.txns_last_10min >= 5) add(.35, 'Several payment attempts were made in 10 minutes.');
  else if (f.txns_last_1h >= 8) add(.20, 'Several payment attempts were made in the past hour.');
  if (f.time_since_prev_txn_min < .5 && f.txns_last_10min) add(.15, 'Another payment was attempted less than 30 seconds earlier.');
  if (f.amount_zscore > 4 || f.amount_over_user_avg >= 5) add(.30, 'The amount is much higher than this wallet usually pays.');
  if (f.is_late_night && f.amount_over_user_avg > 2) add(.10, 'The transfer was attempted late at night.');
  if (f.recent_small_purchase && f.amount_over_user_avg > 2) add(.15, 'A small card purchase happened just before the larger transfer.');
  if (f.is_new_overseas_recipient) add(.15, 'This is the first transfer to this overseas recipient.');
  if (f.is_new_device && f.is_new_country) add(.25, 'The device and sign-in country are unfamiliar.');
  else if (f.is_new_device || f.is_new_country) add(.10, 'The device or sign-in country is unfamiliar.');
  if (f.is_new_ip) add(.05, 'The network address is new for this wallet.');
  if (f.recent_location_change) add(.15, 'The sign-in country changed shortly after verified activity.');
  if (auth) add(.25, 'Several related sign-in attempts failed.');
  return { score: Math.min(score, 1), reasons };
}

export function scorePayment(features) {
  const vector = vectorize(features);
  let margin = Math.fround(model.base);
  for (const tree of model.xgb) margin = Math.fround(margin + Math.fround(tree[3][terminal(tree, vector, xgbLeft)]));
  const depths = model.iso.reduce((sum, tree) => sum + tree[4][terminal(tree, vector, isoLeft)], 0);
  const isolation = 2 ** (-depths / model.isoDenominator);
  const { slope, intercept } = model.policy.probability_calibration;
  const supervised = 1 / (1 + Math.exp(-clamp(margin * slope + intercept, -60, 60)));
  const { p50, p99 } = model.calibration;
  const anomaly = clamp((isolation - p50) / Math.max(p99 - p50, 1e-6), 0, 1);
  const f = features;
  const auth = !f.session_verified && f.failed_auth_15m >= 3;
  const rules = ruleSignals(f, auth);
  const [modelWeight, anomalyWeight, rulesWeight] = modelInfo.weights;
  const risk = modelWeight * supervised + anomalyWeight * anomaly + rulesWeight * rules.score;
  const takeover = (f.amount_over_user_avg >= 5 && f.is_unusual_hour && f.is_new_overseas_recipient && f.recent_small_purchase &&
    (f.recent_location_change || (f.is_new_country && (f.is_new_device || f.is_new_ip)))) ||
    (auth && f.failed_auth_15m >= 5 && (f.amount_over_user_avg >= 3 || (f.is_new_recipient && f.amount >= 50)));
  const firstSmall = f.amount <= model.policy.false_block_cost_usd && f.recent_location_change && !f.txns_last_10min;
  let decision = 'ALLOW';
  if (takeover) {
    decision = 'BLOCK';
    rules.reasons.unshift('The sign-in and payment activity indicate a possible account takeover.');
  } else if (firstSmall) {
    decision = 'FLAG';
    rules.reasons.unshift('The first purchase after the sudden sign-in change was held for review.');
  } else if (risk >= model.policy.block_threshold) decision = 'BLOCK';
  else if (risk >= modelInfo.flagThreshold || auth) decision = 'FLAG';
  return {
    risk: round(risk, 4), decision, takeover: Boolean(takeover || (decision === 'BLOCK' && (f.recent_location_change || auth))),
    components: { supervised: round(supervised, 4), anomaly: round(anomaly, 4), rules: round(rules.score, 4) },
    reasons: rules.reasons, margin, isolation,
  };
}

// Each leaf depends only on the features along its path, at most five in the frozen trees.
// Sum each leaf's weighted contributions instead of enumerating all ensemble feature subsets.
function leafContributions(known, unknown, featureIds, value, result) {
  const length = featureIds.length;
  for (let i = 0; i < length; i++) {
    const difference = known[i] - unknown[i];
    if (!difference) continue;
    const weights = [1];
    for (let j = 0; j < length; j++) {
      if (j === i) continue;
      weights.push(0);
      for (let k = weights.length - 1; k >= 0; k--) {
        weights[k] = weights[k] * unknown[j] + (k === 0 ? 0 : weights[k - 1] * known[j]);
      }
    }
    // For a coalition of size k, the Shapley weight is 1 / (n * choose(n - 1, k)).
    let combination = 1;
    for (let k = 0; k < length; k++) {
      result[featureIds[i]] += value * difference * weights[k] / (length * combination);
      combination *= (length - 1 - k) / (k + 1);
    }
  }
}

export function treeShap(features) {
  const vector = vectorize(features);
  const result = model.features.map(() => 0);
  let baseline = model.base;
  for (const [left, right, indices, values, cover] of model.xgb) {
    function walk(node, featureIds, known, unknown) {
      if (left[node] === -1) {
        baseline += values[node] * unknown.reduce((product, probability) => product * probability, 1);
        leafContributions(known, unknown, featureIds, values[node], result);
        return;
      }
      const index = indices[node];
      const expected = xgbLeft(vector[index], values[node]) ? left[node] : right[node];
      const existing = featureIds.indexOf(index);
      const ids = existing === -1 ? [...featureIds, index] : featureIds;
      const position = existing === -1 ? featureIds.length : existing;
      for (const child of [left[node], right[node]]) {
        const nextKnown = [...known];
        const nextUnknown = [...unknown];
        nextKnown[position] = (known[position] ?? 1) * Number(child === expected);
        nextUnknown[position] = (unknown[position] ?? 1) * cover[child] / cover[node];
        walk(child, ids, nextKnown, nextUnknown);
      }
    }
    walk(0, [], [], []);
  }
  const contributions = model.features.map((feature, index) => ({ feature, value: result[index] }));
  return { baseline, contributions: contributions.sort((a, b) => Math.abs(b.value) - Math.abs(a.value)) };
}
