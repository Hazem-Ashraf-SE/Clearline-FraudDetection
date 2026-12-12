"""Real-time scoring and authorization for the local fintech wallet."""
from contextlib import asynccontextmanager
import asyncio
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from secrets import token_urlsafe
from time import perf_counter
from uuid import uuid4
from zoneinfo import ZoneInfo
import json
import logging
import os
import sqlite3

import joblib
import numpy as np
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from xgboost import DMatrix

from app.activity import customer_explanation, iso_time, linked_failures, log_activity, login_signals, router
from app.api_docs import router as docs_router
from app.credentials import ANALYST_KEY_ENV, GATEWAY_KEY_ENV, load_service_credential, require_service_credentials
from app.lab import create_lab_router
from app import shadow, shadow_transport
from app.monitor import router as monitor_router
from app.schemas import CustomerPayment, CustomerVerification, LoginRequest, ScoreResponse, TransactionRequest, WalletRequest
from app.security import (
    LimitRequestBody, RequestBudget, SecurityHeaders, SharedRequestBudget, customer_budget, customer_wallet,
    analyst_only, device_hint, event_reader, gateway_only, get_wallet, mask_ip,
)
from app.storage import GatewayStore
from src.features import AUTH_FEATURE_ORDER, FEATURE_ORDER, UserState, can_learn, utc
from src.model_artifacts import load_artifacts
from src.risk_engine import MODEL_DIR, SHAP_LABELS, score_transaction
from src.fraud_detection.serving_policy import apply_safeguards, identity as serving_identity

DEFAULT_DB = Path(__file__).resolve().parent.parent / "data" / "datasets" / "gateway.db"
logger = logging.getLogger(__name__)


def load_models(state, directory):
    raw, version = load_artifacts(directory, allow_legacy=os.environ.get("FRAUD_ALLOW_LEGACY_MODELS") == "1")
    order = json.loads(raw["feature_order.json"])
    if order not in (FEATURE_ORDER, AUTH_FEATURE_ORDER):
        raise ValueError("Model feature order does not match serving code")
    state.feature_order = order
    state.xgb = joblib.load(BytesIO(raw["xgb_model.joblib"]))
    state.iso = joblib.load(BytesIO(raw["iso_forest.joblib"]))
    state.booster = state.xgb.get_booster()
    if state.booster.num_features() != len(order) or state.iso.n_features_in_ != len(order):
        raise ValueError("Model dimensions do not match the manifest")
    state.policy = json.loads(raw["decision_policy.json"])
    state.calibration = json.loads(raw["anomaly_calibration.json"])
    state.metrics = json.loads(raw["metrics.json"])
    state.model_version = version
    state.decision_system_identity = serving_identity(directory)[0]
    # Phase 15: exact fast inference path, off unless explicitly enabled (rollback = unset and restart).
    state.fast_scorer = None
    if os.environ.get("FRAUD_FAST_INFERENCE") == "1":
        from src.fraud_detection.fast_scoring import FastScorer
        state.fast_scorer = FastScorer(state.iso)
    logger.info("Fraud inference path: %s", "fast" if state.fast_scorer else "reference")
    threshold = state.policy["block_threshold"]
    probability = state.policy["probability_calibration"]
    if not (0.45 <= threshold <= 1 and np.isfinite(probability["slope"]) and probability["slope"] > 0
            and np.isfinite(probability["intercept"])
            and 0 <= state.calibration["p50"] < state.calibration["p99"] <= 1):
        raise ValueError("Model policy or calibration is invalid")


async def notification_worker(store, stop):
    while not stop.is_set():
        await asyncio.to_thread(store.deliver_notifications)
        try:
            await asyncio.wait_for(stop.wait(), timeout=2)
        except TimeoutError:
            continue


def request_budget(ledger_path):
    limits = {}
    for scope, default in (("gateway", 600), ("analyst", 240), ("customer", 120)):
        name = f"FRAUD_{scope.upper()}_REQUESTS_PER_MINUTE"
        try:
            limits[scope] = int(os.environ.get(name, default))
            if limits[scope] < 1:
                raise ValueError
        except ValueError:
            raise RuntimeError(f"{name} must be a positive integer") from None
    filename = os.environ.get("FRAUD_RATE_LIMIT_DB_PATH")
    if not filename:
        return RequestBudget(limits)
    budget_path = Path(filename).resolve()
    ledger_path = Path(ledger_path).resolve()
    if budget_path == ledger_path or (budget_path.exists() and ledger_path.exists()
                                      and budget_path.samefile(ledger_path)):
        raise RuntimeError("The shared request budget requires a separate SQLite file")
    return SharedRequestBudget(limits, budget_path)


@asynccontextmanager
async def lifespan(app):
    gateway = load_service_credential(GATEWAY_KEY_ENV)
    analyst = load_service_credential(ANALYST_KEY_ENV)
    app.state.require_auth = require_service_credentials()
    if gateway.key and gateway.key == analyst.key:
        raise RuntimeError("Gateway and analyst credentials must be distinct")
    if app.state.require_auth and any(len(credential.key or "") < 32 for credential in (gateway, analyst)):
        raise RuntimeError("Authenticated mode requires two service keys of at least 32 characters")
    app.state.gateway_credential = gateway
    app.state.analyst_credential = analyst
    app.state.local_demo = os.environ.get("FRAUD_LOCAL_DEMO") == "1"
    ledger = os.environ.get("FRAUD_DB_PATH", DEFAULT_DB)
    app.state.budget = request_budget(ledger)
    try:
        load_models(app.state, Path(os.environ.get("FRAUD_MODEL_DIR", MODEL_DIR)))
        app.state.model_ready = True
    except Exception as error:
        logger.error("Fraud model unavailable at startup (%s)", type(error).__name__)
        app.state.model_ready = False
    # Shadow mode only observes scored payments, so it is skipped when serving is unavailable.
    shadow.load(app.state, os.environ.get("FRAUD_SHADOW_GUARD_DIR") if app.state.model_ready else None)
    shadow_transport.load(app.state)
    app.state.store = GatewayStore(ledger)
    app.state.lab_models = {}
    stop = asyncio.Event()
    worker = asyncio.create_task(notification_worker(app.state.store, stop))
    try:
        yield
    finally:
        stop.set()
        await worker
        shadow.close(app.state)          # drain queued shadow evaluations
        shadow_transport.close(app.state)


app = FastAPI(title="Fintech Fraud and Account-Takeover Detection", version="3.0", lifespan=lifespan,
              docs_url=None, redoc_url=None)
app.add_middleware(LimitRequestBody)
app.add_middleware(SecurityHeaders)
app.include_router(router)
app.include_router(docs_router)
app.include_router(monitor_router)


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    # Extra-field locations can also contain arbitrary client text.
    details = []
    for error in exc.errors():
        location = error["loc"][:-1] if error["type"] == "extra_forbidden" else error["loc"]
        details.append({"loc": location, "msg": error["msg"], "type": error["type"]})
    return JSONResponse({"detail": details}, status_code=422)


@app.exception_handler(sqlite3.Error)
async def database_error(request, exc):
    logger.error("Database operation failed (%s)", type(exc).__name__)
    if isinstance(exc, sqlite3.OperationalError):
        return JSONResponse({"detail": "Database temporarily unavailable"}, 503, headers={"Retry-After": "2"})
    return JSONResponse({"detail": "Database operation could not be completed"}, 500)


def notification_data(row):
    result = dict(row)
    answer = result["was_this_you"]
    result["was_this_you"] = bool(answer) if answer is not None else None
    return result


@app.get("/health")
def health(request: Request, response: Response):
    with request.app.state.store.connect() as db:
        tracked = db.execute("SELECT COUNT(*) FROM profiles").fetchone()[0]
    ready = request.app.state.model_ready
    response.status_code = 200 if ready else 503
    return {"status": "ok" if ready else "degraded", "tracked_users": tracked, "model_loaded": ready}


@app.get("/")
def root():
    return {"service": app.title, "docs": "/docs", "health": "/health"}


@app.post("/wallets", status_code=201, dependencies=[Depends(gateway_only)])
def enable_monitoring(body: WalletRequest, request: Request, response: Response):
    token = token_urlsafe(32)
    with request.app.state.store.connect(write=True) as db:
        if get_wallet(db, body.user_id):
            raise HTTPException(409, "Wallet monitoring is already enabled")
        db.execute(
            "INSERT INTO wallets VALUES (?, ?, ?, ?, ?)",
            (body.user_id, int(body.opening_balance * 100), body.home_country, body.timezone,
             sha256(token.encode()).hexdigest()),
        )
        log_activity(db, body.user_id, "monitoring_enabled", "gateway")
    response.headers["Cache-Control"] = "no-store"
    return {"user_id": body.user_id, "monitoring_enabled": True, "wallet_token": token}


@app.post("/wallets/{user_id}/logins", status_code=201, dependencies=[Depends(gateway_only)])
def record_login(user_id: str, body: LoginRequest, request: Request):
    ts = utc(body.timestamp or datetime.now(timezone.utc))
    with request.app.state.store.connect(write=True) as db:
        if not get_wallet(db, user_id):
            raise HTTPException(404, "Monitored wallet was not found")
        known_session = db.execute(
            "SELECT 1 FROM logins WHERE user_id = ? AND session_id = ?", (user_id, body.session_id)
        ).fetchone()
        if known_session:
            raise HTTPException(409, "Login session already exists")
        ip = str(body.ip_address)
        flags, location_change = login_signals(db, user_id, body.country, body.device_id, ip, ts)
        failures = linked_failures(db, user_id, body.device_id, ip, ts)
        if failures >= 3:
            flags.append("Multiple linked failed authentication attempts")
        suspicious = bool((not body.verified and flags) or location_change)
        db.execute(
            "INSERT INTO logins VALUES (?, ?, ?, ?, ?, ?, ?)",
            (user_id, body.session_id, body.country, body.device_id, ip,
             iso_time(ts), body.verified),
        )
        log_activity(db, user_id, "suspicious_login" if suspicious else "login_recorded", "gateway",
                     subject=body.session_id, timestamp=iso_time(ts), signals=flags, country=body.country,
                     ip_prefix=mask_ip(ip), device=device_hint(body.device_id), verified=body.verified)
    return {"session_id": body.session_id, "recorded_at": iso_time(ts), "security_alert": suspicious, "signals": flags}


@app.get("/wallets/{user_id}", dependencies=[Depends(customer_budget)])
def wallet_inbox(user_id: str, request: Request, response: Response, x_wallet_token: str = Header(default="")):
    with request.app.state.store.connect() as db:
        db.execute("BEGIN")
        wallet = customer_wallet(db, user_id, x_wallet_token)
        rows = db.execute(
            "SELECT id, transaction_id, created_at, message, was_this_you FROM notifications "
            "WHERE user_id = ? ORDER BY created_at DESC LIMIT 100", (user_id,),
        ).fetchall()
        response.headers["Cache-Control"] = "no-store"
        return {
            "user_id": user_id, "balance": wallet["balance_cents"] / 100, "monitoring_enabled": True,
            "timezone": wallet["timezone"],
            "notifications": [notification_data(row) for row in rows],
        }


@app.post("/wallets/{user_id}/notifications/{notification_id}/verify", dependencies=[Depends(customer_budget)])
def verify_notification(user_id: str, notification_id: str, body: CustomerVerification,
                        request: Request, x_wallet_token: str = Header(default="")):
    with request.app.state.store.connect(write=True) as db:
        customer_wallet(db, user_id, x_wallet_token)
        row = db.execute(
            "SELECT was_this_you, transaction_id FROM notifications WHERE user_id = ? AND id = ?",
            (user_id, notification_id),
        ).fetchone()
        if row is None:
            raise HTTPException(404, "Notification was not found")
        if row["was_this_you"] is not None and bool(row["was_this_you"]) != body.was_this_you:
            raise HTTPException(409, "A response was already recorded")
        if row["was_this_you"] is None:
            db.execute(
                "UPDATE notifications SET was_this_you = ? WHERE user_id = ? AND id = ?",
                (body.was_this_you, user_id, notification_id),
            )
            log_activity(db, user_id, "transaction_confirmed" if body.was_this_you else "transaction_reported",
                         "customer", subject=row["transaction_id"])
    return {"id": notification_id, "was_this_you": body.was_this_you}


@app.get("/analyst/shadow/summary", dependencies=[Depends(analyst_only)])
def shadow_summary(request: Request, response: Response):
    """Aggregate shadow-mode agreement and latency; contains no customer data."""
    response.headers["Cache-Control"] = "no-store"
    return {**shadow.summary(request.app.state), "transport": shadow_transport.counters(request.app.state)}


@app.get("/analyst/inference", dependencies=[Depends(analyst_only)])
def inference_summary(request: Request, response: Response):
    """Active scoring path and its counters (no transaction data)."""
    response.headers["Cache-Control"] = "no-store"
    state = request.app.state
    scorer = getattr(state, "fast_scorer", None)
    return {"path": "fast" if scorer else "reference", "model_version": getattr(state, "model_version", None),
            "decision_system_identity": getattr(state, "decision_system_identity", None),
            **(scorer.summary() if scorer else {})}


@app.get("/events", dependencies=[Depends(event_reader)])
def recent_events(request: Request, response: Response, limit: int = Query(100, ge=1, le=500),
                  user_id: str | None = None):
    with request.app.state.store.connect() as db:
        where = "WHERE e.user_id = ?" if user_id is not None else ""
        params = (user_id, limit) if user_id is not None else (limit,)
        rows = db.execute(
            "SELECT e.*, c.session_id, c.device_hint, c.ip_prefix, c.linked_failures "
            f"FROM events e LEFT JOIN payment_context c ON c.event_id = e.id {where} ORDER BY e.id DESC LIMIT ?",
            params,
        ).fetchall()
    response.headers["Cache-Control"] = "no-store"
    return [{
        "id": row["id"], "user_id": row["user_id"], "ts": row["occurred_at"],
        "amount": row["amount_cents"] / 100, "channel": row["channel"], "country": row["country"],
        "session_id": row["session_id"], "device_hint": row["device_hint"], "ip_prefix": row["ip_prefix"],
        "linked_failures": row["linked_failures"],
        **json.loads(row["response"]),
    } for row in rows]


def model_details(state, features, *, include_factors=False, channel=None):
    if getattr(state, "fast_scorer", None) is not None:
        result = state.fast_scorer.score(features, state.xgb, state.feature_order, policy=state.policy,
                                         calibration=state.calibration)
    else:
        result = score_transaction(
            features, state.xgb, state.iso, state.feature_order, policy=state.policy, calibration=state.calibration,
        )
    result = apply_safeguards(result, features, channel)
    vector = np.array([[features[f] for f in state.feature_order]])
    # XGBoost returns exact TreeSHAP values followed by the base margin.
    shap = state.booster.predict(DMatrix(vector, nthread=1), pred_contribs=True)
    if shap.shape != (1, len(state.feature_order) + 1) or not np.isfinite(shap).all():
        raise ValueError("The model returned an invalid explanation")
    contributions = shap[0, :-1]
    top_indices = np.argsort(-np.abs(contributions))[:4]
    top_shap = [{
        "feature": state.feature_order[i], "value": float(features[state.feature_order[i]]),
        "shap_contribution": round(float(contributions[i]), 4),
    } for i in top_indices]
    increased = [SHAP_LABELS[state.feature_order[i]] for i in np.argsort(-contributions) if contributions[i] > 0][:3]
    explanation = f"{result.decision.title()} decision. " + ". ".join(result.reasons) + "."
    if increased:
        explanation += " SHAP found that " + ", ".join(increased) + " increased the model's fraud estimate."
    details = {**result.to_dict(), "top_shap_features": top_shap, "explanation": explanation,
               "model_version": state.model_version}
    if include_factors:
        ranked = np.argsort(contributions)
        details["positive_factors"] = [
            {"feature": state.feature_order[i], "contribution": float(contributions[i])}
            for i in reversed(ranked) if contributions[i] > 0
        ][:5]
        details["negative_factors"] = [
            {"feature": state.feature_order[i], "contribution": float(contributions[i])}
            for i in ranked if contributions[i] < 0
        ][:5]
    return details


def login_context(db, txn, wallet, ts):
    if wallet is None:
        return str(txn.ip_address) if txn.ip_address else None, False, True
    login = db.execute(
        "SELECT * FROM logins WHERE user_id = ? AND session_id = ?", (txn.user_id, txn.session_id)
    ).fetchone()
    if not login:
        raise HTTPException(409, "A recorded login session is required for this wallet")
    login_at = datetime.fromisoformat(login["login_at"])
    if (ts < login_at or txn.country != login["country"] or txn.device_id != login["device_id"]
            or (txn.ip_address and str(txn.ip_address) != login["ip_address"])):
        raise HTTPException(409, "Transaction context does not match the recorded login")
    previous = db.execute(
        "SELECT country FROM logins WHERE user_id = ? AND verified = 1 AND login_at >= ? "
        "AND login_at < ? ORDER BY login_at DESC LIMIT 1",
        (txn.user_id, iso_time(login_at - timedelta(minutes=15)), login["login_at"]),
    ).fetchone()
    location_change = bool(
        previous and previous["country"] != login["country"] and ts - login_at <= timedelta(minutes=15)
    )
    return login["ip_address"], location_change, bool(login["verified"])


def authorize(db, state, txn, transaction_id, ts, start):
    wallet = get_wallet(db, txn.user_id)
    balance = wallet["balance_cents"] if wallet else None
    local_ts = ts.astimezone(ZoneInfo(wallet["timezone"])) if wallet else ts
    session_key = "session:" + txn.session_id if txn.session_id else "device:" + txn.device_id
    frozen = db.execute(
        "SELECT 1 FROM frozen_sessions WHERE user_id = ? AND session_id = ?", (txn.user_id, session_key)
    ).fetchone()
    revoked = db.execute(
        "SELECT 1 FROM session_revocations WHERE user_id = ? AND session_id = ?",
        (txn.user_id, txn.session_id),
    ).fetchone() if txn.session_id else None
    notification_id = None
    amount = float(txn.amount)
    cents = int(txn.amount * 100)
    ip = str(txn.ip_address) if txn.ip_address else None
    failures = 0

    if frozen or revoked:
        session_status = "revoked" if revoked else "frozen"
        details = {
            "decision": "BLOCK", "account_takeover": bool(frozen),
            "explanation": f"Blocked because this wallet session was {session_status}.",
            "reasons": [f"Wallet session is {session_status}"],
        }
        status = "DECLINED"
    else:
        ip, location_change, verified = login_context(db, txn, wallet, ts)
        if not state.model_ready:
            raise HTTPException(503, "Fraud scoring is temporarily unavailable", headers={"Retry-After": "5"})
        if wallet:
            failures = linked_failures(db, txn.user_id, txn.device_id, ip, ts)
        row = db.execute("SELECT state FROM profiles WHERE user_id = ?", (txn.user_id,)).fetchone()
        profile = UserState.load(row["state"]) if row else UserState()
        if profile.last_attempt and ts < profile.last_attempt:
            raise HTTPException(409, "Transaction timestamp predates the latest attempt for this user")
        args = (amount, ts, txn.channel, txn.country, txn.device_id)
        context = dict(recipient_id=txn.recipient_id, ip_address=ip, local_ts=local_ts)
        features = profile.features(
            *args, **context, recipient_country=txn.recipient_country,
            recipient_age_days=txn.recipient_age_days, location_change=location_change,
            home_country=wallet["home_country"] if wallet else None,
            failed_auth_15m=failures, session_verified=verified,
        )
        try:
            details = model_details(state, features, channel=txn.channel)
        except (ValueError, RuntimeError) as error:
            logger.error("Fraud scoring failed (%s)", type(error).__name__)
            raise HTTPException(503, "Fraud scoring is temporarily unavailable", headers={"Retry-After": "5"}) from None
        decision = details["decision"]
        status = {"ALLOW": "APPROVED", "FLAG": "HELD", "BLOCK": "DECLINED"}[decision]
        if status == "APPROVED" and balance is not None:
            if cents <= balance:
                if txn.transaction_id is None:
                    raise HTTPException(422, "Enrolled payments require a stable transaction ID before debit")
                balance -= cents
                db.execute("UPDATE wallets SET balance_cents = ? WHERE user_id = ?", (balance, txn.user_id))
            else:
                status = "INSUFFICIENT_FUNDS"
        if decision == "BLOCK" and details["account_takeover"]:
            db.execute(
                "INSERT INTO frozen_sessions VALUES (?, ?, ?)", (txn.user_id, session_key, transaction_id)
            )
            frozen = True
            log_activity(db, txn.user_id, "session_frozen", "risk_engine", subject=txn.session_id,
                         timestamp=iso_time(ts), transaction_id=transaction_id)
        if decision == "BLOCK" and wallet:
            notification_id = "NTF-" + uuid4().hex
            when = local_ts.strftime("%I:%M %p").lstrip("0")
            kind = "transfer" if txn.recipient_id or txn.channel == "WIRE_TRANSFER" else "transaction"
            displayed_amount = f"{txn.amount:,.2f}".removesuffix(".00")
            message = f"We blocked a suspicious ${displayed_amount} {kind} at {when}. Please verify if this was you."
            db.execute(
                "INSERT INTO notification_outbox (id, user_id, transaction_id, created_at, message) VALUES (?, ?, ?, ?, ?)",
                (notification_id, txn.user_id, transaction_id, iso_time(datetime.now(timezone.utc)), message),
            )
        learned = status == "APPROVED" and verified and can_learn(features)
        shadow.observe(state, txn, ts, features, learn=learned, serving_action=decision)   # never alters the decision
        shadow_transport.submit(state, txn, ts, transaction_id, features, decision, learned)
        profile.record(*args, **context, learn=learned)
        db.execute(
            "INSERT INTO profiles VALUES (?, ?) ON CONFLICT(user_id) DO UPDATE SET state = excluded.state",
            (txn.user_id, profile.dump()),
        )
    result = ScoreResponse(
        **details, transaction_id=transaction_id, payment_status=status, session_frozen=bool(frozen),
        session_revoked=bool(revoked),
        notification_id=notification_id, wallet_balance=balance / 100 if balance is not None else None,
        latency_ms=round((perf_counter() - start) * 1000, 3),
    )
    return result, (txn.session_id, device_hint(txn.device_id), mask_ip(ip), failures)


@app.post("/score", response_model=ScoreResponse, dependencies=[Depends(gateway_only)])
def score(txn: TransactionRequest, request: Request):
    start = perf_counter()
    state = request.app.state
    with state.store.connect(write=True) as db:
        result = record_payment(db, state, txn, start)
    if result.notification_id:
        state.store.deliver_notifications(result.notification_id)
    return result


@app.post("/wallets/{user_id}/payments", dependencies=[Depends(customer_budget)])
def customer_payment(user_id: str, body: CustomerPayment, request: Request, response: Response,
                     x_wallet_token: str = Header(default="")):
    start = perf_counter()
    state = request.app.state
    with state.store.connect(write=True) as db:
        customer_wallet(db, user_id, x_wallet_token)
        login = db.execute(
            "SELECT device_id, country, ip_address, verified FROM logins WHERE user_id = ? AND session_id = ?",
            (user_id, body.session_id),
        ).fetchone()
        if not login or not login["verified"]:
            raise HTTPException(409, "Select a recorded verified session to make a payment")
        txn = TransactionRequest(
            **body.model_dump(), user_id=user_id, merchant_id="OWNER-SIMULATION",
            device_id=login["device_id"], country=login["country"], ip_address=login["ip_address"],
        )
        result = record_payment(db, state, txn, start)
    if result.notification_id:
        state.store.deliver_notifications(result.notification_id)
    response.headers["Cache-Control"] = "no-store"
    return {
        "transaction_id": result.transaction_id, "payment_status": result.payment_status,
        "wallet_balance": result.wallet_balance, "currency": "USD",
        "explanation": customer_explanation(result.model_dump()), "alert_id": result.notification_id,
    }


def record_payment(db, state, txn, start):
    provided_ts = utc(txn.timestamp) if txn.timestamp else None
    transaction_id = txn.transaction_id or "REQ-" + uuid4().hex
    data = txn.model_dump(mode="json")
    data["timestamp"] = iso_time(provided_ts) if provided_ts else None
    data["amount"] = int(txn.amount * 100)
    fingerprint = sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()

    stored = db.execute(
        "SELECT fingerprint, response FROM events WHERE user_id = ? AND transaction_id = ?",
        (txn.user_id, transaction_id),
    ).fetchone()
    if stored:
        if stored["fingerprint"] != fingerprint:
            raise HTTPException(409, "Transaction ID was already used for a different request")
        return ScoreResponse.model_validate_json(stored["response"])
    ts = provided_ts or datetime.now(timezone.utc)
    result, context = authorize(db, state, txn, transaction_id, ts, start)
    event = db.execute(
        "INSERT INTO events (user_id, transaction_id, occurred_at, amount_cents, channel, country, "
        "fingerprint, response) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (txn.user_id, transaction_id, iso_time(ts), int(txn.amount * 100), txn.channel, txn.country,
         fingerprint, result.model_dump_json()),
    )
    db.execute(
        "INSERT INTO payment_context (event_id, session_id, device_hint, ip_prefix, linked_failures, recipient_id, "
        "recipient_country) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (event.lastrowid, *context, txn.recipient_id, txn.recipient_country),
    )
    return result


app.include_router(create_lab_router(load_models, model_details))
