"""Bounded analyst reads over the persisted transaction and case records."""
from datetime import datetime, timedelta
from typing import Literal
import json

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from app.activity import iso_time, user_activity
from app.schemas import EventID, EventTime, InvestigationStatus, Money
from app.security import analyst_only

router = APIRouter(prefix="/analyst", dependencies=[Depends(analyst_only)])

DECISION = "json_extract(e.response, '$.decision')"
STATUS = "json_extract(e.response, '$.payment_status')"
RISK = "json_extract(e.response, '$.fraud_risk_score')"
SCORE = "json_extract(e.response, '$.ml_supervised_score')"
CASE = f"CASE WHEN {DECISION} IN ('BLOCK', 'FLAG') AND {SCORE} IS NOT NULL THEN COALESCE(i.status, 'OPEN') END"
LEVEL = f"""CASE WHEN {RISK} IS NULL THEN 'SESSION_DENIED'
                 WHEN {DECISION} = 'BLOCK' THEN 'HIGH' WHEN {DECISION} = 'FLAG' THEN 'REVIEW' ELSE 'LOW' END"""
JOIN = "FROM events e LEFT JOIN investigations i ON i.event_id = e.id"
CONTEXT = """LEFT JOIN payment_context c ON c.event_id = e.id
LEFT JOIN notifications n ON n.user_id = e.user_id AND n.transaction_id = e.transaction_id"""
FIELDS = f"""e.*, {CASE} AS investigation_status, {LEVEL} AS risk_level, c.session_id, c.device_hint,
             c.ip_prefix, c.recipient_id, c.recipient_country, c.linked_failures, n.was_this_you"""


def serialize(row):
    item = {
        "id": row["id"], "user_id": row["user_id"], "ts": row["occurred_at"],
        "amount": row["amount_cents"] / 100, "channel": row["channel"], "country": row["country"],
        **{name: row[name] for name in (
            "investigation_status", "risk_level", "session_id", "device_hint", "ip_prefix", "recipient_id",
            "recipient_country", "linked_failures", "was_this_you"
        )},
    }
    return {**item, **json.loads(row["response"])}


@router.get("/monitor")
def monitor(request: Request, response: Response, from_time: EventTime | None = None, to_time: EventTime | None = None,
            wallet_id: str | None = Query(None, max_length=128), search: str | None = Query(None, max_length=128),
            decision: Literal["ALLOW", "FLAG", "BLOCK"] | None = None,
            risk_level: Literal["LOW", "REVIEW", "HIGH", "SESSION_DENIED"] | None = None,
            case_status: InvestigationStatus | None = None, min_amount: Money | None = Query(None, ge=0),
            max_amount: Money | None = Query(None, ge=0), page: int = Query(1, ge=1, le=1000),
            limit: int = Query(25, ge=1, le=50)):
    if from_time and to_time and from_time >= to_time:
        raise HTTPException(422, "End time must follow start time")
    if min_amount is not None and max_amount is not None and min_amount > max_amount:
        raise HTTPException(422, "Maximum amount must be at least the minimum")
    conditions, values = [], []
    for clause, value in (
        ("e.occurred_at >= ?", iso_time(from_time) if from_time else None),
        ("e.occurred_at < ?", iso_time(to_time) if to_time else None),
        ("e.user_id = ?", wallet_id), (f"{DECISION} = ?", decision),
        (f"{LEVEL} = ?", risk_level), (f"{CASE} = ?", case_status),
        ("e.amount_cents >= ?", int(min_amount * 100) if min_amount is not None else None),
        ("e.amount_cents <= ?", int(max_amount * 100) if max_amount is not None else None),
    ):
        if value is not None:
            conditions.append(clause)
            values.append(value)
    if search:
        conditions.append("(instr(lower(e.transaction_id), lower(?)) OR instr(lower(e.user_id), lower(?)))")
        values.extend((search, search))
    where = "WHERE " + " AND ".join(conditions) if conditions else ""
    with request.app.state.store.connect() as db:
        db.execute("BEGIN")
        summary = dict(db.execute(f"""
            SELECT COUNT(*) AS total, COUNT(CASE WHEN {STATUS} = 'APPROVED' THEN 1 END) AS approved,
                COUNT(CASE WHEN {STATUS} = 'HELD' THEN 1 END) AS pending,
                COUNT(CASE WHEN {DECISION} = 'BLOCK' THEN 1 END) AS blocked,
                COUNT(DISTINCT CASE WHEN {CASE} IS NOT NULL THEN e.user_id END) AS suspicious_accounts,
                COUNT(CASE WHEN {CASE} NOT IN ('RESOLVED', 'FALSE_POSITIVE') THEN 1 END) AS open_cases
            {JOIN} {where}
        """, values).fetchone())
        summary["frozen_sessions"] = db.execute("""
            SELECT COUNT(*) FROM frozen_sessions f WHERE NOT EXISTS (
                SELECT 1 FROM session_revocations r
                WHERE r.user_id = f.user_id AND f.session_id = 'session:' || r.session_id
            )
        """).fetchone()[0]
        rows = db.execute(f"""
            SELECT {FIELDS} {JOIN} {CONTEXT} {where} ORDER BY e.id DESC LIMIT ? OFFSET ?
        """, (*values, limit, (page - 1) * limit)).fetchall()
        trend = db.execute(f"""
            SELECT substr(e.occurred_at, 1, 10) AS day, {STATUS} AS status, COUNT(*) AS count
            {JOIN} {where} GROUP BY day, status ORDER BY day DESC LIMIT 120
        """, values).fetchall()
        alert_trend = db.execute(f"""
            SELECT substr(e.occurred_at, 1, 10) AS day,
                   COUNT(json_extract(e.response, '$.notification_id')) AS alerts
            {JOIN} {where} GROUP BY day ORDER BY day DESC LIMIT 30
        """, values).fetchall()
        outcomes = db.execute(f"""
            SELECT {CASE} AS status, COUNT(*) AS count {JOIN} {where}
            GROUP BY status HAVING status IS NOT NULL
        """, values).fetchall()
    response.headers["Cache-Control"] = "no-store"
    return {"summary": summary, "page": page, "limit": limit, "transactions": [serialize(row) for row in rows],
            "trend": [dict(row) for row in trend], "alert_trend": [dict(row) for row in alert_trend],
            "case_outcomes": [dict(row) for row in outcomes]}


@router.get("/events/{event_id}")
def event_detail(event_id: EventID, request: Request, response: Response):
    with request.app.state.store.connect() as db:
        db.execute("BEGIN")
        row = db.execute(f"SELECT {FIELDS} {JOIN} {CONTEXT} WHERE e.id = ?", (event_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Transaction was not found")
        event = serialize(row)
        occurred = datetime.fromisoformat(event["ts"])
        session = db.execute(
            "SELECT login_at FROM logins WHERE user_id = ? AND session_id = ?",
            (event["user_id"], event["session_id"]),
        ).fetchone()
        previous = db.execute(f"""
            SELECT e.id, e.transaction_id, e.occurred_at, {DECISION} AS decision
            FROM events e WHERE e.user_id = ? AND e.id < ? AND e.occurred_at <= ?
            AND {DECISION} IN ('BLOCK','FLAG') ORDER BY e.id DESC LIMIT 15
        """, (event["user_id"], event_id, event["ts"])).fetchall()
        recent_count = db.execute(f"""
            SELECT COUNT(*) FROM events e WHERE e.user_id = ? AND e.id < ?
            AND e.occurred_at >= ? AND e.occurred_at <= ? AND {DECISION} IN ('BLOCK','FLAG')
        """, (event["user_id"], event_id, iso_time(occurred - timedelta(minutes=15)), event["ts"])).fetchone()[0]
        timeline = user_activity(db, event["user_id"], 50, analyst=True)
    response.headers["Cache-Control"] = "no-store"
    age = (occurred - datetime.fromisoformat(session["login_at"])).total_seconds() if session else None
    return {"transaction": event, "previous_suspicious_events": [dict(item) for item in previous],
            "seconds_after_login": age if age is not None and age >= 0 else None,
            "previous_review_or_block_15m": recent_count, "audit_timeline": timeline}
