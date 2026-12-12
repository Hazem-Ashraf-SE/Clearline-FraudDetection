import pytest


@pytest.fixture(autouse=True)
def isolated_security_configuration(monkeypatch):
    for setting in (
        "FRAUD_REQUIRE_AUTH", "FRAUD_LOCAL_DEMO", "FRAUD_RATE_LIMIT_DB_PATH",
        "FRAUD_API_KEY_FILE", "FRAUD_ANALYST_API_KEY_FILE",
        "FRAUD_API_KEY_EXPIRES_AT", "FRAUD_ANALYST_API_KEY_EXPIRES_AT",
        "FRAUD_GATEWAY_REQUESTS_PER_MINUTE", "FRAUD_ANALYST_REQUESTS_PER_MINUTE",
        "FRAUD_CUSTOMER_REQUESTS_PER_MINUTE", "FRAUD_FAST_INFERENCE", "FRAUD_DB_WRITE_GATE",
    ):
        monkeypatch.delenv(setting, raising=False)
