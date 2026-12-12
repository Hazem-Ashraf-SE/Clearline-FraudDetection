import React, { useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import {
  Activity, AlertTriangle, ArrowDownLeft, ArrowLeft, ArrowRight, ArrowUpRight, BarChart3, Bell, Check, ChevronRight,
  CircleHelp, Clock, CreditCard, Cpu, Download, Eye, FlaskConical, Gauge, LayoutGrid, Lock, LogOut, Pause, Play, Radio,
  RefreshCw, ScrollText, Search, Send, ShieldCheck, Siren, TrendingUp, Users, Wallet, X, Zap,
} from 'lucide-react';
import './wallet.css';
import ModelDashboard from './model-dashboard.jsx';

const money = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' });
const calendar = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'Africa/Cairo' });
const clock = new Intl.DateTimeFormat('en-GB', { hour: '2-digit', minute: '2-digit', timeZone: 'Africa/Cairo' });
const usd = cents => money.format(cents / 100);
const states = { APPROVED: 'Completed', HELD: 'Under review', DECLINED: 'Blocked', INSUFFICIENT_FUNDS: 'Insufficient funds' };
const caseNames = { OPEN: 'Open', IN_REVIEW: 'In review', RESOLVED: 'Resolved' };
const navigation = [
  { id: 'home', label: 'Overview', Icon: LayoutGrid }, { id: 'activity', label: 'Activity', Icon: Activity },
  { id: 'alerts', label: 'Security alerts', Icon: ShieldCheck },
];

async function api(path, body, method = 'POST') {
  const options = body === undefined ? {} : { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) };
  const response = await fetch(`/api/${path}`, options);
  const result = await response.json();
  if (!response.ok) {
    if (response.status === 401 && !path.startsWith('auth/')) window.dispatchEvent(new Event('clearline-signed-out'));
    throw new Error(result.error || 'Please try again in a moment.');
  }
  return result;
}

function Avatar({ initials, index = 0 }) { return <span className={`avatar tone-${index % 4}`} aria-hidden="true">{initials}</span>; }
function Status({ value }) { return <span className={`status ${value.toLowerCase()}`}><i />{states[value] || caseNames[value] || value}</span>; }
// Sign-in location as recorded by the ledger (browser-reported, country and nearest city only).
const LOCATION_STATUS = { denied: 'Not shared (customer declined)', timeout: 'Not available (timed out)', unavailable: 'Not available',
  unsupported: 'Not available (browser)', invalid: 'Rejected (invalid report)', not_shared: 'Not shared', not_requested: 'Not requested' };
function SignInPlace({ row }) {
  if (row.location_status === 'shared') {
    if (!row.location_country) return <span className="muted">Outside any country border</span>;
    return <span>{row.city ? `${row.city}, ` : ''}{row.country_name} ({row.location_country})<small>± {Number(row.accuracy_m).toLocaleString('en-US')} m</small></span>;
  }
  if (row.location_status) return <span className="muted">{LOCATION_STATUS[row.location_status] ?? row.location_status}</span>;
  return row.country ? <span className="muted">{row.country}<small>Assumed by an earlier version, not observed</small></span> : <span className="muted">Not recorded</span>;
}

// Ask the browser where the customer is (the browser shows its own permission prompt).
function browserLocation() {
  if (!navigator.geolocation) return Promise.resolve({ status: 'unsupported' });
  return new Promise(done => navigator.geolocation.getCurrentPosition(
    ({ coords }) => done({ latitude: coords.latitude, longitude: coords.longitude, accuracy: coords.accuracy }),
    error => done({ status: error.code === 1 ? 'denied' : error.code === 3 ? 'timeout' : 'unavailable' }),
    { enableHighAccuracy: true, timeout: 10000, maximumAge: 0 }));
}

function Notice({ children, bad = false }) { return <p className={`notice${bad ? ' bad' : ''}`} role={bad ? 'alert' : 'status'}>{children}</p>; }
function Empty({ Icon = Activity, title, children }) { return <div className="empty"><Icon size={22} /><h3>{title}</h3><p>{children}</p></div>; }

function Modal({ title, onClose, children, wide = false }) {
  const ref = useRef(null);
  useEffect(() => { ref.current.showModal(); }, []);
  return <dialog className={`dialog${wide ? ' wide' : ''}`} ref={ref} onCancel={event => { event.preventDefault(); onClose(); }} aria-labelledby="dialog-title">
    <div className="dialog-head"><h2 id="dialog-title">{title}</h2><button className="icon-button" onClick={onClose} aria-label="Close dialog"><X size={20} /></button></div>
    {children}
  </dialog>;
}

function SendDialog({ wallet, initial, onClose, onSuccess }) {
  const [recipient, setRecipient] = useState(initial || '');
  const [amount, setAmount] = useState('');
  const [note, setNote] = useState('');
  const [stage, setStage] = useState('entry');
  const [error, setError] = useState('');
  const [working, setWorking] = useState(false);
  const [result, setResult] = useState(null);
  const reference = useRef(null);
  const [person, setPerson] = useState(null);
  const cents = Math.round(Number(amount) * 100);

  async function preview(event) {
    event.preventDefault();
    if (!recipient.trim() || !/^\d{1,5}(?:\.\d{1,2})?$/.test(amount) || cents < 1 || cents > wallet.balance) {
      setError('Enter a recipient username and an amount within your available balance.');
      return;
    }
    setError('');
    setWorking(true);
    try {
      setPerson(await api('recipients', { username: recipient.trim().replace(/^@/, '') }));
      reference.current = crypto.randomUUID();
      setStage('confirm');
    } catch (err) { setError(err.message); }
    finally { setWorking(false); }
  }

  async function confirm() {
    setWorking(true);
    setError('');
    try {
      const value = await api('transfers', { recipient: person.id, amount, note, key: reference.current });
      setResult(value);
      setStage('result');
      if (!value.sessionLocked) await onSuccess();
    } catch (err) { setError(err.message); }
    finally { setWorking(false); }
  }

  return <Modal title={stage === 'confirm' ? 'Review your transfer' : stage === 'result' ? 'Transfer status' : 'Send money'} onClose={working ? () => {} : onClose}>
    {stage === 'entry' && <form className="form" onSubmit={preview}>
      <p>Enter the recipient’s username. You’ll see their name before you confirm.</p>
      <label>Recipient username<input required maxLength={32} autoCapitalize="none" spellCheck={false} placeholder="e.g. nour" value={recipient} onChange={event => setRecipient(event.target.value)} /></label>
      <label>Amount in USD<input required type="text" inputMode="decimal" placeholder="0.00" value={amount} onChange={event => setAmount(event.target.value)} /></label>
      <small>Available to send {usd(wallet.balance)}</small>
      <label>Note <span className="muted">(optional)</span><input maxLength={100} value={note} onChange={event => setNote(event.target.value)} placeholder="What’s this for?" /></label>
      {error && <Notice bad>{error}</Notice>}
      <button className="button primary" type="submit" disabled={working}>{working ? 'Finding recipient…' : 'Review transfer'} <ArrowRight size={16} /></button>
    </form>}
    {stage === 'confirm' && <div className="form">
      <p>Check the amount and recipient before sending.</p>
      <dl className="receipt"><div><dt>From</dt><dd>{wallet.name}</dd></div><div><dt>To</dt><dd>{person.name} · {person.id}</dd></div><div><dt>Amount</dt><dd>{usd(cents)}</dd></div><div><dt>Fee</dt><dd>{usd(0)}</dd></div>{note.trim() && <div><dt>Note</dt><dd>{note.trim()}</dd></div>}</dl>
      {error && <Notice bad>{error}</Notice>}
      <div className="actions"><button className="button quiet" disabled={working} onClick={() => { setError(''); setStage('entry'); }}><ArrowLeft size={16} /> Edit</button><button className="button primary" disabled={working} onClick={confirm}>{working ? 'Checking transfer…' : `Send ${usd(cents)}`}</button></div>
    </div>}
    {stage === 'result' && <div className="form">
      <Status value={result.status} /><p>{result.status === 'APPROVED' ? `${usd(result.cents)} was sent to ${result.label}.` : result.status === 'HELD' ? 'We’re reviewing this transfer. No money has moved. If the review approves it, it will be sent; otherwise it will be cancelled. You can respond in Security alerts.' : result.status === 'INSUFFICIENT_FUNDS' ? 'There isn’t enough money in your wallet. No money was taken.' : 'We blocked this transfer to protect the wallet. No money was taken.'}</p>
      {result.sessionLocked && <p>Your sign-in was locked. Sign in again to review the security alert.</p>}
      <div className="reference">Reference <code>{result.id}</code></div>
      {error && <Notice bad>{error}</Notice>}
      <button className="button primary" onClick={() => { onClose(); if (result.sessionLocked) window.dispatchEvent(new Event('clearline-signed-out')); }}>Done <Check size={17} /></button>
    </div>}
  </Modal>;
}

function PaymentList({ rows, wallet }) {
  const [selected, setSelected] = useState(null);
  if (!rows.length) return <Empty title="No payments yet">Transfers and other payments will appear here.</Empty>;
  return <><ul className="payments">{rows.map(row => {
    const incoming = row.destination === wallet.id && row.source !== wallet.id;
    const label = incoming ? row.senderName || row.source : row.label;
    const Icon = incoming ? ArrowDownLeft : row.destination ? ArrowUpRight : CreditCard;
    const type = row.channel === 'LEDGER_CREDIT' ? 'Wallet credit' : incoming ? 'Money received' : row.destination ? row.status === 'APPROVED' ? 'Money sent' : 'Transfer attempt' : 'Card payment';
    return <li key={row.id}>
      <button className="payment-row" onClick={() => setSelected({ ...row, label, type })}>
      <span className={`payment-icon ${incoming ? 'incoming' : ''}`}><Icon size={18} /></span>
      <span className="payment-name"><strong>{label}</strong><small>{type} <span>·</span> {calendar.format(row.at)}{row.note && ` · ${row.note}`}</small></span>
      <span className="payment-end"><strong className={incoming ? 'positive' : ''}>{incoming ? '+' : row.status === 'APPROVED' ? '−' : ''}{usd(row.cents)}</strong><Status value={row.status} /></span>
      </button>
    </li>;
  })}</ul>{selected && <Modal title="Payment receipt" onClose={() => setSelected(null)}><div className="form">
    <div className="card-head"><h3>{selected.label}</h3><Status value={selected.status} /></div>
    {selected.status !== 'APPROVED' && <p>No money moved for this attempt.{selected.alerted && ' See Security alerts for the next step.'}</p>}
    <dl className="receipt"><div><dt>Amount</dt><dd>{usd(selected.cents)}</dd></div><div><dt>Type</dt><dd>{selected.type}</dd></div><div><dt>Date and time</dt><dd>{calendar.format(selected.at)} · {clock.format(selected.at)} Cairo</dd></div>{selected.note && <div><dt>Note</dt><dd>{selected.note}</dd></div>}<div><dt>Reference</dt><dd><code>{selected.id}</code></dd></div></dl>
    <button className="button secondary" onClick={() => setSelected(null)}>Close receipt</button>
  </div></Modal>}</>;
}

function Alerts({ rows, refresh }) {
  const [error, setError] = useState('');
  const [working, setWorking] = useState(false);
  async function review(key, response) {
    setError(''); setWorking(true);
    try { await api(`payments/${key}/review`, { response }); await refresh(); }
    catch (err) { setError(err.message); }
    finally { setWorking(false); }
  }
  return <section className="panel padded" aria-labelledby="alerts-title">
    <h2 id="alerts-title">Security alerts</h2><p className="muted">Review payments that were paused or blocked. Your answer is recorded for the fraud team.</p>
    {error && <Notice bad>{error}</Notice>}
    {!rows.length ? <Empty Icon={ShieldCheck} title="You’re all caught up">New alerts will appear here if a payment needs your attention.</Empty> : <div className="alert-list">{rows.map(row => <article className="alert" key={row.id}>
      <div className="card-head"><div><h3>{row.label} · {usd(row.cents)}</h3><small>{calendar.format(row.at)} at {clock.format(row.at)} Cairo time</small></div><Status value={row.status} /></div>
      <p>{row.status === 'DECLINED' ? 'We blocked this payment to protect your wallet. No money was taken.' : row.status === 'HELD' ? 'We paused this payment while it is reviewed. No money has moved. If approved it will be sent; otherwise it will be cancelled.' : row.status === 'APPROVED' ? 'After review, this payment was approved and sent.' : 'This payment was reviewed.'}</p>
      {row.response ? <Notice>{row.response === 'recognized' ? 'You confirmed that you recognize this payment.' : 'You reported this payment. The fraud team can see your response.'}</Notice> : <div className="actions"><button className="button secondary" onClick={() => review(row.id, 'recognized')} disabled={working}>I recognize it</button><button className="button quiet danger" onClick={() => review(row.id, 'unrecognized')} disabled={working}>This wasn’t me</button></div>}
    </article>)}</div>}
  </section>;
}

function Compare() {
  const [amount, setAmount] = useState('1200');
  const [results, setResults] = useState([]);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  async function run(event) {
    event.preventDefault(); setBusy(true); setError('');
    try { setResults(await api('compare', { amount })); }
    catch (err) { setError(err.message); }
    finally { setBusy(false); }
  }
  return <section className="panel padded"><h2>Compare payment decisions</h2><p className="muted">Try the same amount with two example sign-ins and recipients. This check leaves wallet balances and activity untouched.</p>
    <form className="filters" onSubmit={run}><label>Amount in USD<input required inputMode="decimal" value={amount} onChange={event => setAmount(event.target.value)} /></label><button className="button primary" disabled={busy}>{busy ? 'Checking…' : 'Compare'}</button></form>
    {error && <Notice bad>{error}</Notice>}
    <div className="comparison">{results.map(result => <article className="alert" key={result.label}><div className="card-head"><h3>{result.label}</h3><Status value={{ ALLOW: 'APPROVED', FLAG: 'HELD', BLOCK: 'DECLINED' }[result.decision]} /></div><dl className="receipt"><div><dt>Risk score</dt><dd>{result.risk.toFixed(4)}</dd></div><div><dt>XGBoost</dt><dd>{result.components.supervised}</dd></div><div><dt>Isolation Forest</dt><dd>{result.components.anomaly}</dd></div><div><dt>Behavior rules</dt><dd>{result.components.rules}</dd></div></dl><details><summary>Model factors</summary><ul className="reason-list">{result.explanation.contributions.slice(0, 4).map(({ feature, value }) => <li key={feature}>{readableFeature[feature] || feature} · {value.toFixed(3)}</li>)}</ul></details></article>)}</div>
  </section>;
}

function WalletHome({ wallet, contacts, rows, openSend, navigate, unresolved }) {
  return <div className="wallet-grid">
    <section className="balance-card" aria-labelledby="balance-title">
      <div className="balance-top"><span className="balance-icon"><Wallet size={22} /></span><span className="currency">USD wallet</span></div>
      <h2 id="balance-title">Available balance</h2><p className="balance-value">{usd(wallet.balance)}</p><p className="wallet-number">Username <span>@{wallet.id}</span></p>
      <button className="button light" onClick={() => openSend('')}><Send size={17} /> Send money</button>
    </section>
    <section className="panel padded quick" aria-labelledby="quick-title">
      <h2 id="quick-title">Quick send</h2><p className="muted">{contacts.length ? 'Send again to someone you’ve paid before.' : 'Send to another wallet using their username.'}</p>
      {contacts.length > 0 && <div className="quick-people">{contacts.slice(0, 4).map((person, index) => <button key={person.id} onClick={() => openSend(person.id)} aria-label={`Send money to ${person.name}`}><Avatar initials={person.initials} index={index + 1} /><strong>{person.name.split(' ')[0]}</strong></button>)}</div>}
      <button className="link-button quick-action" onClick={() => openSend('')}>Enter a username <ChevronRight size={17} /></button>
    </section>
    <section className="panel recent" aria-labelledby="recent-title">
      <div className="card-head padded"><h2 id="recent-title">Recent activity</h2><button className="link-button" onClick={() => navigate('activity')}>View activity <ArrowRight size={16} /></button></div>
      <PaymentList rows={rows.slice(0, 5)} wallet={wallet} />
    </section>
    <section className="panel padded security" aria-labelledby="security-title">
      <span className="security-emblem"><ShieldCheck size={24} /></span>
      <h2 id="security-title">Wallet security</h2>
      <p className="muted">{unresolved ? `You have ${unresolved} ${unresolved === 1 ? 'payment' : 'payments'} to check.` : 'We check each transfer for unusual activity. You’ll see an alert if we pause or block a payment.'}</p>
      <button className="link-button" onClick={() => navigate('alerts')}>View security alerts <ChevronRight size={17} /></button>
    </section>
  </div>;
}

const readableFeature = {
  amount: 'Payment amount', hour: 'Local time', day_of_week: 'Day of the week', is_weekend: 'Weekend timing',
  is_late_night: 'Late-night timing', time_since_prev_txn_min: 'Time since previous attempt', txns_last_10min: 'Attempts in 10 minutes',
  txns_last_1h: 'Attempts in one hour', txns_last_24h: 'Attempts in one day', user_avg_amount: 'Typical payment amount',
  amount_over_user_avg: 'Amount compared with usual spending', amount_zscore: 'How unusual the amount is',
  is_new_device: 'New device', is_new_country: 'New sign-in country', is_channel_switch: 'Change in payment method',
  is_unusual_hour: 'Unusual payment time', is_new_recipient: 'New recipient', is_new_overseas_recipient: 'New overseas recipient',
  is_recent_recipient: 'Recently opened recipient wallet', is_new_ip: 'Unfamiliar network address',
  recent_location_change: 'Recent country change', recent_small_purchase: 'Recent small purchase',
};

const decisionNames = { ALLOW: 'Allow', FLAG: 'Hold for review', BLOCK: 'Block' };
const ruleNames = {
  W1_new_wallet_limit: 'W1 new-wallet limit', W2_balance_drain: 'W2 balance drain', W3_amount_spike: 'W3 amount spike',
  W3B_spike_new_device_or_young_recipient: 'W3B spike with new device or young recipient', W4_new_device_large: 'W4 new device, large amount',
  W5_new_recipient_fanout: 'W5 new-recipient fan-out', W6_failed_signins_before_session: 'W6 failed sign-ins before session',
  W7_recent_credential_change: 'W7 recent password change',
};

function DecisionPath({ risk, status }) {
  const policy = risk.policy;
  const locked = risk.gate === 'locked_session' || (!('risk' in risk) && risk.decision === 'BLOCK');
  const final = locked ? 'BLOCK' : risk.decision;
  const source = locked ? 'Locked sign-in session' : policy?.raised ? `Wallet policy ${policy.version}` : 'Frozen model';
  const t = risk.telemetry || {};
  return <section className="decision-path"><h3>Decision path</h3>
    <ol>
      <li><span>Sign-in session</span><b>{locked ? 'Locked · payment refused' : 'Active'}</b></li>
      <li><span>Model decision</span><b>{risk.modelDecision ? `${decisionNames[risk.modelDecision]} · score ${risk.risk.toFixed(4)}` : 'risk' in risk ? `${decisionNames[risk.decision]} · score ${risk.risk.toFixed(4)}` : 'Not scored'}</b></li>
      <li><span>Wallet policy</span><b>{policy ? `${policy.rules.length ? policy.rules.map(rule => ruleNames[rule] || rule).join(', ') : 'No rule matched'} (${policy.version})` : 'Not applied'}</b></li>
      <li className="final"><span>Final decision</span><b>{decisionNames[final] || final} · {source} · payment {(states[status] || status).toLowerCase()}</b></li>
    </ol>
    {risk.challenger && <p className="shadow-note"><b>Phase 11 challenger · shadow, not enforced:</b> {risk.challenger.error ? 'scoring failed (recorded; the payment was unaffected)' : `${risk.challenger.recommendation === 'FLAG' ? 'would hold' : 'would allow'} · probability ${risk.challenger.probability.toFixed(3)} (calibrated on synthetic data only) · ${risk.challenger.version}`}</p>}
    {risk.telemetry && <dl className="receipt telemetry"><div><dt>Sign-in country</dt><dd>{t.country || <span className="muted">Not observed</span>}</dd></div>
      <div><dt>Failed sign-ins in the hour before this session</dt><dd>{t.failedBeforeSession ?? <span className="muted">Not available</span>}</dd></div>
      <div><dt>Password reset</dt><dd>{t.credentialChangeHours == null ? <span className="muted">None recorded</span> : `${t.credentialChangeHours.toFixed(1)} h before`}</dd></div>
      <div><dt>Session age at payment</dt><dd>{t.sessionAgeMinutes == null ? <span className="muted">Not available</span> : `${t.sessionAgeMinutes} min`}</dd></div></dl>}
  </section>;
}

function CaseDetails({ event, close, refresh }) {
  const [explanation, setExplanation] = useState(undefined);
  const [status, setStatus] = useState(event.case_status);
  const [paymentStatus, setPaymentStatus] = useState(event.status);
  const [note, setNote] = useState(event.analyst_note || '');
  const [error, setError] = useState('');
  const [saved, setSaved] = useState('');
  const [working, setWorking] = useState(false);
  const [confirm, setConfirm] = useState(null);
  useEffect(() => { let active = true; api(`payments/${event.id}/explanation`).then(result => { if (active) setExplanation(result); }).catch(err => { if (active) setError(err.message); }); return () => { active = false; }; }, [event.id]);
  async function save(e) {
    e.preventDefault(); setWorking(true); setSaved(''); setError('');
    try { await api(`payments/${event.id}/case`, { status, note }, 'PUT'); await refresh(); setSaved('Case saved.'); }
    catch (err) { setError(err.message); }
    finally { setWorking(false); }
  }
  async function resolve(action) {
    setWorking(true); setSaved(''); setError('');
    try {
      const result = await api(`payments/${event.id}/${action}`, { note });
      setPaymentStatus(result.status); setStatus('RESOLVED'); setConfirm(null); await refresh();
      setSaved(action === 'release' ? 'Payment released. The money was sent.' : 'Payment rejected. No money moved.');
    } catch (err) { setError(err.message); setConfirm(null); }
    finally { setWorking(false); }
  }
  const reported = event.response === 'unrecognized';
  return <Modal title="Payment details" onClose={close}>
    <div className="form"><div className="card-head"><div><h3>{event.label} · {usd(event.cents)}</h3><small>@{event.source} · {calendar.format(event.at)} · {clock.format(event.at)} Cairo</small></div><Status value={paymentStatus} /></div>
      <DecisionPath risk={event.risk} status={paymentStatus} />
      {'risk' in event.risk && <><RiskScore result={event.risk} /><h3>Why this decision was made</h3><ul className="reason-list">{event.risk.reasons.length ? event.risk.reasons.map(reason => <li key={reason}>{reason}</li>) : <li>No unusual behavior matched the rules.</li>}</ul></>}
      {explanation === null && <p className="muted">{event.risk.reasons?.[0] || 'This payment was part of the starting activity.'}</p>}
      {explanation && <section className="shap"><h3>What drove the model</h3><p className="muted">Signed SHAP contributions to the XGBoost output. Red raises fraud risk; green lowers it.</p>
        <ul className="shap-bars">{(() => {
          const top = explanation.contributions.slice(0, 6);
          const scale = Math.max(...top.map(item => Math.abs(item.value)), 1e-9);
          return top.map(({ feature, value }) => <li key={feature}><span>{readableFeature[feature] || feature}</span><span className="shap-track"><i className={value > 0 ? 'up' : 'down'} style={{ width: `${Math.abs(value) / scale * 50}%`, [value > 0 ? 'left' : 'right']: '50%' }} /></span><b className={value > 0 ? 'bad-text' : 'positive'}>{value > 0 ? '+' : ''}{value.toFixed(3)}</b></li>);
        })()}</ul></section>}
      {event.case_status && <form className="form case-form" onSubmit={save}>
        <h3>Investigation</h3><p className="muted">Customer response · {reported ? 'Reported as not theirs' : event.response === 'recognized' ? 'Recognized' : 'Awaiting response'}</p>
        <label>Case status<select value={status} onChange={e => setStatus(e.target.value)}>{Object.entries(caseNames).map(([key, name]) => <option key={key} value={key}>{name}</option>)}</select></label>
        <label>Investigation notes<textarea maxLength={500} rows={3} value={note} onChange={e => setNote(e.target.value)} /></label>
        <div className="actions"><button className="button secondary" disabled={working}>Save case</button>
          {paymentStatus === 'HELD' && <><button type="button" className="button primary" disabled={working || reported} title={reported ? 'The customer reported this payment' : undefined} onClick={() => setConfirm('release')}>Release payment</button>
            <button type="button" className="button quiet danger" disabled={working} onClick={() => setConfirm('reject')}>Reject payment</button></>}</div>
        {paymentStatus === 'HELD' && <small className="muted">{reported ? 'Release is disabled because the customer reported this payment.' : 'Release sends the money now, after re-checking the balance and the sign-in. Reject cancels it for good. Both are recorded in the audit log.'}</small>}
        {confirm && <div className="confirm"><p>{confirm === 'release' ? `Send ${usd(event.cents)} to ${event.label} now?` : `Reject this ${usd(event.cents)} payment? It cannot be released later.`}</p>
          <div className="actions"><button type="button" className={`button ${confirm === 'release' ? 'primary' : 'danger-solid'}`} disabled={working} onClick={() => resolve(confirm)}>{working ? 'Working…' : confirm === 'release' ? 'Yes, release' : 'Yes, reject'}</button><button type="button" className="button quiet" disabled={working} onClick={() => setConfirm(null)}>Cancel</button></div></div>}
      </form>}
      {saved && <Notice>{saved}</Notice>}{error && <Notice bad>{error}</Notice>}
    </div>
  </Modal>;
}

function RiskScore({ result }) {
  return <dl className="receipt"><div><dt>Risk score (0–1 blend, not a probability)</dt><dd>{result.risk.toFixed(4)}</dd></div><div><dt>XGBoost estimate (calibrated on synthetic data)</dt><dd>{result.components.supervised}</dd></div><div><dt>Isolation Forest anomaly</dt><dd>{result.components.anomaly}</dd></div><div><dt>Behavior rules</dt><dd>{result.components.rules}</dd></div><div><dt>Account takeover pattern</dt><dd>{result.takeover ? 'Yes' : 'No'}</dd></div>{result.model && <div><dt>Model version</dt><dd>{result.model}</dd></div>}{result.inferenceMs != null && <div><dt>Scoring time for this attempt</dt><dd>{result.inferenceMs} ms</dd></div>}</dl>;
}

const percent1 = value => `${(value * 100).toFixed(1)}%`;
const since = minutes => minutes < 60 ? `${minutes} min` : minutes < 1440 ? `${Math.round(minutes / 60)} h` : `${Math.round(minutes / 1440)} d`;
const decisionTone = { APPROVED: '#3b8a64', HELD: '#d39a2c', DECLINED: '#c4513e', INSUFFICIENT_FUNDS: '#8d9a94' };
const auditNames = {
  case_updated: 'Case updated', session_locked: 'Session locked', wallet_sessions_locked: 'All sessions locked',
  wallet_credited: 'Wallet credited', password_reset: 'Password set', payment_released: 'Held payment released', payment_rejected: 'Held payment rejected',
};

function RiskMeter({ value }) {
  if (!Number.isFinite(value)) return <span className="muted">—</span>;
  const level = value >= .455 ? 'high' : value >= .3 ? 'medium' : 'low';
  return <span className={`risk-meter ${level}`} title={`Risk score ${value.toFixed(4)}`}><span><i style={{ width: `${Math.max(4, value * 100)}%` }} /></span><b>{value.toFixed(3)}</b></span>;
}

function Kpi({ Icon, label, value, detail, tone = '' }) {
  return <article className={`panel kpi ${tone}`}><div className="kpi-head"><span>{label}</span><Icon size={18} /></div><strong>{value}</strong><small>{detail}</small></article>;
}

function Legend({ items }) {
  return <ul className="legend">{items.map(([key, label]) => <li key={key}><i style={{ background: decisionTone[key] }} />{label}</li>)}</ul>;
}

function TrendChart({ days }) {
  const keys = ['APPROVED', 'HELD', 'DECLINED', 'INSUFFICIENT_FUNDS'];
  const max = Math.max(1, ...days.map(day => keys.reduce((sum, key) => sum + day[key], 0)));
  const width = 560, height = 190, base = 160, step = width / days.length, bar = step * .58;
  return <figure className="chart"><svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Payment decisions per day for the last 14 days">
    {[0, .5, 1].map(f => <g key={f}><line x1="0" x2={width} y1={base - f * 140} y2={base - f * 140} className="grid-line" /><text x="2" y={base - f * 140 - 4} className="axis">{Math.round(max * f)}</text></g>)}
    {days.map((day, i) => {
      let y = base;
      return <g key={day.day}>{keys.map(key => {
        const h = day[key] / max * 140;
        y -= h;
        return h > 0 && <rect key={key} x={i * step + (step - bar) / 2} y={y} width={bar} height={h} rx="2" fill={decisionTone[key]}><title>{`${day.day} · ${states[key]}: ${day[key]}`}</title></rect>;
      })}<text x={i * step + step / 2} y={height - 12} textAnchor="middle" className="axis">{day.day.slice(8)}</text></g>;
    })}
  </svg><Legend items={keys.map(key => [key, states[key]])} /></figure>;
}

function RiskHistogram({ bins, threshold }) {
  const keys = ['APPROVED', 'HELD', 'DECLINED'];
  const max = Math.max(1, ...bins.map(bin => keys.reduce((sum, key) => sum + bin[key], 0)));
  const width = 560, height = 190, base = 160, step = width / bins.length;
  return <figure className="chart"><svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Distribution of risk scores">
    <line x1="0" x2={width} y1={base} y2={base} className="grid-line" />
    {bins.map((bin, i) => {
      let y = base;
      return <g key={bin.from}>{keys.map(key => {
        const h = bin[key] / max * 140;
        y -= h;
        return h > 0 && <rect key={key} x={i * step + 3} y={y} width={step - 6} height={h} rx="2" fill={decisionTone[key]}><title>{`Risk ${bin.from.toFixed(1)}–${bin.to.toFixed(1)} · ${states[key]}: ${bin[key]}`}</title></rect>;
      })}<text x={i * step + step / 2} y={height - 12} textAnchor="middle" className="axis">{bin.from.toFixed(1)}</text></g>;
    })}
    <line x1={threshold * width} x2={threshold * width} y1="12" y2={base} className="threshold-line" />
    <text x={threshold * width + 5} y="22" className="axis strong">Block threshold {threshold}</text>
  </svg><Legend items={keys.map(key => [key, states[key]])} /></figure>;
}

function CommandCenter({ overview, openEvent, openCustomer, refreshedAt, live, setLive, refresh }) {
  const o = overview;
  const reasonMax = Math.max(1, ...o.reasons.map(item => item.count));
  const openCases = o.cases.OPEN + o.cases.IN_REVIEW;
  return <div className="analyst-layout">
    <section className="command-hero">
      <div><span className="model-label"><Radio size={16} /> Live fraud command center</span><h2>Real-time payment defense</h2>
        <p>Every customer transfer is scored by the frozen hybrid engine before money moves.</p></div>
      <div className="hero-side">
        <span className={`live-dot ${live ? 'on' : ''}`}>{live ? 'Live · refresh every 5 s' : 'Paused'}</span>
        <small>Updated {clock.format(refreshedAt)}</small>
        <div className="actions"><button className="button light small" onClick={() => setLive(!live)}>{live ? <><Pause size={15} /> Pause</> : <><Play size={15} /> Resume</>}</button><button className="button light small" onClick={refresh}><RefreshCw size={15} /> Refresh</button></div>
        <small>Model <code>{o.model.version}</code> · threshold {o.model.threshold}</small>
      </div>
    </section>
    <div className="kpi-grid">
      <Kpi Icon={Activity} label="Payments screened" value={o.decided.toLocaleString('en-US')} detail={`${o.lastHour} in the last hour`} />
      <Kpi Icon={TrendingUp} label="Approved volume" value={usd(o.byStatus.APPROVED.cents)} detail={`${o.byStatus.APPROVED.count} completed payments`} tone="good" />
      <Kpi Icon={ShieldCheck} label="Money protected" value={usd(o.byStatus.DECLINED.cents)} detail={`${o.byStatus.DECLINED.count} blocked attempts`} tone="bad" />
      <Kpi Icon={Clock} label="Held for review" value={usd(o.byStatus.HELD.cents)} detail={`${o.byStatus.HELD.count} paused payments`} tone="warn" />
      <Kpi Icon={Gauge} label="Intervention rate" value={percent1(o.interventionRate)} detail={`Block rate ${percent1(o.blockRate)}`} />
      <Kpi Icon={Cpu} label="Average risk" value={o.averageRisk == null ? '—' : o.averageRisk.toFixed(3)} detail={o.averageLatencyMs == null ? 'No scored payments yet' : `${o.averageLatencyMs.toFixed(2)} ms average scoring`} />
      <Kpi Icon={Siren} label="Open investigations" value={openCases} detail={`${o.reported} reported by customers · ${o.takeovers} takeovers`} tone={openCases ? 'warn' : ''} />
      <Kpi Icon={Lock} label="Locked sign-ins" value={`${o.sessions.locked} / ${o.sessions.total}`} detail={`${o.accounts.total} customers · ${usd(o.accounts.balance)} held`} />
    </div>
    <div className="chart-grid">
      <section className="panel padded"><div className="card-head"><h2>Decisions, last 14 days</h2><BarChart3 size={18} /></div><TrendChart days={o.days} /></section>
      <section className="panel padded"><div className="card-head"><h2>Risk score distribution</h2><Gauge size={18} /></div><RiskHistogram bins={o.histogram} threshold={o.model.threshold} /></section>
    </div>
    <div className="ops-grid">
      <section className="panel padded queue"><div className="card-head"><h2>Priority queue</h2><span className="pill">{o.queue.length} open</span></div>
        <p className="muted">Customer-reported cases first, then the highest risk, then the oldest.</p>
        {o.queue.length ? <ul className="queue-list">{o.queue.map(item => <li key={item.id}><button onClick={() => openEvent(item)}>
          <span className={`queue-flag ${item.response === 'unrecognized' ? 'reported' : item.status === 'DECLINED' ? 'blocked' : 'held'}`}>{item.response === 'unrecognized' ? <AlertTriangle size={16} /> : <ShieldCheck size={16} />}</span>
          <span className="payment-name"><strong>{item.label} · {usd(item.cents)}</strong><small>@{item.source} · {caseNames[item.case_status]} · waiting {since(item.ageMinutes)}{item.response === 'unrecognized' ? ' · customer says not them' : ''}</small></span>
          <RiskMeter value={item.risk.risk} /><ChevronRight size={16} /></button></li>)}</ul> : <Empty Icon={Check} title="Queue is clear">No open investigations right now.</Empty>}
      </section>
      <div className="side-stack">
        <section className="panel padded"><div className="card-head"><h2>Top risk signals</h2><Zap size={18} /></div>
          {o.reasons.length ? <ul className="bar-list">{o.reasons.map(item => <li key={item.reason}><span>{item.reason}</span><b>{item.count}</b><i style={{ width: `${item.count / reasonMax * 100}%` }} /></li>)}</ul> : <p className="muted">Signals appear when payments are held or blocked.</p>}
        </section>
        <section className="panel padded"><div className="card-head"><h2>Wallets to watch</h2><Eye size={18} /></div>
          {o.wallets.length ? <ul className="watch-list">{o.wallets.map(entry => <li key={entry.wallet}><button onClick={() => openCustomer(entry.wallet)}>
            <span className="payment-name"><strong>@{entry.wallet}</strong><small>{entry.blocked} blocked · {entry.held} held · {entry.payments} payments</small></span><RiskMeter value={entry.maxRisk} /></button></li>)}</ul> : <p className="muted">No wallet has a held or blocked payment.</p>}
        </section>
      </div>
    </div>
  </div>;
}


function AccountAction({ account, action, onClose, onDone }) {
  const [value, setValue] = useState('');
  const [error, setError] = useState('');
  const [working, setWorking] = useState(false);
  const reference = useRef(crypto.randomUUID());
  async function submit(event) {
    event.preventDefault(); setWorking(true); setError('');
    try {
      if (action === 'password') await api(`analyst/accounts/${account.username}/password`, { password: value }, 'PUT');
      else if (action === 'credit') await api('analyst/credits', { username: account.username, amount: value, key: reference.current });
      else await api(`analyst/accounts/${account.username}/lock`, {});
      await onDone(action === 'password' ? 'Password updated.' : action === 'credit' ? 'Wallet credit posted.' : 'All sign-ins for this wallet were locked.');
    } catch (err) { setError(err.message); }
    finally { setWorking(false); }
  }
  const title = { password: 'Set password', credit: 'Credit wallet', lock: 'Lock all sign-ins' }[action];
  return <Modal title={`${title} for @${account.username}`} onClose={working ? () => {} : onClose}><form className="form" onSubmit={submit}>
    {action === 'password' && <label>New password<input type="password" autoComplete="new-password" required minLength={12} maxLength={128} value={value} onChange={e => setValue(e.target.value)} /><small>Use at least 12 characters. This signs the customer out of existing sessions.</small></label>}
    {action === 'credit' && <label>Amount in USD<input inputMode="decimal" required value={value} onChange={e => setValue(e.target.value)} /><small>Current balance {usd(account.balance)}</small></label>}
    {action === 'lock' && <Notice bad>Every active sign-in for {account.name} will stop working immediately, and any transfer from those sessions will be blocked. The customer must sign in again.</Notice>}
    {error && <Notice bad>{error}</Notice>}
    <div className="actions"><button className={`button ${action === 'lock' ? 'danger-solid' : 'primary'}`} disabled={working}>{working ? 'Saving…' : action === 'lock' ? 'Lock sign-ins' : 'Save'}</button><button type="button" className="button quiet" disabled={working} onClick={onClose}>Cancel</button></div>
  </form></Modal>;
}

function CustomerProfile({ username, onClose, openEvent }) {
  const [profile, setProfile] = useState(null);
  const [tab, setTab] = useState('payments');
  const [action, setAction] = useState(null);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  const load = () => api(`analyst/accounts/${username}`).then(setProfile).catch(err => setError(err.message));
  useEffect(() => { load(); }, [username]);
  const s = profile?.stats;
  return <Modal title="Customer profile" onClose={onClose} wide>
    <div className="form">
      {error && <Notice bad>{error}</Notice>}{notice && <Notice>{notice}</Notice>}
      {!profile ? <p role="status">Loading customer…</p> : <>
        <div className="profile-head"><Avatar initials={profile.wallet.initials} /><div><h3>{profile.wallet.name}</h3><small>@{profile.wallet.id} · {profile.account.awaiting_password ? 'Password needed' : 'Access enabled'} · customer since {calendar.format(profile.wallet.created)}</small></div><strong className="profile-balance">{usd(profile.wallet.balance)}</strong></div>
        <div className="mini-stats">{[['Sent', usd(s.sent)], ['Received', usd(s.received)], ['Blocked', s.blocked], ['Held', s.held], ['Open cases', s.openCases], ['Highest risk', s.maxRisk == null ? '—' : s.maxRisk.toFixed(3)], ['Active sign-ins', s.activeSessions]].map(([label, value]) => <div key={label}><span>{label}</span><strong>{value}</strong></div>)}</div>
        <div className="actions"><button className="button secondary" onClick={() => setAction('credit')}><CreditCard size={16} /> Credit wallet</button><button className="button secondary" onClick={() => setAction('password')}>{profile.account.awaiting_password ? 'Set password' : 'Reset password'}</button><button className="button quiet danger" onClick={() => setAction('lock')} disabled={!s.activeSessions}><Lock size={16} /> Lock all sign-ins</button></div>
        <div className="segmented compact">{[['payments', `Payments (${profile.payments.length})`], ['sessions', `Sign-ins (${profile.sessions.length})`]].map(([id, label]) => <button key={id} aria-pressed={tab === id} onClick={() => setTab(id)}>{label}</button>)}</div>
        {tab === 'payments' && (profile.payments.length ? <div className="table-scroll"><table><thead><tr><th>Payment</th><th>Amount</th><th>Status</th><th>Risk</th><th /></tr></thead><tbody>{profile.payments.map(row => <tr key={row.id}><td><strong>{row.channel === 'LEDGER_CREDIT' ? 'Wallet credit' : row.direction === 'in' ? `From @${row.source}` : row.label}</strong><small>{calendar.format(row.at)} · {clock.format(row.at)}</small></td><td className={row.direction === 'in' ? 'positive' : ''}>{row.direction === 'in' ? '+' : ''}{usd(row.cents)}</td><td><Status value={row.status} /></td><td><RiskMeter value={row.risk.risk} /></td><td>{row.direction === 'out' && row.channel !== 'LEDGER_CREDIT' && <button className="link-button" onClick={() => openEvent({ ...row, source: profile.wallet.id })}>Open <ChevronRight size={15} /></button>}</td></tr>)}</tbody></table></div> : <Empty title="No payments yet">This customer has not made or received a payment.</Empty>)}
        {tab === 'sessions' && (profile.sessions.length ? <div className="table-scroll"><table><thead><tr><th>Signed in</th><th>Location</th><th>IP address</th><th>Device</th><th>Status</th></tr></thead><tbody>{profile.sessions.map(row => <tr key={row.session}><td>{calendar.format(row.at)} · {clock.format(row.at)}</td><td><SignInPlace row={row} /></td><td><code>{row.ip || '—'}</code></td><td><code>{row.device}</code></td><td>{row.frozen ? <span className="status declined"><i />Locked</span> : row.verified ? <span className="status approved"><i />Verified</span> : 'Unverified'}</td></tr>)}</tbody></table></div> : <Empty title="No sign-ins">The customer has not signed in yet.</Empty>)}
      </>}
    </div>
    {action && profile && <AccountAction account={{ username: profile.wallet.id, name: profile.wallet.name, balance: profile.wallet.balance }} action={action} onClose={() => setAction(null)} onDone={async message => { setAction(null); setNotice(message); await load(); }} />}
  </Modal>;
}

function AccountManager({ openCustomer }) {
  const [accounts, setAccounts] = useState(null);
  const [target, setTarget] = useState(null);
  const [search, setSearch] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const load = () => api('analyst/accounts').then(setAccounts);
  useEffect(() => { load().catch(err => setError(err.message)); }, []);
  const rows = (accounts || []).filter(account => `${account.name} ${account.username}`.toLowerCase().includes(search.trim().toLowerCase()));
  const total = (accounts || []).reduce((sum, account) => sum + account.balance, 0);
  return <section className="panel padded"><div className="card-head"><div><h2>Customer accounts</h2><p className="muted">{accounts ? `${accounts.length} customers · ${usd(total)} in customer wallets` : 'Manage wallet credits and customer access.'}</p></div><Users size={20} /></div>
    {notice && <Notice>{notice}</Notice>}{error && <Notice bad>{error}</Notice>}
    <div className="filters"><label>Search customers<input placeholder="Name or username" value={search} onChange={e => setSearch(e.target.value)} /></label></div>
    {!accounts ? <p role="status">Loading accounts…</p> : !rows.length ? <Empty title="No matching customers">Customers appear here after registration.</Empty> : <div className="table-scroll"><table><thead><tr><th>Customer</th><th>Balance</th><th>Access</th><th>Actions</th></tr></thead><tbody>{rows.map(account => <tr key={account.username}><td><button className="customer-link" onClick={() => openCustomer(account.username)}><strong>{account.name}</strong><small>@{account.username}</small></button></td><td>{usd(account.balance)}</td><td>{account.awaiting_password ? <span className="status held"><i />Password needed</span> : <span className="status approved"><i />Enabled</span>}</td><td><div className="actions"><button className="link-button" onClick={() => openCustomer(account.username)}>View profile</button><button className="link-button" onClick={() => { setNotice(''); setTarget({ account, action: 'password' }); }}>{account.awaiting_password ? 'Set password' : 'Reset password'}</button><button className="link-button" onClick={() => { setNotice(''); setTarget({ account, action: 'credit' }); }}>Credit wallet</button></div></td></tr>)}</tbody></table></div>}
    {target && <AccountAction account={target.account} action={target.action} onClose={() => setTarget(null)} onDone={async message => { setTarget(null); setNotice(message); await load(); }} />}
  </section>;
}

function AuditLog() {
  const [rows, setRows] = useState(null);
  const [error, setError] = useState('');
  useEffect(() => { api('analyst/audit').then(setRows).catch(err => setError(err.message)); }, []);
  return <section className="panel padded"><div className="card-head"><div><h2>Administrator audit log</h2><p className="muted">Every credit, password change, session lock and case decision, newest first.</p></div><ScrollText size={20} /></div>
    {error && <Notice bad>{error}</Notice>}
    {!rows ? <p role="status">Loading audit log…</p> : !rows.length ? <Empty Icon={ScrollText} title="No administrator actions yet">Actions you take in this workspace will be recorded here.</Empty> : <div className="table-scroll"><table><thead><tr><th>Time</th><th>Administrator</th><th>Action</th><th>Target</th><th>Detail</th></tr></thead><tbody>{rows.map((row, i) => <tr key={`${row.at}-${i}`}><td>{calendar.format(row.at)} · {clock.format(row.at)}</td><td>@{row.actor}</td><td><span className="pill">{auditNames[row.action] || row.action}</span></td><td><code>{row.target.length > 20 ? `${row.target.slice(0, 8)}…` : row.target}</code></td><td>{row.detail}</td></tr>)}</tbody></table></div>}
  </section>;
}

function exportCsv(rows) {
  const cell = value => `"${String(value ?? '').replaceAll('"', '""')}"`;
  const lines = [['reference', 'time_utc', 'wallet', 'recipient', 'amount_usd', 'status', 'risk', 'case_status', 'customer_response', 'reasons'].join(',')]
    .concat(rows.map(row => [row.id, new Date(row.at).toISOString(), row.source, row.label, (row.cents / 100).toFixed(2), row.status,
      row.risk.risk ?? '', row.case_status ?? '', row.response ?? '', (row.risk.reasons || []).join('; ')].map(cell).join(',')));
  const link = document.createElement('a');
  link.href = URL.createObjectURL(new Blob([lines.join('\n')], { type: 'text/csv' }));
  link.download = `clearline-payments-${new Date().toISOString().slice(0, 10)}.csv`;
  link.click();
  URL.revokeObjectURL(link.href);
}

function PaymentsView({ data, cases, openEvent }) {
  const [search, setSearch] = useState('');
  const [status, setStatus] = useState('');
  const [band, setBand] = useState('');
  const [caseFilter, setCaseFilter] = useState('');
  const [sort, setSort] = useState('newest');
  const query = search.trim().toLowerCase();
  const rows = data.events.filter(item => (!cases || item.case_status) && (!status || item.status === status)
    && (!caseFilter || item.case_status === caseFilter || (caseFilter === 'reported' && item.response === 'unrecognized'))
    && (!band || (Number.isFinite(item.risk.risk) && item.risk.risk >= Number(band)))
    && `${item.label} ${item.source} ${item.id}`.toLowerCase().includes(query))
    .sort((a, b) => sort === 'risk' ? (b.risk.risk ?? 2) - (a.risk.risk ?? 2) : sort === 'amount' ? b.cents - a.cents : b.at - a.at);
  const caseCounts = data.events.reduce((counts, item) => {
    if (item.case_status) counts[item.case_status] = (counts[item.case_status] || 0) + 1;
    if (item.response === 'unrecognized') counts.reported = (counts.reported || 0) + 1;
    return counts;
  }, {});
  return <>
    <div className="statistics">{Object.entries(states).map(([id, label]) => <button className={`panel padded stat-button ${status === id ? 'active' : ''}`} key={id} onClick={() => setStatus(status === id ? '' : id)}><span className="muted">{label}</span><strong>{data.totals[id] || 0}</strong></button>)}</div>
    <section className="panel padded"><div className="card-head"><h2>{cases ? 'Investigations' : 'Monitored payments'}</h2><button className="button quiet small" onClick={() => exportCsv(rows)} disabled={!rows.length}><Download size={15} /> Export CSV</button></div>
      {cases && <div className="chips">{[['', 'All cases'], ['OPEN', 'Open'], ['IN_REVIEW', 'In review'], ['RESOLVED', 'Resolved'], ['reported', 'Reported by customer']].map(([id, label]) => <button key={id || 'all'} aria-pressed={caseFilter === id} onClick={() => setCaseFilter(id)}>{label}{id && <b>{caseCounts[id] || 0}</b>}</button>)}</div>}
      <div className="filters"><label>Search payments<input placeholder="Recipient, wallet ID or reference" value={search} onChange={e => setSearch(e.target.value)} /></label>
        <label>Payment status<select value={status} onChange={e => setStatus(e.target.value)}><option value="">All statuses</option>{Object.entries(states).map(([id, label]) => <option key={id} value={id}>{label}</option>)}</select></label>
        <label>Risk<select value={band} onChange={e => setBand(e.target.value)}><option value="">Any risk</option><option value="0.3">0.30 and above</option><option value="0.455">Above block threshold</option><option value="0.8">0.80 and above</option></select></label>
        <label>Sort by<select value={sort} onChange={e => setSort(e.target.value)}><option value="newest">Newest first</option><option value="risk">Highest risk</option><option value="amount">Largest amount</option></select></label></div>
      <p className="muted result-count">{rows.length} of {data.events.length} payments</p>
      {rows.length ? <div className="table-scroll"><table><thead><tr><th>Payment</th><th>Wallet</th><th>Amount</th><th>Status</th>{cases && <th>Case</th>}<th>Risk</th><th>Main signal</th><th>Details</th></tr></thead><tbody>{rows.map(event => <tr key={event.id} className={event.response === 'unrecognized' ? 'flagged-row' : ''}><td><strong>{event.label}</strong><small>{calendar.format(event.at)} · {clock.format(event.at)}</small></td><td>@{event.source}</td><td>{usd(event.cents)}</td><td><Status value={event.status} /></td>{cases && <td>{caseNames[event.case_status]}{event.response === 'unrecognized' && <small className="bad-text">Customer: not me</small>}</td>}<td><RiskMeter value={event.risk.risk} /></td><td className="reason-cell">{event.risk.reasons?.[0] || '—'}</td><td><button className="link-button" onClick={() => openEvent(event)}>Open <ChevronRight size={15} /></button></td></tr>)}</tbody></table></div> : <Empty Icon={Search} title="No matching payments">Try a different search or filter.</Empty>}
    </section>
  </>;
}

function Analyst() {
  const [data, setData] = useState(null);
  const [overview, setOverview] = useState(null);
  const [view, setView] = useState('overview');
  const [selected, setSelected] = useState(null);
  const [customer, setCustomer] = useState(null);
  const [scenario, setScenario] = useState(null);
  const [busy, setBusy] = useState(false);
  const [live, setLive] = useState(true);
  const [refreshedAt, setRefreshedAt] = useState(Date.now());
  const [error, setError] = useState('');
  const load = () => Promise.all([api('analyst'), api('analyst/overview')]).then(([analyst, summary]) => {
    setData(analyst); setOverview(summary); setRefreshedAt(Date.now()); setError('');
  });
  useEffect(() => { load().catch(err => setError(err.message)); }, []);
  useEffect(() => {
    if (!live) return undefined;
    const timer = window.setInterval(() => load().catch(() => {}), 5000);
    return () => window.clearInterval(timer);
  }, [live]);
  async function run() {
    setBusy(true); setError('');
    try { setScenario(await api('scenario', {})); }
    catch (err) { setError(err.message); }
    finally { setBusy(false); }
  }
  async function lock(entry) {
    setError('');
    try { await api('sessions/lock', { wallet: entry.wallet, session: entry.session }); await load(); }
    catch (err) { setError(err.message); }
  }
  const openCases = overview ? overview.cases.OPEN + overview.cases.IN_REVIEW : 0;
  const tabs = [['overview', 'Command center', LayoutGrid], ['payments', 'Payments', Activity], ['cases', 'Investigations', Siren, openCases],
    ['accounts', 'Customers', Users], ['sessions', 'Sign-ins', Lock], ['model', 'AI models', Cpu], ['exercise', 'Risk exercise', FlaskConical],
    ['compare', 'Compare decisions', Gauge], ['audit', 'Audit log', ScrollText]];
  return <div className="analyst-layout">
    <div className="segmented admin-tabs" aria-label="Administration views">{tabs.map(([id, label, Icon, badge]) => <button key={id} aria-pressed={view === id} onClick={() => setView(id)}><Icon size={15} /> {label}{badge > 0 && <b>{badge}</b>}</button>)}</div>
    {error && <Notice bad>{error}</Notice>}
    {!data || !overview ? <section className="panel padded"><p role="status">Loading analyst workspace…</p></section> : <>
      {view === 'overview' && <CommandCenter overview={overview} openEvent={setSelected} openCustomer={setCustomer} refreshedAt={refreshedAt} live={live} setLive={setLive} refresh={() => load().catch(err => setError(err.message))} />}
      {['payments', 'cases'].includes(view) && <PaymentsView key={view} data={data} cases={view === 'cases'} openEvent={setSelected} />}
      {view === 'sessions' && <section className="panel padded"><h2>Wallet sign-ins</h2><p className="muted">Locking a session prevents it from approving more payments.</p><div className="table-scroll"><table><thead><tr><th>Wallet</th><th>Signed in</th><th>Location</th><th>IP address</th><th>Device</th><th>Status</th><th>Action</th></tr></thead><tbody>{data.sessions.map(entry => <tr key={`${entry.wallet}-${entry.session}`}><td><button className="customer-link" onClick={() => setCustomer(entry.wallet)}>@{entry.wallet}</button></td><td>{calendar.format(entry.at)} · {clock.format(entry.at)}</td><td><SignInPlace row={entry} /></td><td><code>{entry.ip || '—'}</code></td><td><code>{entry.device}</code></td><td>{entry.frozen ? <span className="status declined"><i />Locked</span> : entry.verified ? <span className="status approved"><i />Verified</span> : 'Unverified'}</td><td>{!entry.frozen && <button className="link-button" onClick={() => lock(entry)}>Lock session</button>}</td></tr>)}</tbody></table></div></section>}
      {view === 'compare' && <Compare />}
      {view === 'model' && <ModelDashboard model={data.model} />}
      {view === 'accounts' && <AccountManager openCustomer={setCustomer} />}
      {view === 'audit' && <AuditLog />}
      {view === 'exercise' && <section className="panel padded exercise"><FlaskConical size={26} /><h2>Account takeover scenario</h2><p className="muted">Replay a suspicious sign-in, a small purchase, and an attempted $1,200 transfer through the active scoring engine. Customer accounts and balances stay separate from this exercise.</p><button className="button primary" onClick={run} disabled={busy}>{busy ? 'Calculating decisions…' : 'Run scenario'} <ArrowRight size={16} /></button>
        {scenario && <div className="scenario-results"><div className="card-head"><h3>{scenario.frozen ? 'Suspicious sign-in locked' : 'Scenario completed'}</h3><strong>Ending balance {usd(scenario.balance)}</strong></div><div className="alert-list">{scenario.steps.map(step => <article key={step.id} className="alert"><div className="card-head"><div className="payment-name"><strong>{step.label}</strong><small>{clock.format(step.at)} Cairo · {usd(step.cents)}</small></div><Status value={step.status} /></div>{step.explanation ? <details><summary>Explain this decision</summary><RiskScore result={step.risk} />{step.risk.reasons.length > 0 && <ul className="reason-list">{step.risk.reasons.map(reason => <li key={reason}>{reason}</li>)}</ul>}<h3>Top SHAP factors</h3><ul className="reason-list">{step.explanation.contributions.slice(0, 3).map(({ feature, value }) => <li key={feature}>{readableFeature[feature] || feature} · {value > 0 ? '+' : ''}{value.toFixed(3)}</li>)}</ul></details> : <small>{step.risk.reasons[0]}</small>}</article>)}</div></div>}</section>}
    </>}
    {selected && <CaseDetails key={selected.id} event={selected} close={() => setSelected(null)} refresh={load} />}
    {customer && <CustomerProfile key={customer} username={customer} onClose={() => setCustomer(null)} openEvent={event => { setCustomer(null); setSelected(event); }} />}
  </div>;
}

function AuthScreen({ onSignedIn, loading, startupError, retry }) {
  const [registration, setRegistration] = useState(false);
  const [working, setWorking] = useState(false);
  const [error, setError] = useState('');
  async function submit(event) {
    event.preventDefault(); setWorking(true); setError('');
    const fields = Object.fromEntries(new FormData(event.currentTarget));
    try {
      fields.location = await browserLocation();
      const { account } = await api(registration ? 'auth/register' : 'auth/login', fields);
      onSignedIn(account);
    } catch (err) { setError(err.message); }
    finally { setWorking(false); }
  }
  return <main className="auth-layout">
    <section className="auth-brand">
      <div className="brand"><span><Wallet size={23} strokeWidth={1.8} /></span>Clearline</div>
      <div><span className="auth-mark"><ShieldCheck size={32} /></span><h1>Your money.<br />Your wallet.</h1><p>Send money, track your activity, and get an alert when a payment needs your attention.</p></div>
    </section>
    <section className="auth-content">
      <div className="auth-card">
        <h2>{registration ? 'Create an account' : 'Sign in to Clearline'}</h2>
        <p className="muted">{registration ? 'Choose a username people can use to send you money.' : 'Enter your username and password to continue.'}</p>
        {startupError ? <><Notice bad>{startupError}</Notice><button className="button primary" onClick={retry}>Try again</button></> : loading ? <p role="status">Checking your sign-in…</p> : <>
          <form className="form auth-form" onSubmit={submit} key={registration ? 'register' : 'login'}>
            {registration && <label>Full name<input required name="name" autoComplete="name" minLength={2} maxLength={60} /></label>}
            <label>Username<input required name="username" autoComplete="username" autoCapitalize="none" spellCheck={false} maxLength={32} /></label>
            <label>Password<input required name="password" type="password" autoComplete={registration ? 'new-password' : 'current-password'} minLength={registration ? 12 : undefined} maxLength={128} />{registration && <small>At least 12 characters.</small>}</label>
            {error && <Notice bad>{error}</Notice>}
            <small className="muted">To protect your account, your browser will ask to share your location when you sign in. Only your country and nearest city are kept; you can decline.</small>
            <button className="button primary" disabled={working}>{working ? 'Please wait…' : registration ? 'Create account' : 'Sign in'} <ArrowRight size={17} /></button>
          </form>
          <button className="link-button" onClick={() => { setRegistration(!registration); setError(''); }}>{registration ? 'Already have an account? Sign in' : 'Create an account'}</button>
        </>}
      </div>
    </section>
  </main>;
}

function Portal({ account, signOut }) {
  const admin = account.role === 'admin';
  const [data, setData] = useState(null);
  const [page, setPage] = useState(admin ? 'analyst' : 'home');
  const [send, setSend] = useState(null);
  const [help, setHelp] = useState(false);
  const [filter, setFilter] = useState('all');
  const [error, setError] = useState('');
  const refresh = () => api('wallet').then(setData);
  const load = () => { setError(''); refresh().catch(err => setError(err.message)); };
  useEffect(() => { if (!admin) load(); }, [admin]);
  const active = data?.wallet;
  const contacts = data?.contacts || [];
  const rows = data?.payments || [];
  const alerts = rows.filter(row => row.alerted);
  const unresolved = alerts.filter(row => !row.response).length;
  const navigate = destination => { setPage(destination); setFilter('all'); };
  const titles = { home: 'Wallet overview', activity: 'Activity', alerts: 'Security alerts', analyst: 'Administration' };
  const menu = admin ? [{ id: 'analyst', label: 'Fraud operations', Icon: ShieldCheck }] : navigation;
  async function logout() {
    try { await api('auth/logout', {}); signOut(); }
    catch (err) { setError(err.message); }
  }

  return <div className="app-shell">
    <aside className="sidebar">
      <button className="brand" onClick={() => navigate(admin ? 'analyst' : 'home')}><span><Wallet size={23} strokeWidth={1.8} /></span>Clearline</button>
      <nav aria-label="Main navigation" className={admin ? 'staff-nav' : ''}>{menu.map(({ id, label, Icon }) => <button key={id} className={id === page ? 'selected' : ''} aria-current={id === page ? 'page' : undefined} onClick={() => navigate(id)}><Icon size={19} /><span>{label}</span>{id === 'alerts' && unresolved > 0 && <i>{unresolved}</i>}</button>)}</nav>
      <div className="rail-footer"><button onClick={() => setHelp(true)}><CircleHelp size={19} /> <span>Help &amp; information</span></button></div>
    </aside>
    <div className="main-shell">
      <header className="topbar"><span className="topbar-label">{admin ? 'Fraud operations' : 'Personal wallet'}</span><div className="top-actions">
        {!admin && <button className="icon-button bell" aria-label={unresolved ? `Security alerts, ${unresolved} unread` : 'Security alerts'} onClick={() => navigate('alerts')}><Bell size={19} />{unresolved > 0 && <i />}</button>}
        <div className="account-chip"><Avatar initials={admin ? 'AD' : active?.initials || account.name[0]} /><span><strong>{account.name}</strong><small>@{account.username}</small></span></div>
        <button className="icon-button" onClick={logout} aria-label="Sign out" title="Sign out"><LogOut size={18} /></button>
      </div></header>
      <main id="main-content" className="main-content">
        <div className="page-heading"><div><h1>{titles[page]}</h1><p>{page === 'home' ? 'See your balance, send money, and keep track of your wallet.' : page === 'activity' ? 'See money you sent, received, and payments that need attention.' : page === 'alerts' ? 'Check anything unusual happening in your wallet.' : 'Review risky payments, check sign-ins, and investigate cases.'}</p></div>{active && page === 'activity' && <button className="button primary" onClick={() => setSend('')}><Send size={17} /> Send money</button>}</div>
        {admin ? <>{error && <Notice bad>{error}</Notice>}<Analyst /></> : error ? <section className="panel padded"><Notice bad>{error}</Notice><button className="button secondary" onClick={load}>Try again</button></section> : !active ? <section className="panel padded"><p role="status">Loading your wallet…</p></section> : <>
          {page === 'home' && <WalletHome wallet={active} contacts={contacts} rows={rows} openSend={setSend} navigate={navigate} unresolved={unresolved} />}
          {page === 'activity' && <section className="panel recent"><div className="card-head padded"><h2>Payments</h2><label className="filter-inline">Show<select value={filter} onChange={e => setFilter(e.target.value)}><option value="all">All activity</option><option value="sent">Sent and attempted</option><option value="received">Received</option></select></label></div><PaymentList wallet={active} rows={rows.filter(row => filter === 'all' || (filter === 'received' ? row.destination === active.id : row.source === active.id))} /></section>}
          {page === 'alerts' && <Alerts rows={alerts} refresh={refresh} />}
        </>}
        <footer>Clearline Wallet <span>·</span> {admin ? 'Administration' : 'USD account'}</footer>
      </main>
    </div>
    {send !== null && active && <SendDialog wallet={active} initial={send} onClose={() => setSend(null)} onSuccess={refresh} />}
    {help && <Modal title="Help and information" onClose={() => setHelp(false)}><div className="form"><p>{admin ? 'Use Payments to see recent decisions and Investigations to review items that need attention.' : 'Use a recipient’s username to send money. Open Activity for receipts, or Security alerts to respond to a payment we paused or blocked.'}</p><button className="button secondary" onClick={() => setHelp(false)}>Close</button></div></Modal>}
  </div>;
}

function App() {
  const [account, setAccount] = useState(undefined);
  const [error, setError] = useState('');
  const load = () => { setError(''); api('account').then(result => setAccount(result.account)).catch(err => setError(err.message)); };
  useEffect(() => {
    const signedOut = () => setAccount(null);
    window.addEventListener('clearline-signed-out', signedOut);
    load();
    return () => window.removeEventListener('clearline-signed-out', signedOut);
  }, []);
  return account ? <Portal key={account.username} account={account} signOut={() => setAccount(null)} /> :
    <AuthScreen onSignedIn={setAccount} loading={account === undefined && !error} startupError={error} retry={load} />;
}

createRoot(document.getElementById('root')).render(<App />);
