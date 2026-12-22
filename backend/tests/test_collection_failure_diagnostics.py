import pytest

from app.dagster.definitions import _collection_failure_metadata


def test_opinet_timeout_reports_bounded_retry_after_protection():
    detail = _collection_failure_metadata({
        "collection_run_id": 13, "status": "failed", "errors": ["Opinet browser action failed: TimeoutError"],
        "fuel_price_count": True, "fuel_station_count": -1,
    }, "fuel")
    assert detail["error_code"] == "OPINET_BROWSER_TIMEOUT"
    assert detail["recovery_hint"] == "RETRY_AFTER_BACKOFF"
    assert detail["retryable"] is True
    assert "fuel_price_count" not in detail and "fuel_station_count" not in detail


@pytest.mark.parametrize("provider_code", ["EXCEEDED_LIMIT", "INVALID_KEY", "EXPIRED_KEY", "NO_REGISTERED_KEY"])
def test_fixed_provider_code_keeps_quota_and_auth_remedies_without_raw_text(provider_code):
    detail = _collection_failure_metadata({
        "collection_run_id": 14, "status": "failed",
        "errors": [f"provider.invalid returned {provider_code}: provider-private-value"],
    }, "fuel")
    quota = provider_code == "EXCEEDED_LIMIT"
    assert detail["error_code"] == ("PROVIDER_RATE_LIMIT" if quota else "PROVIDER_AUTH")
    assert detail["stage"] == "provider_fetch"
    assert detail["retryable"] is quota
    assert detail["recovery_hint"] == ("RETRY_AFTER_BACKOFF" if quota else "CHECK_RUN_DETAIL")
    assert "provider-private-value" not in str(detail) and "provider.invalid" not in str(detail)
