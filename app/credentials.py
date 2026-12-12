"""Service credentials supplied by the operator at startup."""
from dataclasses import dataclass
from datetime import datetime, timezone
from hmac import compare_digest
from pathlib import Path
import os

GATEWAY_KEY_ENV = "FRAUD_API_KEY"
ANALYST_KEY_ENV = "FRAUD_ANALYST_API_KEY"


@dataclass(frozen=True, repr=False)
class ServiceCredential:
    key: str | None
    expires_at: datetime | None

    def accepts(self, supplied):
        return bool(
            self.key
            and (self.expires_at is None or datetime.now(timezone.utc) < self.expires_at)
            and compare_digest(supplied.encode(), self.key.encode())
        )


def load_service_credential(name):
    key = os.environ.get(name) or None
    filename = os.environ.get(f"{name}_FILE")
    if key and filename:
        raise RuntimeError(f"Configure only one of {name} and {name}_FILE")
    if filename:
        try:
            with Path(filename).open("rb") as handle:
                raw = handle.read(515)
            if len(raw) > 514:
                raise ValueError
            key = raw.decode("ascii").rstrip("\r\n")
        except (OSError, UnicodeError, ValueError):
            raise RuntimeError(f"Could not read {name}_FILE") from None
        if not key:
            raise RuntimeError(f"{name}_FILE is empty")
    if key and (len(key) > 512 or key.strip() != key or any(not 32 <= ord(ch) <= 126 for ch in key)):
        raise RuntimeError(f"{name} must be printable ASCII without leading or trailing spaces")

    raw_expiry = os.environ.get(f"{name}_EXPIRES_AT")
    expiry = None
    if raw_expiry:
        try:
            expiry = datetime.fromisoformat(raw_expiry)
            if not key or expiry.utcoffset() is None:
                raise ValueError
            expiry = expiry.astimezone(timezone.utc)
        except (ValueError, OverflowError):
            raise RuntimeError(f"{name}_EXPIRES_AT requires a key and an ISO 8601 timestamp with an offset") from None
    return ServiceCredential(key, expiry)


def require_service_credentials():
    value = os.environ.get("FRAUD_REQUIRE_AUTH", "0")
    if value not in {"0", "1"}:
        raise RuntimeError("FRAUD_REQUIRE_AUTH must be 0 or 1")
    return value == "1"
