// Saved evaluation statistics only; these calculations never affect payment decisions.
const isCount = value => Number.isSafeInteger(value) && value >= 0;
const ratio = (numerator, denominator) => denominator > 0 ? numerator / denominator : null;
const isRate = value => Number.isFinite(value) && value >= 0 && value <= 1;

export const formatPercent = value => isRate(value) ? `${(value * 100).toFixed(2)}%` : 'N/A';
export const formatScore = value => isRate(value) ? value.toFixed(4) : 'N/A';
export const formatCount = value => isCount(value) ? value.toLocaleString('en-US') : 'N/A';

export function blockEvaluation(metrics = {}) {
  const count = metrics.holdout_rows;
  const { true_positives: tp, false_positives: fp, missed_fraud: fn } = metrics.automated_block ?? {};
  const available = [count, tp, fp, fn].every(isCount) && count > 0 && tp + fp + fn <= count;
  if (!available) return { available: false, count: isCount(count) ? count : null };
  const tn = count - tp - fp - fn;
  const fraud = tp + fn;
  const legitimate = fp + tn;
  const blocked = tp + fp;
  return {
    available, count, tp, fp, fn, tn, fraud, legitimate, blocked,
    noBlocks: blocked === 0,
    accuracy: ratio(tp + tn, count),
    noBlockBaseline: ratio(legitimate, count),
    recall: ratio(tp, fraud), precision: ratio(tp, blocked),
    falseBlockRate: ratio(fp, legitimate), prevalence: ratio(fraud, count),
  };
}
