from __future__ import annotations

import json
import asyncio
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import pytest
from krairport.exceptions import KrairportRateLimitError
from krairport.models import ParkingFee, ParkingRawSet

from app.core.config import Settings
from app.services.collection import (
    CollectionService,
    FixturePublicDataClient,
    KrairportPublicDataClient,
    build_public_data_client,
    compute_upstream_rate_limit_retry_at,
    is_upstream_rate_limit_error,
    normalize_upstream_rate_limit_error,
    validate_source_response_body,
)


def _mock_krairport_client(**method_results: object) -> AsyncMock:
    """Build a mock standing in for `async with KrairportClient(...) as client`.

    `method_results` maps method name (`kac_raw_items`/`iiac_raw_items`) to
    either a return value or an exception instance to raise.
    """

    client = AsyncMock()
    for name, result in method_results.items():
        method = getattr(client, name)
        if isinstance(result, Exception):
            method.side_effect = result
        else:
            method.return_value = result

    context_manager = AsyncMock()
    context_manager.__aenter__.return_value = client
    context_manager.__aexit__.return_value = False
    return context_manager


def test_build_public_data_client_uses_fixture_without_key() -> None:
    settings = Settings(
        data_go_kr_service_key=None,
        use_sample_client_when_no_key=True,
    )

    client = build_public_data_client(settings)

    assert isinstance(client, FixturePublicDataClient)


def test_postgres_collection_lease_keeps_lock_on_dedicated_connection() -> None:
    class LockConnection:
        def __init__(self) -> None:
            self.statements: list[str] = []

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args: object) -> None:
            return None

        async def scalar(self, statement):
            self.statements.append(str(statement))
            return True

    async def run() -> None:
        connection = LockConnection()
        engine = SimpleNamespace(
            dialect=SimpleNamespace(name="postgresql"),
            connect=lambda: connection,
        )
        session = SimpleNamespace(bind=engine)
        service = CollectionService(Settings(use_sample_client_when_no_key=True), client=FixturePublicDataClient())

        async with service._postgres_collection_lease(session) as acquired:
            assert acquired is True
            # 수집 세션이 commit해도 lock owner인 connection은 context exit까지 유지된다.
            assert len(connection.statements) == 1

        assert len(connection.statements) == 2
        assert "pg_try_advisory_lock" in connection.statements[0]
        assert "pg_advisory_unlock" in connection.statements[1]

    asyncio.run(run())


def test_build_public_data_client_requires_key_when_sample_disabled() -> None:
    settings = Settings(
        data_go_kr_service_key=None,
        use_sample_client_when_no_key=False,
    )

    with pytest.raises(ValueError):
        build_public_data_client(settings)


def test_build_public_data_client_uses_live_client_with_key() -> None:
    settings = Settings(
        data_go_kr_service_key="test-key",
        use_sample_client_when_no_key=False,
    )

    client = build_public_data_client(settings)

    assert isinstance(client, KrairportPublicDataClient)


def test_collection_service_reports_enabled_sources() -> None:
    settings = Settings(
        use_sample_client_when_no_key=True,
        enable_incheon_collection=True,
        enable_fee_collection=True,
        enable_incheon_fee_collection=True,
    )

    service = CollectionService(settings, client=FixturePublicDataClient())

    assert service.enabled_sources == ["kac_parking", "incheon_parking", "kac_fee", "incheon_fee"]


def test_validate_source_response_body_detects_kac_access_denied() -> None:
    with pytest.raises(ValueError, match="SERVICE ACCESS DENIED ERROR"):
        validate_source_response_body(
            "kac_parking",
            """<?xml version="1.0" encoding="UTF-8"?>
            <response>
              <header>
                <resultCode>99</resultCode>
                <resultMsg>SERVICE ACCESS DENIED ERROR.</resultMsg>
              </header>
            </response>
            """,
        )


def test_validate_source_response_body_detects_incheon_error_payload() -> None:
    with pytest.raises(ValueError, match="INVALID REQUEST"):
        validate_source_response_body(
            "incheon_parking",
            """{
              "response": {
                "header": {
                  "resultCode": "99",
                  "resultMsg": "INVALID REQUEST"
                }
              }
            }""",
        )


def test_validate_source_response_body_detects_incheon_fee_error_payload() -> None:
    with pytest.raises(ValueError, match="SERVICE ACCESS DENIED"):
        validate_source_response_body(
            "incheon_fee",
            """{
              "response": {
                "header": {
                  "resultCode": "99",
                  "resultMsg": "SERVICE ACCESS DENIED"
                }
              }
            }""",
        )


def test_is_upstream_rate_limit_error_detects_quota_message() -> None:
    assert is_upstream_rate_limit_error("kac_parking API error 99: LIMITED NUMBER OF SERVICE REQUESTS EXCEEDS ERROR.")
    assert not is_upstream_rate_limit_error("kac_parking API error 99: SERVICE ACCESS DENIED ERROR.")


def test_compute_upstream_rate_limit_retry_at_uses_backoff_seconds() -> None:
    reference_at = datetime(2026, 4, 29, 8, 18, 2, tzinfo=ZoneInfo("UTC"))

    blocked_until = compute_upstream_rate_limit_retry_at(reference_at, 3600)

    assert blocked_until == datetime(2026, 4, 29, 9, 18, 2, tzinfo=ZoneInfo("UTC"))


def test_normalize_upstream_rate_limit_error_strips_nested_skip_prefix() -> None:
    normalized = normalize_upstream_rate_limit_error(
        "kac_parking upstream rate limit active until 2026-04-29T15:05:00Z: "
        "kac_parking API error 99: LIMITED NUMBER OF SERVICE REQUESTS EXCEEDS ERROR."
    )

    assert normalized == "kac_parking API error 99: LIMITED NUMBER OF SERVICE REQUESTS EXCEEDS ERROR."


def _raw_set(provider: str, items: list[dict]) -> ParkingRawSet:
    return ParkingRawSet(provider=provider, items=tuple(items), total_count=len(items), page_count=1,
                         page_size=100, wire_page_metadata=True)


@pytest.mark.parametrize("map_current", [False, True])
async def test_krairport_client_fetch_kac_parking_uses_complete_raw_set(map_current) -> None:
    """플래그와 무관하게 SDK 완결 원시 집합(B551178 parking-realtime-status, https)으로 받는다."""
    settings = Settings(data_go_kr_service_key="test-key", forest_map_current_enabled=map_current)
    items = [{"aprKor": "김포국제공항", "parkingFullSpace": "2279"}]
    mock_client = _mock_krairport_client(parking_raw_set=_raw_set("kac", items))

    with patch("app.services.collection.KrairportClient", return_value=mock_client) as client_cls:
        response = await KrairportPublicDataClient(settings).fetch_kac_parking()

    client_cls.assert_called_once()
    mock_client.__aenter__.return_value.parking_raw_set.assert_awaited_once_with(
        provider="kac", page_size=100, max_pages=20)
    mock_client.__aenter__.return_value.kac_raw_items.assert_not_awaited()
    assert response.source == "kac_parking"
    assert response.endpoint == "https://apis.data.go.kr/B551178/parking-realtime-status/info"
    assert json.loads(response.body_text) == items
    assert response.completion["complete"] is True and response.completion["item_count"] == 1
    # krairport already validated resultCode before returning -- the JSON-array
    # body must be recognized as pre-validated by validate_source_response_body.
    validate_source_response_body(response.source, response.body_text)


async def test_krairport_client_fetch_incheon_fee_uses_sdk_complete_raw_set() -> None:
    settings = Settings(data_go_kr_service_key="test-key")
    items = [{"charid": "FB00000001", "chardesc": "최초 00:30 에 한해 1200원 적용", "datetime": "202605080630"}]
    mock_client = _mock_krairport_client(iiac_parking_fee_raw_set=_raw_set("iiac", items))

    with patch("app.services.collection.KrairportClient", return_value=mock_client):
        response = await KrairportPublicDataClient(settings).fetch_incheon_fee()

    mock_client.__aenter__.return_value.iiac_parking_fee_raw_set.assert_awaited_once_with(page_size=100)
    mock_client.__aenter__.return_value.iiac_raw_items.assert_not_awaited()
    assert response.source == "incheon_fee"
    assert response.endpoint == "https://apis.data.go.kr/B551177/ParkingChargeInfo/getParkingChargeInformation"
    assert json.loads(response.body_text) == items


def test_endpoint_labels_come_from_sdk_and_kac_fee_ledger_key_is_unchanged() -> None:
    from app.services import collection

    # `_kac_fee_refresh_due`의 원장 조회 키다. 바뀌면 공항별 24시간 호출예산이 초기화된다.
    assert collection.KAC_FEE_ENDPOINT == "http://openapi.airport.co.kr/service/rest/AirportParkingFee/parkingfee"
    assert collection.INCHEON_PARKING_ENDPOINT.startswith("https://apis.data.go.kr/B551177/")
    assert collection.INCHEON_FEE_ENDPOINT.startswith("https://apis.data.go.kr/B551177/")
    assert collection.KAC_PARKING_ENDPOINT.startswith("https://apis.data.go.kr/B551178/")


async def test_kac_fee_consumes_complete_sdk_fields_and_preserves_source_audit() -> None:
    raw = {"parkingParkingName": "국내선 제1주차장", "siteName": "김포국제공항"}
    item = ParkingFee(
        airport_code="GMP", airport_name="김포국제공항", parking_name="국내선 제1주차장",
        small_basic_minutes=30, small_basic_fee=1000, small_daily_max_fee=20000,
        small_free_minutes=10, small_unit_minutes=15, small_unit_fee=500,
        small_holiday_basic_minutes=30, small_holiday_basic_fee=1000, small_holiday_daily_max_fee=30000,
        small_holiday_free_minutes=10, small_holiday_unit_minutes=15, small_holiday_unit_fee=500,
        large_basic_minutes=None, large_basic_fee=None, large_daily_max_fee=None, raw=raw,
    )
    mock_client = _mock_krairport_client(parking_fees=[item])
    with patch("app.services.collection.KrairportClient", return_value=mock_client) as sdk_factory:
        response = await KrairportPublicDataClient(Settings(data_go_kr_service_key="test-key")).fetch_kac_fee("GMP")
    assert sdk_factory.call_args.kwargs["retries"] == 0
    mock_client.__aenter__.return_value.parking_fees.assert_awaited_once_with(airport_code="GMP")
    mock_client.__aenter__.return_value.kac_raw_items.assert_not_awaited()
    assert json.loads(response.body_text) == [raw]
    assert response.request_params == {"schAirportCode": "GMP"}
    assert response.fee_rules is not None and len(response.fee_rules) == 2
    assert {rule.vehicle_size for rule in response.fee_rules} == {"small"}
    assert {rule.day_type: rule.daily_max_fee for rule in response.fee_rules} == {"weekday": 20000, "holiday": 30000}


async def test_krairport_client_rate_limit_error_propagates_with_detectable_message() -> None:
    """`is_upstream_rate_limit_error` pattern-matches on the exception's `str()`.

    krairport raises `KrairportRateLimitError` with the upstream `resultMsg`
    verbatim as its message, so the marker text must survive unchanged
    through `KrairportPublicDataClient` for the existing backoff logic
    (`CollectionService._safe_fetch` -> `is_upstream_rate_limit_error`) to
    still trip correctly now that the fetch layer is krairport, not raw httpx.
    """

    settings = Settings(data_go_kr_service_key="test-key")
    upstream_error = KrairportRateLimitError("LIMITED NUMBER OF SERVICE REQUESTS EXCEEDS ERROR.")

    with patch(
        "app.services.collection.KrairportClient",
        return_value=_mock_krairport_client(parking_raw_set=upstream_error),
    ):
        with pytest.raises(KrairportRateLimitError) as exc_info:
            await KrairportPublicDataClient(settings).fetch_kac_parking()

    assert is_upstream_rate_limit_error(str(exc_info.value))


# 적대 리뷰 L1/L2(2026-10-04): 수집 오류 원문이 DB·로그로 갈 때 서비스 키는 원문·URL 인코딩 형태 모두
# flight_status와 같은 sanitizer로 가려진다(정상 경로의 로그와 예외 경로의 DB 기록 둘 다).
_SECRET_KEY = "RAW+KEY/abc=="
_LEAKY = f"401 for url 'https://apis.data.go.kr/x?serviceKey=RAW%2BKEY%2Fabc%3D%3D&a=1' key={_SECRET_KEY}"


def _secret_free(text: str) -> bool:
    return "RAW+KEY" not in text and "RAW%2BKEY" not in text


def _leak_settings(tmp_path) -> Settings:
    return Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'leak.sqlite3'}",
        seed_sample_data=False,
        enable_scheduler=False,
        data_go_kr_service_key=_SECRET_KEY,
        enable_incheon_collection=False,
        enable_incheon_fee_collection=False,
        enable_fee_collection=False,
        airport_codes_csv="GMP",
    )


def test_collection_error_log_redacts_service_key_variants(tmp_path, caplog) -> None:
    from fastapi.testclient import TestClient

    from app.main import create_app

    settings = _leak_settings(tmp_path)
    fixture = FixturePublicDataClient()
    fixture.fetch_kac_parking = AsyncMock(side_effect=RuntimeError(_LEAKY))
    with TestClient(create_app(settings)) as client:
        service = CollectionService(settings, client=fixture)

        async def run() -> dict:
            async with client.app.state.session_factory() as session:
                return await service.collect(session, trigger="manual")

        with caplog.at_level("WARNING", logger="app.services.collection"):
            summary = asyncio.run(run())

    assert summary["status"] == "failed"
    logged = "\n".join(record.getMessage() for record in caplog.records)
    assert "serviceKey=<redacted>" in logged
    assert _secret_free(logged)


def test_collection_crash_stores_redacted_error(tmp_path) -> None:
    from fastapi.testclient import TestClient
    from sqlalchemy import select

    from app.main import create_app
    from app.models import CollectionRun

    settings = _leak_settings(tmp_path)
    with TestClient(create_app(settings)) as client:
        service = CollectionService(settings, client=FixturePublicDataClient())
        service._store_observations = AsyncMock(side_effect=RuntimeError(_LEAKY))

        async def run() -> list[str | None]:
            async with client.app.state.session_factory() as session:
                with pytest.raises(RuntimeError):
                    await service.collect(session, trigger="manual")
            async with client.app.state.session_factory() as session:
                return list((await session.execute(select(CollectionRun.error_message))).scalars())

        stored = asyncio.run(run())

    assert stored and all(message and _secret_free(message) for message in stored)


# 정상 경로(예외가 collect 밖으로 나가지 않는 경로)도 DB에 원문을 남기지 않는다:
# collection_runs.error_message와 raw_api_responses.parse_error 둘 다 같은 sanitizer를 거친다.
def _stored_error_text(client, service: CollectionService) -> tuple[dict, list[str | None], list[str | None]]:
    from sqlalchemy import select

    from app.models import CollectionRun, RawApiResponse

    async def run() -> tuple[dict, list[str | None], list[str | None]]:
        async with client.app.state.session_factory() as session:
            summary = await service.collect(session, trigger="manual")
        async with client.app.state.session_factory() as session:
            runs = list((await session.execute(select(CollectionRun.error_message))).scalars())
            raws = list((await session.execute(select(RawApiResponse.parse_error))).scalars())
        return summary, runs, raws

    return asyncio.run(run())


def test_collection_fetch_failure_stores_redacted_run_and_raw_errors(tmp_path) -> None:
    from fastapi.testclient import TestClient

    from app.main import create_app

    settings = _leak_settings(tmp_path)
    fixture = FixturePublicDataClient()
    fixture.fetch_kac_parking = AsyncMock(side_effect=RuntimeError(_LEAKY))
    with TestClient(create_app(settings)) as client:
        summary, runs, raws = _stored_error_text(client, CollectionService(settings, client=fixture))

    assert [message for message in runs if message], runs
    assert [error for error in raws if error], raws
    stored = [text for text in (*runs, *raws, *summary["errors"]) if text]
    assert all(_secret_free(text) for text in stored), stored
    assert all("serviceKey=<redacted>" in text for text in stored), stored


def test_collection_validation_failure_stores_redacted_parse_error(tmp_path) -> None:
    from fastapi.testclient import TestClient

    from app.main import create_app

    settings = _leak_settings(tmp_path)
    with TestClient(create_app(settings)) as client:
        with patch("app.services.collection.validate_source_response_body", side_effect=ValueError(_LEAKY)):
            summary, runs, raws = _stored_error_text(
                client, CollectionService(settings, client=FixturePublicDataClient())
            )

    assert [error for error in raws if error], raws
    stored = [text for text in (*runs, *raws, *summary["errors"]) if text]
    assert stored and all(_secret_free(text) for text in stored), stored


def test_rate_limit_detection_survives_redacted_error_message(tmp_path) -> None:
    """`get_upstream_rate_limit_state`는 저장된 error_message의 표지를 읽는다 — 가린 뒤에도 표지가 남아야 한다."""
    from fastapi.testclient import TestClient

    from app.main import create_app

    settings = _leak_settings(tmp_path)
    upstream_error = KrairportRateLimitError(f"LIMITED NUMBER OF SERVICE REQUESTS EXCEEDS ERROR. {_LEAKY}")
    with TestClient(create_app(settings)) as client:
        with patch(
            "app.services.collection.KrairportClient",
            return_value=_mock_krairport_client(parking_raw_set=upstream_error),
        ):
            service = CollectionService(settings, client=KrairportPublicDataClient(settings))
            assert service.client_mode == "live"
            summary, runs, _ = _stored_error_text(client, service)

        async def state():
            async with client.app.state.session_factory() as session:
                return await service.get_upstream_rate_limit_state(session)

        rate_limit_state = asyncio.run(state())

    assert summary["status"] == "failed"
    assert [message for message in runs if message] and all(_secret_free(m) for m in runs if m), runs
    assert rate_limit_state.is_blocked, rate_limit_state
    assert rate_limit_state.blocked_until is not None
