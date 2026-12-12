from datetime import datetime, timezone
from decimal import Decimal
from ipaddress import ip_network
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import Path
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, IPvAnyAddress, StringConstraints, field_validator, model_validator


Identifier = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
Country = Annotated[str, StringConstraints(to_upper=True, pattern=r"^[A-Za-z]{2}$")]
Money = Annotated[Decimal, Field(max_digits=12, decimal_places=2, allow_inf_nan=False)]


def validate_timestamp(value):
    try:
        normalized = value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)
    except (OverflowError, ValueError):
        raise ValueError("Timestamp is outside the supported range") from None
    if not 2 <= normalized.year <= 9998:
        raise ValueError("Timestamp is outside the supported range")
    return normalized


EventTime = Annotated[datetime, AfterValidator(validate_timestamp)]
EventID = Annotated[int, Path(ge=1, le=2**63 - 1)]


class TransactionRequest(BaseModel):
    transaction_id: Identifier | None = None
    user_id: Identifier
    amount: Money = Field(gt=0)
    timestamp: EventTime | None = Field(default=None, description="Defaults to now. Naive timestamps use UTC.")
    channel: Identifier
    country: Country
    merchant_id: Identifier
    device_id: Identifier
    session_id: Identifier | None = None
    ip_address: IPvAnyAddress | None = None
    recipient_id: Identifier | None = None
    recipient_country: Country | None = None
    recipient_age_days: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def validate_recipient(self):
        if (self.recipient_country or self.recipient_age_days is not None) and not self.recipient_id:
            raise ValueError("Recipient metadata requires a recipient ID")
        return self


class WalletRequest(BaseModel):
    user_id: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,128}$")]
    opening_balance: Money = Field(ge=0)
    home_country: Country
    timezone: str = Field(max_length=64)

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value):
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("Use a valid IANA time zone, such as Africa/Cairo") from None
        return value


class CustomerPayment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    transaction_id: Identifier
    session_id: Identifier
    amount: Money = Field(gt=0)
    channel: Literal["CARD_PRESENT", "UPI_WALLET", "WIRE_TRANSFER"]
    recipient_id: Identifier
    recipient_country: Country | None = None


class SyntheticPayment(CustomerPayment):
    transaction_id: Identifier = "lab-payment"
    session_id: Identifier = "lab-session"
    channel: Literal["CARD_PRESENT", "CARD_NOT_PRESENT", "UPI_WALLET", "WIRE_TRANSFER"]
    local_at: EventTime
    country: Country = "EG"
    ip_address: IPvAnyAddress = Field(default="192.0.2.10", validate_default=True)
    new_device: bool = False
    existing_beneficiary: bool = True
    recipient_age_days: int = Field(default=120, ge=0, le=3650)
    prior_amounts: list[Annotated[Money, Field(gt=0)]] = Field(
        default_factory=lambda: [Decimal(value) for value in (90, 105, 120, 135, 150)], max_length=12
    )
    prior_attempts: int = Field(default=0, ge=0, le=8)
    auth_failures: int = Field(default=0, ge=0, le=10)

    @field_validator("ip_address")
    @classmethod
    def documentation_network(cls, value):
        networks = tuple(ip_network(prefix) for prefix in (
            "192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24", "2001:db8::/32",
        ))
        if not any(value in network for network in networks):
            raise ValueError("Use an IP address reserved for documentation")
        return value


class LoginRequest(BaseModel):
    session_id: Identifier
    device_id: Identifier
    country: Country
    ip_address: IPvAnyAddress
    timestamp: EventTime | None = None
    verified: bool = Field(default=False, description="Set by the gateway after identity verification")


class AuthenticationFailure(BaseModel):
    event_id: Identifier
    device_id: Identifier
    country: Country
    ip_address: IPvAnyAddress
    timestamp: EventTime | None = None


InvestigationStatus = Literal[
    "OPEN", "INVESTIGATING", "AWAITING_CUSTOMER", "CONFIRMED_SUSPICIOUS", "RESOLVED", "FALSE_POSITIVE"
]


class InvestigationUpdate(BaseModel):
    status: InvestigationStatus
    note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class SessionRevocation(BaseModel):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class CustomerVerification(BaseModel):
    was_this_you: bool


class ShapFeature(BaseModel):
    feature: str
    value: float
    shap_contribution: float


class ScoreResponse(BaseModel):
    transaction_id: str
    fraud_risk_score: float | None = None
    decision: Literal["ALLOW", "FLAG", "BLOCK"]
    ml_supervised_score: float | None = None
    ml_anomaly_score: float | None = None
    rule_heuristic_score: float | None = None
    decision_threshold: float | None = None
    account_takeover: bool = False
    reasons: list[str]
    top_shap_features: list[ShapFeature] = Field(default_factory=list)
    explanation: str
    session_frozen: bool = False
    session_revoked: bool = False
    notification_id: str | None = None
    payment_status: Literal["APPROVED", "HELD", "DECLINED", "INSUFFICIENT_FUNDS"]
    wallet_balance: float | None = None
    latency_ms: float
    model_version: str | None = None
