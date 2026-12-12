"""Request limits, service authorization, and customer ownership."""
import asyncio
from contextlib import closing
from hashlib import sha256
from hmac import compare_digest
from ipaddress import ip_address, ip_network
from math import ceil
from pathlib import Path
from threading import Lock
from time import monotonic, time
import sqlite3

from fastapi import Header, HTTPException, Request
from starlette.datastructures import MutableHeaders
from starlette.responses import JSONResponse

from app.storage import private_database_file


class SecurityHeaders:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.setdefault("Cache-Control", "no-store")
                headers.setdefault("X-Content-Type-Options", "nosniff")
                headers.setdefault("X-Frame-Options", "DENY")
                headers.setdefault("Referrer-Policy", "no-referrer")
            await send(message)

        await self.app(scope, receive, send_with_headers)


class LimitRequestBody:
    def __init__(self, app, limit=16384, deadline=5):
        self.app = app
        self.limit = limit
        self.deadline = deadline

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in {"POST", "PUT", "PATCH"}:
            await self.app(scope, receive, send)
            return
        body = bytearray()
        try:
            async with asyncio.timeout(self.deadline):
                while True:
                    message = await receive()
                    if message["type"] == "http.disconnect":
                        return
                    chunk = message.get("body", b"")
                    if len(chunk) + len(body) > self.limit:
                        await JSONResponse({"detail": "Request body is too large"}, 413)(scope, receive, send)
                        return
                    body.extend(chunk)
                    if not message.get("more_body", False):
                        break
        except TimeoutError:
            await JSONResponse({"detail": "Request body was not received in time"}, 408)(scope, receive, send)
            return

        delivered = False

        async def read_once():
            nonlocal delivered
            if delivered:
                return await receive()
            delivered = True
            return {"type": "http.request", "body": bytes(body)}

        await self.app(scope, read_once, send)


class RequestBudget:
    def __init__(self, limits, window=60):
        self.limits = limits
        self.window = window
        self.lock = Lock()
        self.end = monotonic() + window
        self.counts = {}

    def check(self, scope, source):
        with self.lock:
            now = monotonic()
            if now >= self.end:
                self.counts.clear()
                self.end = now + self.window
            key = (scope, source)
            count = self.counts.get(key, 0)
            if count >= self.limits[scope] or (count == 0 and len(self.counts) >= 4096):
                rate_exceeded(self.end - now)
            self.counts[key] = count + 1


def rate_exceeded(remaining):
    raise HTTPException(429, "Request rate exceeded", headers={"Retry-After": str(max(1, ceil(remaining)))})


class SharedRequestBudget:
    """An opt-in host-local budget with a separate SQLite writer from the ledger."""
    def __init__(self, limits, path, window=60):
        self.limits = limits
        self.window = window
        self.path = Path(path)
        private_database_file(self.path)
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS rate_budget (
                    bucket INTEGER NOT NULL, scope TEXT NOT NULL, source TEXT NOT NULL,
                    count INTEGER NOT NULL, PRIMARY KEY (bucket, scope, source)
                )
            """)

    def check(self, scope, source):
        limited = False
        with closing(sqlite3.connect(self.path, timeout=.25)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            now = time()
            bucket = int(now // self.window)
            db.execute("DELETE FROM rate_budget WHERE bucket <> ?", (bucket,))
            row = db.execute("SELECT count FROM rate_budget WHERE bucket = ? AND scope = ? AND source = ?",
                             (bucket, scope, source)).fetchone()
            if row:
                limited = row[0] >= self.limits[scope]
            else:
                limited = db.execute("SELECT COUNT(*) FROM rate_budget").fetchone()[0] >= 4096
            if not limited:
                db.execute("""
                    INSERT INTO rate_budget VALUES (?, ?, ?, 1)
                    ON CONFLICT(bucket, scope, source) DO UPDATE SET count = count + 1
                """, (bucket, scope, source))
        if limited:
            rate_exceeded((bucket + 1) * self.window - now)


DEMO_BRIDGE_NETWORKS = tuple(ip_network(value) for value in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


def loopback_demo(request):
    if request.app.state.require_auth:
        return False
    try:
        if request.client is None:
            return False
        address = ip_address(request.client.host)
        return address.is_loopback or (
            request.app.state.local_demo and any(address in network for network in DEMO_BRIDGE_NETWORKS)
        )
    except ValueError:
        return False


def check_budget(request, scope):
    request.app.state.budget.check(scope, request.client.host if request.client else "unknown")


def gateway_only(request: Request, x_api_key: str = Header(default="")):
    check_budget(request, "gateway")
    state = request.app.state
    if state.gateway_credential.accepts(x_api_key) or (
        not state.gateway_credential.key and not state.analyst_credential.key and loopback_demo(request)
    ):
        return
    raise HTTPException(401, "A valid gateway API key is required")


def analyst_only(request: Request, x_analyst_key: str = Header(default="")):
    check_budget(request, "analyst")
    state = request.app.state
    if state.analyst_credential.accepts(x_analyst_key):
        return
    if not state.analyst_credential.key and not state.gateway_credential.key and loopback_demo(request):
        return
    raise HTTPException(401, "A valid analyst API key is required")


def event_reader(request: Request, x_analyst_key: str = Header(default=""), x_api_key: str = Header(default="")):
    if request.app.state.analyst_credential.key:
        analyst_only(request, x_analyst_key)
    else:
        gateway_only(request, x_api_key)


def customer_budget(request: Request):
    check_budget(request, "customer")


def get_wallet(db, user_id):
    return db.execute("SELECT * FROM wallets WHERE user_id = ?", (user_id,)).fetchone()


def customer_wallet(db, user_id, token):
    wallet = get_wallet(db, user_id)
    expected = wallet["token_hash"] if wallet else "0" * 64
    valid = compare_digest(expected, sha256(token.encode()).hexdigest())
    if not valid or not wallet:
        raise HTTPException(401, "A valid wallet token is required")
    return wallet


def mask_ip(value):
    if not value:
        return None
    address = ip_address(value)
    return str(ip_network((address, 24 if address.version == 4 else 48), strict=False))


def device_hint(device):
    return "Device " + sha256(device.encode()).hexdigest()[:10]
