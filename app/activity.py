"""Wallet security activity and analyst investigations."""
from datetime import datetime, timedelta, timezone
import json

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response

from app.schemas import AuthenticationFailure, EventID, InvestigationUpdate, SessionRevocation
from app.security import analyst_only, customer_budget, customer_wallet, device_hint, gateway_only, get_wallet, mask_ip
from src.features import UserState, utc

router = APIRouter()


def iso_time(timestamp):
    return timestamp.isoformat(timespec="microseconds")


def now():
    return iso_time(datetime.now(timezone.utc))


def log_activity(db, user, kind, actor, *, subject=None, timestamp=None, **details):
    db.execute(
        "INSERT INTO security_activity (user_id, occurred_at, kind, actor, subject, details) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (user, timestamp or now(), kind, actor, subject, json.dumps(details)),
    )


def user_activity(db, user, limit, *, analyst=False):
    visibility = "" if analyst else "AND kind <> 'investigation_updated'"
    rows = db.execute(
        f"SELECT id, occurred_at, kind, actor, subject, details FROM security_activity "
        f"WHERE user_id = ? {visibility} ORDER BY occurred_at DESC, id DESC LIMIT ?", (user, limit)
    )
    results = []
    for row in rows:
        event = dict(row)
        details = json.loads(event["details"])
        if not analyst and event["kind"] == "session_revoked":
            details = {}
        event["details"] = details
        results.append(event)
    return results


def login_signals(db, user_id, country, device_id, ip_address, ts):
    previous = db.execute(
        "SELECT country, login_at FROM logins WHERE user_id = ? AND verified = 1 AND login_at < ? "
        "ORDER BY login_at DESC LIMIT 1", (user_id, iso_time(ts)),
    ).fetchone()
    if not previous:
        return [], False
    flags = []
    for column, value, label in (("device_id", device_id, "New device"),
                                 ("ip_address", ip_address, "New IP address"),
                                 ("country", country, "New login country")):
        known = db.execute(
            f"SELECT 1 FROM logins WHERE user_id = ? AND verified = 1 AND login_at < ? AND {column} = ? LIMIT 1",
            (user_id, iso_time(ts), value),
        ).fetchone()
        if not known:
            flags.append(label)
    location_change = (previous["country"] != country
                       and ts - datetime.fromisoformat(previous["login_at"]) <= timedelta(minutes=15))
    if location_change:
        flags.append("Rapid change from a verified login location")
    return flags, location_change


def linked_failures(db, user, device, ip, ts):
    return db.execute(
        "SELECT COUNT(*) FROM authentication_failures WHERE user_id = ? AND occurred_at >= ? "
        "AND occurred_at < ? AND (device_id = ? OR ip_address = ?)",
        (user, iso_time(ts - timedelta(minutes=15)), iso_time(ts), device, ip),
    ).fetchone()[0]


def sessions(db, user, limit):
    rows = db.execute("""
        SELECT l.*, r.revoked_at, f.transaction_id AS freeze_reference,
            EXISTS(SELECT 1 FROM logins p WHERE p.user_id = l.user_id AND p.verified = 1
                   AND p.device_id = l.device_id AND p.login_at < l.login_at) AS recognized
        FROM logins l
        LEFT JOIN session_revocations r USING (user_id, session_id)
        LEFT JOIN frozen_sessions f ON f.user_id = l.user_id AND f.session_id = 'session:' || l.session_id
        WHERE l.user_id = ?
        ORDER BY l.login_at DESC LIMIT ?
    """, (user, limit))
    return [{
        "session_id": row["session_id"], "country": row["country"], "login_at": row["login_at"],
        "device": device_hint(row["device_id"]), "ip_prefix": mask_ip(row["ip_address"]),
        "verified": bool(row["verified"]),
        "recognized_device": bool(row["recognized"]),
        "status": "REVOKED" if row["revoked_at"] else "FROZEN" if row["freeze_reference"] else "ACTIVE",
    } for row in rows]


@router.post("/wallets/{user_id}/auth-failures", status_code=201, dependencies=[Depends(gateway_only)])
def record_auth_failure(user_id: str, body: AuthenticationFailure, request: Request):
    with request.app.state.store.connect(write=True) as db:
        if not get_wallet(db, user_id):
            raise HTTPException(404, "Monitored wallet was not found")
        ip = str(body.ip_address)
        prior = db.execute(
            "SELECT * FROM authentication_failures WHERE user_id = ? AND event_id = ?", (user_id, body.event_id),
        ).fetchone()
        ts = body.timestamp or (datetime.fromisoformat(prior["occurred_at"]) if prior else datetime.now(timezone.utc))
        recorded = iso_time(utc(ts))
        event = (body.country, body.device_id, ip, recorded)
        if prior:
            if event != tuple(prior[key] for key in ("country", "device_id", "ip_address", "occurred_at")):
                raise HTTPException(409, "Authentication event ID was used for a different request")
        else:
            db.execute(
                "INSERT INTO authentication_failures (user_id, event_id, country, device_id, ip_address, occurred_at) "
                "VALUES (?, ?, ?, ?, ?, ?)", (user_id, body.event_id, *event),
            )
            log_activity(db, user_id, "authentication_failed", "gateway", subject=body.event_id,
                         timestamp=recorded, country=body.country, ip_prefix=mask_ip(ip), device=device_hint(body.device_id))
    return {"event_id": body.event_id, "recorded_at": recorded}


@router.get("/wallets/{user_id}/activity", dependencies=[Depends(customer_budget)])
def wallet_activity(user_id: str, request: Request, response: Response, x_wallet_token: str = Header(default=""),
                    limit: int = Query(25, ge=1, le=100)):
    with request.app.state.store.connect() as db:
        db.execute("BEGIN")
        wallet = customer_wallet(db, user_id, x_wallet_token)
        totals = db.execute("""
            SELECT COALESCE(SUM(CASE WHEN json_extract(response, '$.payment_status') = 'APPROVED'
                        AND json_extract(response, '$.wallet_balance') IS NOT NULL THEN amount_cents END), 0) AS outgoing,
                   COALESCE(SUM(CASE WHEN json_extract(response, '$.payment_status') = 'HELD'
                        AND json_extract(response, '$.wallet_balance') IS NOT NULL THEN amount_cents END), 0) AS pending,
                   COALESCE(SUM(CASE WHEN json_extract(response, '$.payment_status') = 'HELD'
                        AND json_extract(response, '$.wallet_balance') IS NOT NULL THEN 1 END), 0) AS pending_count
            FROM events WHERE user_id = ?
        """, (user_id,)).fetchone()
        payments = []
        for row in db.execute(
            "SELECT e.*, c.recipient_id, c.recipient_country FROM events e "
            "LEFT JOIN payment_context c ON e.id = c.event_id WHERE e.user_id = ? ORDER BY e.id DESC LIMIT ?",
            (user_id, limit),
        ):
            data = json.loads(row["response"])
            payments.append({
                "transaction_id": row["transaction_id"], "occurred_at": row["occurred_at"],
                "channel": row["channel"], "amount": row["amount_cents"] / 100,
                "status": data["payment_status"],
                "currency": "USD", "beneficiary": row["recipient_id"], "beneficiary_country": row["recipient_country"],
                "explanation": customer_explanation(data), "alert_id": data.get("notification_id"),
            })
        result = {"transactions": payments, "sessions": sessions(db, user_id, limit),
                  "security_activity": user_activity(db, user_id, limit),
                  "totals": {"incoming": (wallet["balance_cents"] + totals["outgoing"]) / 100,
                             "outgoing": totals["outgoing"] / 100, "pending": totals["pending"] / 100,
                             "pending_count": totals["pending_count"]}}
    response.headers["Cache-Control"] = "no-store"
    return result


def customer_explanation(data):
    if data.get("session_revoked") or data.get("session_frozen"):
        return "This session was restricted for your security. Use a verified session and review your alerts."
    if data["payment_status"] == "APPROVED" and data.get("wallet_balance") is None:
        return "The score-only request was allowed. It did not debit a wallet."
    return {
        "APPROVED": "The payment was approved and debited from the simulated wallet.",
        "HELD": "The payment is pending review. No funds were reserved or deducted.",
        "DECLINED": "The payment was stopped for your security. Review your fraud alerts.",
        "INSUFFICIENT_FUNDS": "The available balance could not cover this payment.",
    }[data["payment_status"]]


@router.get("/analyst/wallets/{user_id:path}", dependencies=[Depends(analyst_only)])
def analyst_profile(user_id: str, request: Request, response: Response):
    with request.app.state.store.connect() as db:
        db.execute("BEGIN")
        wallet = get_wallet(db, user_id)
        row = db.execute("SELECT state FROM profiles WHERE user_id = ?", (user_id,)).fetchone()
        if not wallet and not row:
            raise HTTPException(404, "Wallet profile was not found")
        profile = UserState.load(row["state"]) if row else UserState()
        recent = db.execute("""
            SELECT response FROM events WHERE user_id = ? ORDER BY id DESC LIMIT 100
        """, (user_id,)).fetchall()
        responses = [json.loads(event["response"]) for event in recent]
        scored = [event["fraud_risk_score"] for event in responses if event["fraud_risk_score"] is not None]
        result = {
            "user_id": user_id, "home_country": wallet["home_country"] if wallet else None,
            "trusted_payments": profile.n, "typical_amount": round(profile.mean, 2) if profile.n else None,
            "typical_range": [round(max(0, profile.mean - 2 * profile.amount_std), 2),
                              round(profile.mean + 2 * profile.amount_std, 2)] if profile.n >= 2 else None,
            "known_devices": len(profile.known_devices), "known_ip_addresses": len(profile.known_ips),
            "known_beneficiaries": len(profile.known_recipients), "known_payment_hours": sorted(profile.known_hours),
            "recent_peak_risk": max(scored, default=None), "recent_attempts": len(responses),
            "sessions": sessions(db, user_id, 25), "audit_log": user_activity(db, user_id, 50, analyst=True),
        }
    response.headers["Cache-Control"] = "no-store"
    return result


@router.get("/analyst/investigations", dependencies=[Depends(analyst_only)])
def investigations(request: Request, response: Response, limit: int = Query(50, ge=1, le=100)):
    with request.app.state.store.connect() as db:
        rows = db.execute("""
            SELECT e.id, e.user_id, e.transaction_id, e.occurred_at, e.amount_cents,
                   json_extract(e.response, '$.payment_status') AS payment_status,
                   COALESCE(i.status, 'OPEN') AS status, i.updated_at, n.was_this_you
            FROM events e
            LEFT JOIN investigations i ON i.event_id = e.id
            LEFT JOIN notifications n ON n.user_id = e.user_id AND n.transaction_id = e.transaction_id
            WHERE json_extract(e.response, '$.decision') IN ('BLOCK', 'FLAG')
              AND json_extract(e.response, '$.ml_supervised_score') IS NOT NULL
            ORDER BY e.id DESC LIMIT ?
        """, (limit,)).fetchall()
    response.headers["Cache-Control"] = "no-store"
    return [dict(row) for row in rows]


@router.put("/analyst/investigations/{event_id}", dependencies=[Depends(analyst_only)])
def update_investigation(event_id: EventID, body: InvestigationUpdate, request: Request):
    with request.app.state.store.connect(write=True) as db:
        row = db.execute("SELECT user_id, transaction_id, response FROM events WHERE id = ?", (event_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Investigation was not found")
        payment = json.loads(row["response"])
        if payment["decision"] == "ALLOW" or payment["ml_supervised_score"] is None:
            raise HTTPException(409, "Only scored fraud alerts can be investigated")
        prior = db.execute("SELECT status FROM investigations WHERE event_id = ?", (event_id,)).fetchone()
        new_time = now()
        db.execute(
            "INSERT INTO investigations VALUES (?, ?, ?) ON CONFLICT(event_id) "
            "DO UPDATE SET status = excluded.status, updated_at = excluded.updated_at",
            (event_id, body.status, new_time),
        )
        log_activity(db, row["user_id"], "investigation_updated", "analyst", subject=row["transaction_id"],
                     timestamp=new_time, previous_status=prior["status"] if prior else "OPEN",
                     status=body.status, note=body.note)
    return {"id": event_id, "status": body.status, "updated_at": new_time}


@router.post("/analyst/wallets/{user_id}/sessions/{session_id:path}/revoke", dependencies=[Depends(analyst_only)])
def revoke_session(user_id: str, session_id: str, body: SessionRevocation, request: Request):
    with request.app.state.store.connect(write=True) as db:
        if not db.execute(
            "SELECT 1 FROM logins WHERE user_id = ? AND session_id = ?", (user_id, session_id)
        ).fetchone():
            raise HTTPException(404, "Wallet session was not found")
        timestamp = now()
        insert = db.execute(
            "INSERT INTO session_revocations VALUES (?, ?, ?) ON CONFLICT(user_id, session_id) DO NOTHING",
            (user_id, session_id, timestamp),
        )
        if insert.rowcount:
            log_activity(db, user_id, "session_revoked", "analyst", subject=session_id,
                         timestamp=timestamp, reason=body.reason)
    return {"session_id": session_id, "status": "REVOKED"}
