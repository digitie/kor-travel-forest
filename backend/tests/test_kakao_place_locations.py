"""카카오 장소 검색의 오매칭·호출 예산·저장 회귀."""

from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
import pytest
from sqlalchemy import func, select

from app.core.config import Settings
from app.core.time_utils import now_utc
from app.db.session import create_engine_and_session_factory, init_database
from app.models import BusTerminalReference, FerryPort, RawApiResponse
from app.services.kakao_place_locations import KakaoPlaceCollectionService, choose_kakao_location
from app.services.provider_status import provider_status


def place(name: str, category: str, *, x: str = "126.5", y: str = "36.3",
          address: str = "전남광주통합특별시 여수시") -> dict:
    # 카카오 키워드 검색 문서의 실제 키 집합 — 라이브러리 형식 변경 검사가 키 부재를 실패로 본다.
    return {"id": "K1", "place_name": name, "category_name": category, "category_group_code": "",
            "category_group_name": "", "phone": "", "address_name": address, "road_address_name": "",
            "x": x, "y": y, "place_url": "http://place.map.kakao.com/1", "distance": ""}


def test_kakao_match_requires_exact_name_category_region_and_single_point() -> None:
    correct = place("강릉시외버스터미널", "교통,수송 > 교통시설 > 고속,시외버스터미널",
                    address="강원특별자치도 강릉시", x="128.8", y="37.7")
    assert choose_kakao_location([correct], query="강릉시외버스터미널", kind="bus", city_name="강원도") is not None
    assert choose_kakao_location([correct], query="강릉고속버스터미널", kind="bus", city_name="강원도") is None
    assert choose_kakao_location([correct], query="강릉시외버스터미널", kind="bus",
                                 city_name="강원도", service_type="express") is None
    assert choose_kakao_location([correct], query="강릉시외버스터미널", kind="bus", city_name="경기도") is None
    assert choose_kakao_location([correct, {**correct, "x": "128.9"}],
                                 query="강릉시외버스터미널", kind="bus", city_name="강원도") is None
    assert choose_kakao_location([place("대천항", "관광명소")], query="대천항", kind="port") is None
    assert choose_kakao_location([place("대천항", "교통,수송 > 교통시설 > 항구,포구")],
                                 query="대천항", kind="port") is not None


class FakeKakaoClient(httpx.AsyncClient):
    """수집기가 만드는 httpx 클라이언트. 실제 요청은 MockForest가 받는다(KakaoLocalClient가 보냄)."""

    calls: list[str] = []
    status_code = 200
    incomplete = False

    def __init__(self, **kwargs) -> None:
        assert "headers" not in kwargs  # 키 헤더는 KakaoLocalClient가 요청마다 붙인다.
        super().__init__(transport=httpx.MockTransport(self._handle), **kwargs)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"].startswith("KakaoAK ")
        assert (request.url.host, request.url.path) == ("dapi.kakao.com", "/v2/local/search/keyword.json")
        assert request.url.params["page"] == "1" and request.url.params["size"] == "15"
        query = request.url.params["query"]
        type(self).calls.append(query)
        if "시외버스터미널" in query:
            items = [place(query, "교통,수송 > 교통시설 > 고속,시외버스터미널",
                           address="강원특별자치도 강릉시", x="128.8", y="37.7")]
        else:
            items = [place(query, "교통,수송 > 교통시설 > 항구,포구")]
        if self.status_code != 200:
            return httpx.Response(self.status_code, json={"errorType": "Error", "message": "fail"})
        return httpx.Response(200, json={"meta": {"is_end": not self.incomplete, "total_count": len(items),
            "pageable_count": len(items)}, "documents": items})


def test_kakao_collection_persists_only_verified_coordinates_and_reuses_receipts(tmp_path: Path,
                                                                                     monkeypatch) -> None:
    async def no_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr("app.services.kakao_place_locations.asyncio.sleep", no_sleep)
    FakeKakaoClient.calls = []
    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'kakao.sqlite3'}",
                        seed_sample_data=False, kakao_place_collection_enabled=True,
                        kakao_rest_api_key="test-key")
    engine, factory = create_engine_and_session_factory(settings.database_url)

    async def run() -> None:
        await init_database(engine)
        now = now_utc()
        async with factory() as session:
            session.add(BusTerminalReference(source="data_go_kr_tago", service_type="intercity",
                terminal_id="B1", terminal_name="강릉", city_name="강원도",
                first_seen_at=now, last_seen_at=now, raw_item_json={}))
            session.add(FerryPort(source="data_go_kr_maritime", port_id="P1", port_name="대천",
                first_seen_at=now, last_seen_at=now, raw_item_json={}))
            await session.commit()
            first = await KakaoPlaceCollectionService(settings, client_factory=FakeKakaoClient).collect(session)
            assert first["status"] == "success"
            assert (first["provider_calls"], first["bus_locations"], first["port_locations"]) == (2, 1, 1)
            bus = await session.scalar(select(BusTerminalReference))
            port = await session.scalar(select(FerryPort))
            assert bus.location_source == port.location_source == "kakao_place"
            assert bus.latitude == 37.7 and port.longitude == 126.5
            assert (await session.scalar(select(func.count()).select_from(RawApiResponse))) == 2
            catalog = await provider_status(session, settings)
            kakao = next(item for item in catalog.items if item.source == "kakao_place")
            assert kakao.enabled is True and kakao.status == "success"
            assert kakao.job_name == "kakao_place_location_collection_job"
            second = await KakaoPlaceCollectionService(settings, client_factory=FakeKakaoClient).collect(session)
            assert second["provider_calls"] == 0
        await engine.dispose()

    asyncio.run(run())
    assert FakeKakaoClient.calls == ["강릉시외버스터미널", "대천항"]


def test_kakao_quota_stops_before_second_call(tmp_path: Path, monkeypatch) -> None:
    async def no_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr("app.services.kakao_place_locations.asyncio.sleep", no_sleep)
    FakeKakaoClient.calls = []
    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'quota.sqlite3'}",
                        seed_sample_data=False, kakao_place_collection_enabled=True,
                        kakao_rest_api_key="test-key", kakao_place_max_calls_per_day=1)
    engine, factory = create_engine_and_session_factory(settings.database_url)

    async def run() -> None:
        await init_database(engine)
        now = now_utc()
        async with factory() as session:
            session.add(BusTerminalReference(source="data_go_kr_tago", service_type="intercity",
                terminal_id="B1", terminal_name="강릉", city_name="강원도",
                first_seen_at=now, last_seen_at=now, raw_item_json={}))
            session.add(FerryPort(source="data_go_kr_maritime", port_id="P1", port_name="대천",
                first_seen_at=now, last_seen_at=now, raw_item_json={}))
            await session.commit()
            result = await KakaoPlaceCollectionService(settings, client_factory=FakeKakaoClient).collect(session)
            assert result["status"] == "partial_success"
            assert result["provider_calls"] == 1 and result["deferred"] == 1
        await engine.dispose()

    asyncio.run(run())
    assert FakeKakaoClient.calls == ["강릉시외버스터미널"]


@pytest.mark.parametrize("status_code,incomplete", [(200, True), (429, False)])
def test_kakao_incomplete_and_quota_error_never_persist_coordinates(
    tmp_path: Path, monkeypatch, status_code: int, incomplete: bool,
) -> None:
    async def no_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr("app.services.kakao_place_locations.asyncio.sleep", no_sleep)
    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'incomplete.sqlite3'}",
                        seed_sample_data=False, kakao_place_collection_enabled=True,
                        kakao_rest_api_key="test-key")
    engine, factory = create_engine_and_session_factory(settings.database_url)

    async def run() -> None:
        await init_database(engine)
        now = now_utc()
        async with factory() as session:
            session.add(FerryPort(source="data_go_kr_maritime", port_id="P1", port_name="대천",
                first_seen_at=now, last_seen_at=now, raw_item_json={}))
            await session.commit()
            FakeKakaoClient.incomplete = incomplete
            FakeKakaoClient.status_code = status_code
            result = await KakaoPlaceCollectionService(settings, client_factory=FakeKakaoClient).collect(session)
            assert result["status"] == ("success" if incomplete else "partial_success")
            assert result["incomplete"] == int(incomplete)
            assert (await session.scalar(select(FerryPort))).latitude is None
            assert (await session.scalar(select(RawApiResponse))).parse_status == (
                "incomplete" if incomplete else "failed"
            )
        await engine.dispose()

    try:
        asyncio.run(run())
    finally:
        FakeKakaoClient.incomplete = False
        FakeKakaoClient.status_code = 200


def test_kakao_429_cools_down_the_key_across_runs(tmp_path: Path, monkeypatch) -> None:
    async def no_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr("app.services.kakao_place_locations.asyncio.sleep", no_sleep)
    FakeKakaoClient.calls = []
    FakeKakaoClient.status_code = 429
    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'cooldown.sqlite3'}",
                        seed_sample_data=False, kakao_place_collection_enabled=True,
                        kakao_rest_api_key="test-key")
    engine, factory = create_engine_and_session_factory(settings.database_url)

    async def run() -> None:
        await init_database(engine)
        now = now_utc()
        async with factory() as session:
            for port_id, name in (("P1", "대천"), ("P2", "여수")):
                session.add(FerryPort(source="data_go_kr_maritime", port_id=port_id, port_name=name,
                    first_seen_at=now, last_seen_at=now, raw_item_json={}))
            await session.commit()
            service = KakaoPlaceCollectionService(settings, client_factory=FakeKakaoClient)
            first = await service.collect(session)
            second = await service.collect(session)
            assert first["provider_calls"] == 1
            assert second["provider_calls"] == 0 and second["deferred"] == 2
            assert len(FakeKakaoClient.calls) == 1
            FakeKakaoClient.status_code = 200
            rotated = settings.model_copy(update={"kakao_rest_api_key": "rotated-test-key"})
            third = await KakaoPlaceCollectionService(rotated, client_factory=FakeKakaoClient).collect(session)
            assert third["provider_calls"] == third["port_locations"] == 2
            assert len(FakeKakaoClient.calls) == 3
            no_targets = await service.collect(session)
            assert no_targets["status"] == "success" and no_targets["deferred"] == 0
        await engine.dispose()

    try:
        asyncio.run(run())
    finally:
        FakeKakaoClient.status_code = 200


def test_kakao_city_correction_bypasses_old_receipt(tmp_path: Path, monkeypatch) -> None:
    async def no_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr("app.services.kakao_place_locations.asyncio.sleep", no_sleep)
    FakeKakaoClient.calls = []
    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'city.sqlite3'}",
                        seed_sample_data=False, kakao_place_collection_enabled=True,
                        kakao_rest_api_key="test-key")
    engine, factory = create_engine_and_session_factory(settings.database_url)

    async def run() -> None:
        await init_database(engine)
        now = now_utc()
        async with factory() as session:
            session.add(BusTerminalReference(source="data_go_kr_tago", service_type="intercity",
                terminal_id="B1", terminal_name="강릉", city_name="강원도",
                first_seen_at=now, last_seen_at=now, raw_item_json={}))
            session.add(RawApiResponse(source="kakao_place", endpoint="kakao:bus:intercity:B1",
                request_params_json={"query": "강릉시외버스터미널", "name": "강릉", "city_name": "경기도"},
                status_code=200, body_text="{}", received_at=now, parse_status="success"))
            await session.commit()
            result = await KakaoPlaceCollectionService(settings, client_factory=FakeKakaoClient).collect(session)
            assert result["provider_calls"] == 1
        await engine.dispose()

    asyncio.run(run())
    assert FakeKakaoClient.calls == ["강릉시외버스터미널"]


def test_kakao_auth_recovery_can_retry_without_waiting_a_day(tmp_path: Path, monkeypatch) -> None:
    async def no_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr("app.services.kakao_place_locations.asyncio.sleep", no_sleep)
    FakeKakaoClient.calls = []
    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'auth.sqlite3'}",
                        seed_sample_data=False, kakao_place_collection_enabled=True,
                        kakao_rest_api_key="test-key")
    engine, factory = create_engine_and_session_factory(settings.database_url)

    async def run() -> None:
        await init_database(engine)
        now = now_utc()
        async with factory() as session:
            session.add(FerryPort(source="data_go_kr_maritime", port_id="P1", port_name="대천",
                first_seen_at=now, last_seen_at=now, raw_item_json={}))
            await session.commit()
            FakeKakaoClient.status_code = 401
            first = await KakaoPlaceCollectionService(settings, client_factory=FakeKakaoClient).collect(session)
            FakeKakaoClient.status_code = 200
            second = await KakaoPlaceCollectionService(settings, client_factory=FakeKakaoClient).collect(session)
            assert first["provider_calls"] == second["provider_calls"] == 1
            assert second["port_locations"] == 1
        await engine.dispose()

    try:
        asyncio.run(run())
    finally:
        FakeKakaoClient.status_code = 200
    assert FakeKakaoClient.calls == ["대천항", "대천항"]


@pytest.mark.parametrize("failures,age_hours,expect_call", [
    (1, 23, True),    # 연속 실패 1번: 1일(여유 2시간 뺌) 뒤 다시 부른다(예전과 같은 하루 주기)
    (2, 23, False),   # 연속 실패 2번: 2일 대기
    (2, 47, True),
    (3, 93, False),   # 연속 실패 3번: 4일 대기(여유 2시간 뺀 94시간)
    (3, 95, True),
])
def test_kakao_failed_target_waits_exponentially_like_vworld(tmp_path: Path, monkeypatch, failures, age_hours,
                                                             expect_call) -> None:
    """결정적으로 실패하는 대상 하나가 매일 호출·매일 job FAILURE를 만들지 않는다(호출 전량 실패 = run 실패, 2026-11-24).

    예전 카카오 실패 영수증은 1일 고정이었다. 키 전체 문제(401/403/429)는 세지도 끊지도 않는다.
    """
    from datetime import timedelta

    async def no_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr("app.services.kakao_place_locations.asyncio.sleep", no_sleep)
    FakeKakaoClient.calls = []
    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'backoff.sqlite3'}",
                        seed_sample_data=False, kakao_place_collection_enabled=True,
                        kakao_rest_api_key="test-key")
    engine, factory = create_engine_and_session_factory(settings.database_url)

    async def run() -> dict:
        await init_database(engine)
        now = now_utc()
        async with factory() as session:
            session.add(FerryPort(source="data_go_kr_maritime", port_id="P1", port_name="대천",
                first_seen_at=now, last_seen_at=now, raw_item_json={}))
            params = {"query": "대천항", "name": "대천", "city_name": None}
            latest = now - timedelta(hours=age_hours)
            for index in range(failures):
                session.add(RawApiResponse(source="kakao_place", endpoint="kakao:port:P1", request_params_json=params,
                    status_code=500, body_text="null", received_at=latest - timedelta(days=index * 2, minutes=index),
                    parse_status="failed", parse_error="HTTPStatusError"))
            # 키 전체 문제(인증)는 연속 실패를 끊지 않는다.
            session.add(RawApiResponse(source="kakao_place", endpoint="kakao:port:P1", request_params_json=params,
                status_code=401, body_text="null", received_at=latest - timedelta(minutes=30),
                parse_status="failed", parse_error="HTTPStatusError"))
            await session.commit()
            result = await KakaoPlaceCollectionService(settings, client_factory=FakeKakaoClient).collect(session)
        await engine.dispose()
        return result

    result = asyncio.run(run())
    assert FakeKakaoClient.calls == (["대천항"] if expect_call else [])
    assert result["provider_calls"] == int(expect_call)
    assert result["backoff_skipped"] == int(not expect_call)


def test_kakao_schema_drift_is_recorded_as_failed_receipt(tmp_path: Path, monkeypatch) -> None:
    """원천이 키 이름을 바꾸면(모든 문서에서 place_name 부재) 조용히 unmatched가 아니라 원천 전체 형식 변경이다.

    대상이 여럿이어도 첫 호출에서 실행을 실패시키고(영수증 1장, 실행 기록에 사라진 필드), 영수증은 #329의 원천 전체
    drift 표지로 남아 대상별 지수 대기에 세지 않으며, 다음 실행에서 대기 없이 바로 다시 확인한다.
    """
    from app.models import CollectionRun
    from app.services.kakao_place_locations import _failed_target_wait
    from app.services.place_locations import FAILED_TARGET_BACKOFF_SLACK, failed_target_backoff
    from app.services.schema_drift import is_source_wide_drift_record
    from placesapi import PlacesApiSchemaDriftError

    async def no_sleep(_seconds: float) -> None:
        return None

    class DriftedKakaoClient(FakeKakaoClient):
        def _handle(self, request: httpx.Request) -> httpx.Response:
            item = place(request.url.params["query"], "교통,수송 > 교통시설 > 항구,포구")
            item["placeName"] = item.pop("place_name")
            return httpx.Response(200, json={"meta": {"is_end": True, "total_count": 1, "pageable_count": 1},
                                             "documents": [item]})

    monkeypatch.setattr("app.services.kakao_place_locations.asyncio.sleep", no_sleep)
    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'drift.sqlite3'}",
                        seed_sample_data=False, kakao_place_collection_enabled=True,
                        kakao_rest_api_key="test-key")
    engine, factory = create_engine_and_session_factory(settings.database_url)

    async def run() -> None:
        await init_database(engine)
        now = now_utc()
        async with factory() as session:
            for port_id, name in (("P1", "대천"), ("P2", "여수"), ("P3", "목포")):
                session.add(FerryPort(source="data_go_kr_maritime", port_id=port_id, port_name=name,
                    first_seen_at=now, last_seen_at=now, raw_item_json={}))
            await session.commit()
            service = KakaoPlaceCollectionService(settings, client_factory=DriftedKakaoClient)
            with pytest.raises(PlacesApiSchemaDriftError):
                await service.collect(session)
            receipts = (await session.scalars(select(RawApiResponse))).all()
            assert len(receipts) == 1  # 첫 호출에서 멈추고 한 번만 기록한다
            assert receipts[0].parse_status == "failed"
            assert is_source_wide_drift_record(receipts[0].parse_error)
            assert "place_name" in receipts[0].parse_error and "test-key" not in receipts[0].parse_error
            failed_run = await session.scalar(select(CollectionRun))
            assert failed_run.status == "failed" and "PlacesApiSchemaDriftError" in failed_run.error_message
            assert all(port.latitude is None for port in (await session.scalars(select(FerryPort))).all())
            # 다음 실행은 대상별 대기 없이 바로 다시 확인한다(실행당 호출 1회).
            with pytest.raises(PlacesApiSchemaDriftError):
                await service.collect(session)
            receipts = (await session.scalars(select(RawApiResponse))).all()
            assert len(receipts) == 2 and len({r.endpoint for r in receipts}) == 1
            # 원천 전체 drift 영수증은 연속 실패로 세지 않는다(0번 실패의 대기).
            assert await _failed_target_wait(session, receipts[0].endpoint) == (
                failed_target_backoff(0) - FAILED_TARGET_BACKOFF_SLACK
            )
        await engine.dispose()

    asyncio.run(run())


def test_kakao_failed_receipt_keeps_http_status_and_hides_key(tmp_path: Path, monkeypatch) -> None:
    """실패 영수증은 예전처럼 HTTP 상태와 예외 종류만 남긴다(키·본문은 남기지 않는다)."""

    async def no_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr("app.services.kakao_place_locations.asyncio.sleep", no_sleep)
    FakeKakaoClient.status_code = 403
    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'forbidden.sqlite3'}",
                        seed_sample_data=False, kakao_place_collection_enabled=True,
                        kakao_rest_api_key="secret-kakao-key")
    engine, factory = create_engine_and_session_factory(settings.database_url)

    async def run() -> None:
        await init_database(engine)
        now = now_utc()
        async with factory() as session:
            for port_id, name in (("P1", "대천"), ("P2", "여수")):
                session.add(FerryPort(source="data_go_kr_maritime", port_id=port_id, port_name=name,
                    first_seen_at=now, last_seen_at=now, raw_item_json={}))
            await session.commit()
            result = await KakaoPlaceCollectionService(settings, client_factory=FakeKakaoClient).collect(session)
            assert result["provider_calls"] == 1 and result["provider_blocked"] == 1  # 키 전체 문제라 바로 멈춘다
            receipt = await session.scalar(select(RawApiResponse))
            assert (receipt.status_code, receipt.parse_error) == (403, "PlacesApiAuthError")
            assert "secret-kakao-key" not in (receipt.body_text or "") + (receipt.parse_error or "")
        await engine.dispose()

    try:
        asyncio.run(run())
    finally:
        FakeKakaoClient.status_code = 200


def test_kakao_quota_body_code_is_stored_as_429_and_cools_down(tmp_path: Path, monkeypatch) -> None:
    """카카오가 한도 초과를 HTTP 400 본문 코드 -10으로 줘도 영수증은 429로 남아 24시간 냉각이 걸린다(의도한 매핑)."""

    async def no_sleep(_seconds: float) -> None:
        return None

    calls: list[str] = []

    class QuotaKakaoClient(FakeKakaoClient):
        def _handle(self, request: httpx.Request) -> httpx.Response:
            calls.append(request.url.params["query"])
            return httpx.Response(400, json={"code": -10, "msg": "API limit has been exceeded."})

    monkeypatch.setattr("app.services.kakao_place_locations.asyncio.sleep", no_sleep)
    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'quota-body.sqlite3'}",
                        seed_sample_data=False, kakao_place_collection_enabled=True,
                        kakao_rest_api_key="test-key")
    engine, factory = create_engine_and_session_factory(settings.database_url)

    async def run() -> None:
        await init_database(engine)
        now = now_utc()
        async with factory() as session:
            for port_id, name in (("P1", "대천"), ("P2", "여수")):
                session.add(FerryPort(source="data_go_kr_maritime", port_id=port_id, port_name=name,
                    first_seen_at=now, last_seen_at=now, raw_item_json={}))
            await session.commit()
            service = KakaoPlaceCollectionService(settings, client_factory=QuotaKakaoClient)
            first = await service.collect(session)
            assert first["provider_calls"] == 1 and first["provider_blocked"] == 1
            receipt = await session.scalar(select(RawApiResponse))
            assert (receipt.status_code, receipt.parse_error) == (429, "PlacesApiRateLimitError")
            assert '"http_status": 400' in receipt.body_text
            second = await service.collect(session)
            assert second["provider_calls"] == 0 and second["deferred"] == 2
        await engine.dispose()

    asyncio.run(run())
    assert calls == ["대천항"]
