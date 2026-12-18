import React from 'react';
import { Cpu } from 'lucide-react';
import { blockEvaluation, formatPercent as percent, formatScore, formatCount as count } from './model-metrics.js';

const DOMAIN_LABELS = { all: 'Overall', paysim: 'PaySim', tabformer: 'IBM TabFormer' };
const SPLIT_LABELS = { train: 'Train', validation: 'Validation', policy: 'Policy (Val)', test: 'Test (Holdout)' };

export default function ModelDashboard({ model }) {
  const metrics = model.metrics ?? {};
  const evaluation = blockEvaluation(metrics);
  const { tp, fp, fn, tn } = evaluation;
  const flagThreshold = model.flagThreshold ?? metrics.thresholds?.flag_threshold ?? 0.45;
  const blockThreshold = model.threshold ?? metrics.thresholds?.block_threshold ?? 1.0;
  const weights = model.weights ?? [1, 0, 0];
  const evaluatedAt = metrics.evaluated_at_utc ? metrics.evaluated_at_utc.replace('T', ' ').slice(0, 19) + ' UTC' : null;

  const cards = [
    [percent(evaluation.recall), 'Fraud blocked', evaluation.fraud === 0 ? 'No fraud examples in this evaluation' : `${count(tp)} of ${count(evaluation.fraud)} fraud attempts auto-blocked`, evaluation.recall === 0],
    [percent(evaluation.precision), 'Block precision', evaluation.noBlocks ? 'No blocked transactions' : 'Blocked attempts that were fraud'],
    [percent(evaluation.falseBlockRate), 'False block rate', evaluation.legitimate === 0 ? 'No legitimate examples in this evaluation' : 'Legitimate attempts that were blocked'],
    [percent(evaluation.prevalence), 'Fraud prevalence', 'Share of evaluation transactions labeled fraud'],
  ];

  const datasets = Object.entries(metrics.by_dataset_test ?? {});
  const splitRows = Object.entries(metrics.split_comparison ?? {});
  const decisionBands = metrics.decision_bands_test ?? null;
  const calibration = metrics.calibration ?? null;
  const thresholdSweep = Array.isArray(metrics.policy_threshold_sweep) ? metrics.policy_threshold_sweep : [];

  const signalItems = [
    ['XGBoost', `Supervised fraud probability · ${model.xgboostTrees} trees`, weights[0] ?? 0],
    ['Isolation Forest', `Unsupervised anomaly telemetry · ${model.isolationTrees} trees${(weights[1] ?? 0) === 0 ? ' (advisory)' : ''}`, weights[1] ?? 0],
    ['Behavior rules', `Timing, velocity, takeover & recipient controls${(weights[2] ?? 0) === 0 ? ' (independent hard overrides)' : ''}`, weights[2] ?? 0],
  ];

  return <div className="analyst-layout evaluation-dashboard">
    <section className="model-hero">
      <div>
        <span className="model-label"><Cpu size={17} /> Fraud scoring engine</span>
        <h2>AI model performance</h2>
        <p>Saved offline evaluation · {count(evaluation.count)} transactions{evaluatedAt ? ` · Evaluated ${evaluatedAt}` : ''}.</p>
        <p>{metrics.training_data || 'Historical synthetic transaction data'}. These results do not establish real-world performance.</p>
      </div>
      <div className="model-release">
        <span>Active model</span>
        <strong>{model.version}</strong>
        <small>{model.featureCount} transaction signals · Hold ≥ {flagThreshold} · Block ≥ {blockThreshold}</small>
      </div>
    </section>

    {evaluation.noBlocks && <section className="evaluation-warning" role="status"><h3>No automatic blocks in this evaluation</h3><p>{count(evaluation.fraud)} fraud attempts were not blocked. Block precision is undefined because there were no blocks. The {percent(evaluation.accuracy)} block accuracy equals the result of blocking nothing; it is not evidence of effective fraud detection.</p><p>Holds count as not blocked here. Live takeover and session rules can still block payments.</p></section>}
    {!evaluation.available && <p className="notice" role="status">Blocking evaluation unavailable: counts are missing, empty or inconsistent. Undefined metrics are shown as N/A.</p>}

    <section aria-labelledby="blocking-title">
      <h2 id="blocking-title">Auto-block outcomes (score ≥ {blockThreshold})</h2>
      <p className="muted">Saved base-policy results. Holds are shown separately below; the additional wallet transfer policy is not evaluated here.</p>
      <div className="statistics">{cards.map(([value, label, explanation, bad]) => <article className="panel padded metric" key={label}><span>{label}</span><strong className={bad ? 'bad-text' : ''}>{value}</strong><small>{evaluation.available ? explanation : 'Evaluation counts unavailable'}</small></article>)}</div>
    </section>

    <div className="admin-grid">
      <section className="panel padded">
        <h2>Auto-block confusion matrix</h2>
        <div className="table-scroll">
          <table>
            <thead><tr><th>Actual</th><th>Blocked</th><th>Not blocked</th></tr></thead>
            <tbody>
              <tr><th>Fraud</th><td>{count(tp)}</td><td>{count(fn)}</td></tr>
              <tr><th>Legitimate</th><td>{count(fp)}</td><td>{count(tn)}</td></tr>
            </tbody>
          </table>
        </div>
        <dl className="receipt">
          <div><dt>Block accuracy</dt><dd>{percent(evaluation.accuracy)}</dd></div>
          <div><dt>Block-nothing baseline</dt><dd>{percent(evaluation.noBlockBaseline)}</dd></div>
        </dl>
        <p className="muted">Accuracy is dominated by legitimate transactions when fraud is rare and is not the primary fraud metric. Live payments appear under Payments.</p>
      </section>

      <section className="panel padded">
        <h2>Model ranking &amp; calibration</h2>
        <p className="muted">Ranking scores measure fraud separation across all thresholds. Calibration measures probability reliability on the held-out test set.</p>
        <dl className="receipt">
          <div><dt>XGBoost test PR-AUC</dt><dd>{formatScore(metrics.xgboost?.pr_auc)}</dd></div>
          <div><dt>XGBoost test ROC-AUC</dt><dd>{formatScore(metrics.xgboost?.roc_auc)}</dd></div>
          <div><dt>Isolation Forest PR-AUC (advisory)</dt><dd>{formatScore(metrics.isolation_forest_pr_auc)}</dd></div>
          {calibration && <>
            <div><dt>Calibration method</dt><dd>{calibration.method}</dd></div>
            <div><dt>Test Log-Loss / Brier</dt><dd>{Number.isFinite(calibration.test_log_loss) ? calibration.test_log_loss.toFixed(5) : 'N/A'} / {Number.isFinite(calibration.test_brier_score) ? calibration.test_brier_score.toFixed(5) : 'N/A'}</dd></div>
            <div><dt>Mean predicted vs. actual rate</dt><dd>{percent(calibration.test_mean_predicted)} vs. {percent(calibration.test_actual_prevalence)}</dd></div>
          </>}
        </dl>
      </section>

      {decisionBands && <section className="panel padded">
        <h2>Hold-band vs. auto-block outcomes (test)</h2>
        <p className="muted">Separates automatic blocks (≥ {blockThreshold}), manual review holds ({flagThreshold}–{blockThreshold}), and total stopped (≥ {flagThreshold}).</p>
        <div className="table-scroll">
          <table>
            <thead><tr><th>Scope · Band</th><th>Flagged</th><th>TP / FP</th><th>Recall</th><th>Precision</th><th>FPR</th></tr></thead>
            <tbody>
              {['all', 'paysim', 'tabformer'].filter(d => decisionBands[d]).flatMap(dom => {
                const bands = decisionBands[dom];
                return [
                  ['Auto-Block', bands.auto_block],
                  ['Hold Band', bands.hold_band],
                  ['Total Stopped', bands.total_stopped],
                ].map(([label, b]) => (
                  <tr key={`${dom}-${label}`}>
                    <th>{DOMAIN_LABELS[dom]} · {label}</th>
                    <td>{count(b?.flagged)}</td>
                    <td>{count(b?.tp)} / {count(b?.fp)}</td>
                    <td>{percent(b?.recall)}</td>
                    <td>{percent(b?.precision)}</td>
                    <td>{percent(b?.fpr)}</td>
                  </tr>
                ));
              })}
            </tbody>
          </table>
        </div>
      </section>}

      {splitRows.length > 0 && <section className="panel padded">
        <h2>Train vs. validation vs. test generalization</h2>
        <p className="muted">Chronological splits (no overlap). Strong recency weighting prioritizes recent fraud regimes so validation and test outperform older unweighted training rows.</p>
        <div className="table-scroll">
          <table>
            <thead><tr><th>Split</th><th>ALL PR / ROC</th><th>ALL Log-Loss</th><th>PaySim PR / ROC</th><th>TabFormer PR / ROC</th></tr></thead>
            <tbody>
              {splitRows.map(([key, sp]) => (
                <tr key={key}>
                  <th>{SPLIT_LABELS[key] || key}</th>
                  <td>{formatScore(sp.all?.pr_auc)} / {formatScore(sp.all?.roc_auc)}</td>
                  <td>{Number.isFinite(sp.all?.log_loss) ? sp.all.log_loss.toFixed(5) : 'N/A'}</td>
                  <td>{formatScore(sp.paysim?.pr_auc)} / {formatScore(sp.paysim?.roc_auc)}</td>
                  <td>{formatScore(sp.tabformer?.pr_auc)} / {formatScore(sp.tabformer?.roc_auc)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>}

      <section className="panel padded">
        <h2>Ensemble configuration &amp; weights</h2>
        <p className="muted">Predictive score blend weights. Deterministic takeover, velocity, and wallet transfer rules enforce security independently of the blend.</p>
        <ul className="signal-list">
          {signalItems.map(([title, text, weight]) => (
            <li key={title}><div><strong>{title}</strong><small>{text}</small></div><b>{Math.round(weight * 100)}%</b></li>
          ))}
        </ul>
        <p className="muted">Score block threshold <strong>{blockThreshold}</strong>; hold threshold <strong>{flagThreshold}</strong>. Rule overrides are separate.</p>
      </section>

      {datasets.length > 0 && <section className="panel padded">
        <h2>XGBoost by dataset (test)</h2>
        <p className="muted">Separate populations have different fraud prevalence. These are saved simulated / synthetic test results.</p>
        <div className="table-scroll">
          <table>
            <thead><tr><th>Dataset</th><th>Transactions</th><th>Fraud prevalence</th><th>Average precision</th><th>ROC-AUC</th></tr></thead>
            <tbody>{datasets.map(([name, values]) => <tr key={name}><th>{DOMAIN_LABELS[name] || name}</th><td>{count(values.rows)}</td><td>{percent(values.fraud_rate)}</td><td>{formatScore(values.pr_auc)}</td><td>{formatScore(values.roc_auc)}</td></tr>)}</tbody>
          </table>
        </div>
      </section>}

      {thresholdSweep.length > 0 && <section className="panel padded">
        <h2>Validation threshold sweep (policy split)</h2>
        <p className="muted">Key operating points evaluated on the disjoint validation policy split prior to locking Balanced (Hold ≥ {flagThreshold}, Block ≥ {blockThreshold}).</p>
        <div className="table-scroll">
          <table>
            <thead><tr><th>Threshold</th><th>Flagged</th><th>TP / FP</th><th>Precision</th><th>Recall</th><th>FPR</th><th>F1</th></tr></thead>
            <tbody>
              {thresholdSweep.map(row => (
                <tr key={row.threshold}>
                  <th>≥ {row.threshold}</th>
                  <td>{count(row.flagged)}</td>
                  <td>{count(row.tp)} / {count(row.fp)}</td>
                  <td>{percent(row.precision)}</td>
                  <td>{percent(row.recall)}</td>
                  <td>{percent(row.fpr)}</td>
                  <td>{formatScore(row.f1)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>}

      <section className="panel padded decision-rules">
        <h2>When a payment is held or blocked</h2>
        <p className="muted">Checked in this order for every transfer. A later step can make a decision stricter but never milder. The risk score is a 0–1 blended risk score.</p>
        <ol>
          <li><strong>Locked sign-in</strong> · a payment from a session an administrator or the engine locked is <b className="bad-text">blocked</b> before scoring.</li>
          <li><strong>Account takeover pattern (hard override)</strong> · a large unusual-hour transfer to a new overseas recipient right after a small purchase and a country, device or network change, or repeated failed authentication on an unverified session, is <b className="bad-text">blocked</b> and the session is locked. The first small payment right after a sudden sign-in country change is <b>held</b>.</li>
          <li><strong>Model risk score</strong> · {Math.round((weights[0] ?? 1) * 100)}% XGBoost + {Math.round((weights[1] ?? 0) * 100)}% Isolation Forest + {Math.round((weights[2] ?? 0) * 100)}% behavior rules (Isolation Forest remains active for advisory telemetry). At or above <b>{blockThreshold}</b> the payment is <b className="bad-text">blocked</b>; from <b>{flagThreshold}</b> it is <b>held</b>.</li>
          <li><strong>Wallet policy (wallet-policy-2)</strong> · only for a recipient without an approved payment at least 24 hours old, and it can only <b>hold</b>: W1 a wallet with fewer than 3 trusted payments sends over $250; W2 at least 80% of a balance that covers it, and at least $200; W3 at least 5 times the usual amount and $200 (W3B when the device is new or the recipient account is under 7 days old); W4 a new device sends 3 times the usual and at least $100; W5 three new recipients and at least $150 within an hour; W6 three failed sign-ins in the hour before the session; W7 a password reset in the last 24 hours (W6 and W7 from $50).</li>
          <li><strong>Balance</strong> · otherwise the payment is <b className="positive">approved</b> and settled in the same transaction, or marked insufficient funds.</li>
        </ol>
        <p className="muted"><b>Block</b> is final for that attempt: no money moves and it cannot be released; the customer can start a new transfer, which is scored again. <b>Hold</b> moves no money until an administrator releases it (balance and sign-in re-checked) or rejects it. A payment the customer reported cannot be released. If scoring or the policy fails, the transfer is refused and nothing is recorded.</p>
      </section>
    </div>
  </div>;
}
