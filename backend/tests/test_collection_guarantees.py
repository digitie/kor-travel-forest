"""수집이 지켜야 할 약속: 받은 것만 믿고, 모두 받아야 바꾸고, 왜 실패했는지 남기고, 나을 수 있으면 다시 받는다.

실제 받기 함수를 쓰고 네트워크만 바꾼다.
"""

from __future__ import annotations

import asyncio
import gzip
import hashlib
import json
import logging
import time
from collections.abc import Callable
from datetime import timedelta
from types import SimpleNamespace
from urllib.parse import quote

import httpx
import pytest
from conftest import ADMIN_HEADERS
from dagster import DagsterInstance, DagsterRunStatus, RunRequest, build_sensor_context
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update

from app.core.time_utils import now_utc, serialize_utc
from app.db.session import create_engine_and_session_factory, init_database
from app.main import create_app
from app.models import CollectionRun, ForestCollectionState, RawApiResponse, SourceFeature, SourceFetchPage
from app.services import provider_transport, recreation_forests, trail_points
from app.services.collection_failures import RERUN_DELAY, rerun_delay
from app.services.provider_transport import ProviderTransport
from app.services.source_features import DATASETS, MOUNTAIN_COURSES, RECREATION_FORESTS, TRAIL_POINTS, SourceFeatureCollectionService
from test_mountain_sources import FILES, KEY, ROWS, archive
from test_recreation_forests import FIXTURE, HEADERS, TOKEN, forest
from test_recreation_forests import ROWS as FORESTS

PAGE = 10


def rows(count: int, start: int = 0, **values) -> list[dict]:
    return [{**ROWS["15098010"][0], "poiId": f"{index:010d}", **values} for index in range(start, start + count)]


def ok(items: list[dict], page: int, total: int) -> httpx.Response:
    return httpx.Response(200, json={"response": {"header": {"resultCode": "00"}, "body": {
        "pageNo": page, "totalCount": total, "items": {"item": items}}}})


def code(value: str) -> httpx.Response:
    return httpx.Response(200, json={"response": {"header": {"resultCode": value, "resultMsg": "x"}}})


class Network:
    """공공데이터 API와 포털 파일을 흉내 낸다. `data`는 자료 번호별 행, `answers`는 (자료, 페이지)별 다른 응답이다."""

    def __init__(self) -> None:
        self.data: dict[str, list[dict]] = {"15097947": rows(3), "15098010": rows(35)}
        self.answers: dict[tuple[str, int], Callable[[], httpx.Response]] = {}
        self.calls: list[tuple[str, int]] = []
        self.files: dict[str, bytes] = {}
        self.file_ids: dict[str, str] = {}
        self.downloads: list[str] = []

    def pages(self, subset: str = "15098010") -> list[int]:
        found = [page for name, page in self.calls if name == subset]
        self.calls.clear()
        return found

    async def handle(self, _transport, request: httpx.Request) -> httpx.Response:
        params = request.url.params
        if request.url.host == "apis.data.go.kr":
            subset = "15098010" if "fvsnStsfn" in request.url.path else "15097947"
            page, size = int(params["pageNo"]), int(params["numOfRows"])
            self.calls.append((subset, page))
            if answer := self.answers.get((subset, page)):
                return answer()
            data = self.data[subset]
            return ok(data[(page - 1) * size:page * size], page, len(data))
        if request.url.path.endswith("selectFileDataDownload.do"):
            subset = params["publicDataPk"]
            return httpx.Response(200, json={
                "status": True, "atchFileId": self.file_ids[subset], "fileDetailSn": "1",
                "dataSetFileDetailInfo": {"publicDataPk": subset, "dataNm": f"자료 {subset}"}})
        self.downloads.append(params["atchFileId"])
        subset = next((name for name, value in self.file_ids.items() if value == params["atchFileId"]), None)
        return httpx.Response(200, content=self.files[subset]) if subset else httpx.Response(503)


@pytest.fixture
def network(monkeypatch):
    value = Network()
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", lambda self, request: value.handle(self, request))
    monkeypatch.setattr(trail_points, "PAGE_SIZE", PAGE)
    return value


@pytest.fixture
def run_db(test_settings):
    test_settings.data_go_kr_service_key = KEY

    def run(body):
        async def main():
            engine, factory = create_engine_and_session_factory(test_settings.database_url)
            try:
                await init_database(engine)
                async with factory() as session:
                    return await body(session)
            finally:
                await engine.dispose()
        return asyncio.run(main())
    return run


def collector(settings, dataset, waits=None):
    async def sleep(seconds):
        if waits is not None:
            waits.append(seconds)
    return SourceFeatureCollectionService(settings, dataset, sleep=sleep)


async def saved(session) -> int:
    return await session.scalar(select(func.count()).select_from(SourceFetchPage))


async def active(session, source: str) -> dict[str, tuple]:
    session.expire_all()
    found = (await session.scalars(select(SourceFeature).where(
        SourceFeature.source == source, SourceFeature.retired_at.is_(None)))).all()
    return {row.source_entity_id: (row.revision, row.content_hash, row.last_seen_at) for row in found}


async def state_of(session) -> ForestCollectionState:
    session.expire_all()
    return await session.scalar(select(ForestCollectionState))


# 1. 거절한 자료를 다음 실행이 다시 쓰지 않는다.

def test_refused_data_is_not_reused_by_the_next_run(test_settings, run_db, network):
    async def body(session):
        service = collector(test_settings, TRAIL_POINTS)
        await service.collect(session)
        full = (await active(session, TRAIL_POINTS.key)).keys()
        network.calls.clear()
        network.data["15098010"] = rows(15)
        with pytest.raises(Exception, match="Shrunk|사라졌습니다"):
            await service.collect(session)
        assert await saved(session) == 0
        network.calls.clear()

        # 원천이 돌아온 뒤에는 상한을 올려 실행해도 정상 항목을 내리지 않는다.
        network.data["15098010"] = rows(35)
        test_settings.source_feature_max_absent_ratio = 1.0
        result = await service.collect(session)
        assert network.pages() == [1, 2, 3, 4] and result["retired"] == 0
        assert (await active(session, TRAIL_POINTS.key)).keys() == full
    run_db(body)


def test_no_data_answer_is_not_saved(test_settings, run_db, network):
    async def body(session):
        service = collector(test_settings, TRAIL_POINTS)
        network.answers["15098010", 1] = lambda: code("03")
        with pytest.raises(Exception, match="저장할 항목이 없습니다"):
            await service.collect(session)
        assert await saved(session) == 0
        network.answers.clear()
        network.calls.clear()
        assert (await service.collect(session))["stored"] == 38 and network.pages() == [1, 2, 3, 4]
    run_db(body)


@pytest.mark.parametrize("empty", ["15097947", "15098010"])
def test_no_data_answer_is_not_saved_when_the_other_subset_fails(test_settings, run_db, network, empty):
    """둘 다 받으면 저장한 페이지를 모두 지운다. 다른 자료가 실패해 페이지가 남는 경우에만 저장 여부가 드러난다."""
    failed = next(subset for subset in network.data if subset != empty)

    async def body(session):
        network.answers[empty, 1] = lambda: code("03")
        network.answers[failed, 1] = lambda: httpx.Response(504)
        with pytest.raises(Exception, match=f"{failed} 1페이지"):
            await collector(test_settings, TRAIL_POINTS).collect(session)
        assert await saved(session) == 0
    run_db(body)


# 2. 한도·키·서버 오류는 받은 페이지를 지우지 않고 원인을 남긴다.

@pytest.mark.parametrize(("answer", "expected", "detail", "attempts"), [
    (lambda: code("22"), "PROVIDER_RATE_LIMIT", "결과 코드 22", 1),
    (lambda: code("30"), "PROVIDER_AUTH", "결과 코드 30", 1),
    (lambda: httpx.Response(401), "PROVIDER_AUTH", "HTTP 401", 1),
    (lambda: httpx.Response(504), "PROVIDER_UNAVAILABLE", "HTTP 504", 6),
    (lambda: code("05"), "PROVIDER_UNAVAILABLE", "결과 코드 05", 6),
])
def test_provider_errors_keep_received_pages_and_the_reason(test_settings, run_db, network, answer, expected, detail, attempts):
    async def body(session):
        service = collector(test_settings, TRAIL_POINTS)
        network.answers["15098010", 3] = answer
        with pytest.raises(Exception, match="15098010 3페이지"):
            await service.collect(session)
        # 끝까지 받은 다른 자료의 한 페이지도 남는다.
        assert network.pages() == [1, 2, *[3] * attempts] and await saved(session) == 3
        state = await state_of(session)
        assert detail in state.last_error and KEY not in state.last_error
        assert state.last_error_code == expected
        network.answers.clear()
        await service.collect(session)
        # 끝까지 받은 자료는 마지막 페이지만 다시 받아 원천이 그대로인지 본다.
        assert network.calls == [("15097947", 1), ("15098010", 3), ("15098010", 4)] and await saved(session) == 0
    run_db(body)


@pytest.mark.parametrize(("change", "pages"), [
    (None, [4]),
    ({"crtrDt": "2026-12-16 02:37:13"}, [4, 1, 2, 3, 4]),
    ({"count": 36}, [4, 1, 2, 3, 4]),
], ids=["그대로", "새로 만듦", "건수가 바뀜"])
def test_finished_subset_is_checked_against_the_source_before_reuse(test_settings, run_db, network, change, pages):
    before = {"crtrDt": "2026-12-15 02:37:13"}

    async def body(session):
        service = collector(test_settings, TRAIL_POINTS)
        network.data["15098010"] = rows(35, **before)
        network.answers["15097947", 1] = lambda: httpx.Response(504)
        with pytest.raises(Exception, match="15097947 1페이지"):
            await service.collect(session)
        assert await saved(session) == 4
        # 5시간 전에 받은 것으로 바꾼다. SQLite는 SQL에서 날짜를 빼지 못하므로 시각은 여기서 정한다.
        await session.execute(update(SourceFetchPage).values(fetched_at=now_utc() - timedelta(hours=5)))
        await session.commit()
        network.answers.clear()
        network.calls.clear()
        if change:
            network.data["15098010"] = rows(change.get("count", 35), **{**before, **{
                key: value for key, value in change.items() if key != "count"}}, placeNm="새 이름")
        started = now_utc()
        result = await service.collect(session)
        assert network.pages() == pages
        assert result["subsets"]["15098010"]["stored"] == (change or {}).get("count", 35)
        # 다시 쓴 자료가 있으면 마지막 성공은 그것을 받은 시각이다. 모두 새로 받았으면 이 실행의 시각이다.
        state = await state_of(session)
        age = started - serialize_utc(state.last_success_at)
        assert (age > timedelta(hours=4)) is (change is None) and state.last_error is None
        received = await session.scalar(select(RawApiResponse.received_at))
        assert received == state.last_success_at
        names = set((await session.scalars(select(SourceFeature.name).where(SourceFeature.subset == "15098010"))).all())
        assert (names == {"새 이름"}) is bool(change)
    run_db(body)


def test_expired_first_pages_do_not_block_saving_again(test_settings, run_db, network):
    async def body(session):
        service = collector(test_settings, TRAIL_POINTS)
        network.answers["15098010", 4] = lambda: httpx.Response(504)
        with pytest.raises(Exception, match="15098010 4페이지"):
            await service.collect(session)
        await session.execute(update(SourceFetchPage).where(SourceFetchPage.page == 1).values(
            fetched_at=SourceFetchPage.fetched_at - trail_points.SAVED_PAGE_MAX_AGE - timedelta(hours=1)))
        await session.commit()
        network.answers.clear()
        network.calls.clear()
        assert (await service.collect(session))["stored"] == 38 and network.pages() == [1, 2, 3, 4]
    run_db(body)


# 점검 화면은 HTTP 200으로 와도 일시 오류다. 형식이 바뀐 것으로 보면 사람이 고칠 때까지 멈춘다.

MAINTENANCE = b"\xef\xbb\xbf\n<!DOCTYPE html>\n<html lang='ko'><body>\xec\xa0\x90\xea\xb2\x80 \xec\xa4\x91</body></html>"


@pytest.mark.parametrize("dataset", [TRAIL_POINTS, MOUNTAIN_COURSES, RECREATION_FORESTS], ids=lambda item: item.key)
def test_maintenance_page_is_a_temporary_failure(test_settings, run_db, monkeypatch, dataset):
    calls = []

    async def maintenance(_transport, request):
        calls.append(request.url.path)
        return httpx.Response(200, headers={"content-type": "text/html", "content-encoding": "gzip"}, content=gzip.compress(MAINTENANCE))

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", maintenance)

    async def body(session):
        with pytest.raises(Exception) as caught:
            await collector(test_settings, dataset).collect(session)
        assert (await state_of(session)).last_error_code == "PROVIDER_UNAVAILABLE" and rerun_delay(caught.value)
        assert len(calls) > max(len(dataset.subsets), 1)
    run_db(body)


@pytest.mark.parametrize(("content", "status"), [
    (b"<!-- x -->\n" * 3 + b"<html><body/></html>", 503),
    (b"<!-- a > b -- c -->" + b"<!DOCTYPE html>", 503),
    (b"<!-- x -->" * 2000 + b"<OpenAPI_ServiceResponse/>", 200),
    (b"<!--" * 2000, 200),
    (b"<!-- x -->" * 2000 + b"<html/>", 200),  # 앞 1,024바이트만 본다
], ids=["comments", "doctype", "many", "unclosed", "beyond-head"])
def test_html_check_is_fast_and_looks_only_at_the_head(content, status):
    async def main():
        transport = ProviderTransport(httpx.MockTransport(lambda _request: httpx.Response(200, content=content)))
        async with httpx.AsyncClient(transport=transport) as client:
            return await client.get("https://www.data.go.kr/x")
    started = time.perf_counter()
    assert asyncio.run(main()).status_code == status
    # 자르지 않은 본문에서도 주석 수에 비례하는 시간만 쓴다.
    provider_transport._HTML.match(content)
    assert time.perf_counter() - started < 2


#: 포털이 실제로 보내는 모양. 파일 이름의 한글을 그대로 넣는다.
DISPOSITION = (b"Content-Disposition", 'attachment; filename="숲길.zip"'.encode())


@pytest.mark.parametrize("content", [
    b'{"note": "<html>"}', b"<?xml version='1.0'?><OpenAPI_ServiceResponse/>", b"PK\x03\x04" + b"<html>" * 1000, b""])
def test_other_answers_pass_through_unchanged(content):
    async def main():
        transport = ProviderTransport(httpx.MockTransport(lambda _request: httpx.Response(
            200, headers=[(b"content-type", b"text/html"), (b"content-encoding", b"gzip"), DISPOSITION], content=gzip.compress(content))))
        async with httpx.AsyncClient(transport=transport) as client:
            return await client.get("https://www.data.go.kr/x")
    response = asyncio.run(main())
    assert response.status_code == 200 and response.content == content
    assert DISPOSITION in response.headers.raw


# 3. 자료 하나라도 실패하면 활성 집합이 그대로다.

def test_one_failed_subset_leaves_the_exported_set_untouched(test_settings, network):
    test_settings.data_go_kr_service_key = KEY
    test_settings.forest_service_export_token = TOKEN
    test_settings.trusted_hosts_csv = "testserver,127.0.0.1"
    path = "/v1/service/exports/source-features/krmount_points"
    with TestClient(create_app(test_settings), client=("127.0.0.1", 50123)) as client:
        async def collect():
            async with client.app.state.session_factory() as session:
                await collector(test_settings, TRAIL_POINTS).collect(session)

        def items():
            return client.get(path, headers=HEADERS, params={"limit": 100}).json()["items"]

        asyncio.run(collect())
        before = items()
        network.data["15097947"] = rows(2, placeNm="새 이름")
        network.answers["15098010", 2] = lambda: httpx.Response(504)
        with pytest.raises(Exception, match="15098010"):
            asyncio.run(collect())
        assert items() == before
        collection = client.get(path, headers=HEADERS).json()["collection"]
        assert collection["last_attempt_failed"] is True


def test_blocked_completeness_changes_nothing(test_settings, run_db, network, monkeypatch):
    from dataclasses import replace

    async def body(session):
        await collector(test_settings, TRAIL_POINTS).collect(session)
        before = await active(session, TRAIL_POINTS.key)
        test_settings.collection_field_completeness_blocking = True
        network.data["15097947"] = rows(2, placeNm="새 이름")
        # 채워질 수 없는 필드를 요구해 판정이 반드시 실패하게 한다.
        strict = replace(TRAIL_POINTS, completeness_fields=("latitude", "phone_number"))
        with pytest.raises(Exception, match="completeness"):
            await collector(test_settings, strict).collect(session)
        assert await active(session, TRAIL_POINTS.key) == before
        assert (await state_of(session)).last_error_code == "FIELD_COMPLETENESS_BLOCKED"
    run_db(body)


# 4. 포털이 지금 내려주는 파일을 받고 무엇을 받았는지 남긴다.

def test_courses_use_the_current_file_and_record_it(test_settings, run_db, network):
    subsets = tuple(MOUNTAIN_COURSES.subsets)
    network.file_ids = {subset: f"FILE_{index:015d}" for index, subset in enumerate(subsets, 900)}
    network.files = {subset: archive(FILES.get(subset, FILES["15098179"])) for subset in subsets}

    async def body(session):
        await collector(test_settings, MOUNTAIN_COURSES).collect(session)
        assert network.downloads == [network.file_ids[subset] for subset in subsets]
        record = json.loads(await session.scalar(select(RawApiResponse.body_text)))["subsets"]["15098177"]
        assert record["file_id"] == network.file_ids["15098177"]
        assert record["sha256"] == hashlib.sha256(network.files["15098177"]).hexdigest()
    run_db(body)


def test_unreadable_portal_file_is_reported(test_settings, run_db, network):
    async def body(session):
        network.file_ids = {subset: "바뀐 형식" for subset in MOUNTAIN_COURSES.subsets}
        with pytest.raises(Exception):
            await collector(test_settings, MOUNTAIN_COURSES).collect(session)
        state = await state_of(session)
        assert "포털 파일 정보 오류" in state.last_error and state.last_error_code == "SOURCE_SCHEMA_DRIFT"
        assert network.downloads == []
    run_db(body)


# 5. 틀린 좌표 하나가 전체를 막지 않는다.

def test_unusable_coordinates_are_cleared_and_counted(test_settings, run_db, monkeypatch):
    first, second = FIXTURE["rows"][0], FIXTURE["rows"][1]
    broken = [
        forest({**first, "RCRFRST_NM": "반쪽자연휴양림", "LONGITUDE": ""}),
        forest({**second, "RCRFRST_NM": "나라밖자연휴양림", "LATITUDE": "12.5"}),
        forest({**second, "RCRFRST_NM": "좌표없는자연휴양림", "LATITUDE": "", "LONGITUDE": ""}),
    ]

    async def download():
        return [*FORESTS, *broken]

    monkeypatch.setattr(recreation_forests, "_download", download)

    async def body(session):
        result = await collector(test_settings, RECREATION_FORESTS).collect(session)
        assert result["stored"] == 54 and result["cleared"] == {"invalid_coordinates": 2}
        stored = {row.name: row for row in (await session.scalars(select(SourceFeature))).all()}
        for name in ("반쪽자연휴양림", "나라밖자연휴양림", "좌표없는자연휴양림"):
            assert (stored[name].latitude, stored[name].longitude) == (None, None)
        # 원본은 받은 그대로 둔다.
        assert stored["나라밖자연휴양림"].raw_item_json["latitude"] == "12.5"
    run_db(body)


def test_points_outside_korea_are_excluded_and_counted(test_settings, run_db, network):
    async def body(session):
        network.data["15097947"] = [*rows(3), *rows(1, 3, lat=12.5), *rows(1, 4, lot=None)]
        result = await collector(test_settings, TRAIL_POINTS).collect(session)
        excluded = result["subsets"]["15097947"]["excluded"]
        assert (excluded["outside_korea"], excluded["missing_coordinates"]) == (1, 1)
        assert result["subsets"]["15097947"]["stored"] == 3
    run_db(body)


# 6. 다른 날 만든 페이지를 섞지 않고, 겹친 식별자를 알린다.

def test_pages_from_another_day_restart_from_the_first(test_settings, run_db, network, caplog):
    async def body(session):
        service = collector(test_settings, TRAIL_POINTS)
        network.data["15098010"] = rows(35, crtrDt="2026-12-15 02:37:13")
        network.answers["15098010", 3] = lambda: httpx.Response(504)
        with pytest.raises(Exception):
            await service.collect(session)
        network.answers.clear()
        network.calls.clear()
        network.data["15098010"] = rows(35, crtrDt="2026-12-16 02:37:13")
        await service.collect(session)
        assert network.pages() == [3, 1, 2, 3, 4]
        stamps = {row.raw_item_json["record"]["crtrDt"] for row in (await session.scalars(
            select(SourceFeature).where(SourceFeature.subset == "15098010"))).all()}
        assert stamps == {"2026-12-16 02:37:13"}
    run_db(body)


def test_repeated_identifiers_are_reported(test_settings, run_db, network, caplog):
    async def body(session):
        network.data["15098010"] = [*rows(34), rows(1)[0]]
        result = await collector(test_settings, TRAIL_POINTS).collect(session)
        assert result["subsets"]["15098010"]["excluded"]["duplicate_key"] == 1
    run_db(body)
    assert "trail_point_duplicates subset=15098010 count=1" in caplog.text


# 7. 수집 프로세스가 죽으면 원천 상태도 실패가 된다.

@pytest.mark.parametrize("newer_success", [False, True])
def test_recovered_run_marks_the_source_as_failed(test_settings, run_db, newer_success):
    from app.dagster.recovery import reconcile_collection_runs

    started = now_utc() - timedelta(hours=1)

    async def body(session):
        session.add(CollectionRun(started_at=started, status="running", trigger=TRAIL_POINTS.trigger,
                                  orchestrator_run_id="dead", heartbeat_at=started))
        session.add(ForestCollectionState(source=TRAIL_POINTS.key, updated_at=started, last_success_at=started - timedelta(days=30),
                                          last_started_at=started + timedelta(minutes=30) if newer_success else started))
        await session.commit()
        instance = SimpleNamespace(get_run_by_id=lambda _run_id: SimpleNamespace(is_finished=True, status=DagsterRunStatus.FAILURE))
        engine, factory = create_engine_and_session_factory(test_settings.database_url)
        try:
            assert await reconcile_collection_runs(factory, instance) == 1
        finally:
            await engine.dispose()
        state = await state_of(session)
        assert (state.last_error is None) is newer_success
        if not newer_success:
            assert state.last_error_code == "RUN_WORKER_LOST"
    run_db(body)


# 8. 진행 상황은 Dagster 실행 화면에 보이고 키는 어디에도 남지 않는다.

SECRET = "fake+key/with=symbols=="


@pytest.fixture
def dagster_module(test_settings, network, run_db, monkeypatch):
    from app.dagster import definitions as module

    async def prepare(_session):
        return None

    run_db(prepare)
    test_settings.data_go_kr_service_key = SECRET
    monkeypatch.setattr(module, "_settings", lambda _dataset: test_settings)

    async def no_wait(_seconds):
        return None

    monkeypatch.setattr(SourceFeatureCollectionService.__init__, "__kwdefaults__", {"sleep": no_wait})
    return module


def execute(module, instance, dataset=TRAIL_POINTS, **kwargs):
    return module.SOURCE_FEATURE_JOBS[dataset.key].execute_in_process(instance=instance, raise_on_error=False, **kwargs)


def test_progress_reaches_dagster_without_the_key(dagster_module, network, caplog):
    root, http = logging.getLogger().level, logging.getLogger("httpx")
    before = http.level
    http.setLevel(logging.INFO)
    try:
        network.answers["15098010", 2] = lambda: (http.info(
            "HTTP Request: GET %s", f"https://apis.data.go.kr/x?serviceKey={quote(SECRET, safe='')}&pageNo=2"),
            http.info("plain %s", SECRET), httpx.Response(504))[-1]
        with DagsterInstance.ephemeral() as instance:
            result = execute(dagster_module, instance)
            text = "\n".join(str(entry) for entry in instance.all_logs(result.run_id))
    finally:
        http.setLevel(before)
    assert not result.success and logging.getLogger().level == root
    assert "trail_point_page subset=15097947 page=1 result=ok" in text
    assert "trail_point_page subset=15098010 page=2 result=504 attempt=6" in text
    assert "HTTP Request: GET" in caplog.text and "serviceKey=<redacted>" in caplog.text
    for form in (SECRET, quote(SECRET, safe="")):
        assert form not in text and form not in caplog.text


# 9. 제공기관이 알려 준 시간을 지킨다.

def test_retry_after_is_respected(test_settings, run_db, network):
    async def body(session):
        waits: list[float] = []
        answers = iter([httpx.Response(429, headers={"Retry-After": "700"}), httpx.Response(503, headers={"Retry-After": "650"})])
        network.answers["15098010", 2] = lambda: next(answers, None) or ok(rows(10, 10), 2, 35)
        await collector(test_settings, TRAIL_POINTS, waits).collect(session)
        assert len(waits) == 2 and waits[0] >= 700 and waits[1] >= 650

        # 한 실행이 기다릴 수 있는 시간보다 길면 바로 끝낸다.
        waits.clear()
        network.calls.clear()
        network.answers["15098010", 2] = lambda: httpx.Response(429, headers={"Retry-After": "40000"})
        with pytest.raises(Exception, match="HTTP 429"):
            await collector(test_settings, TRAIL_POINTS, waits).collect(session)
        assert waits == [] and network.pages() == [1, 2]
        assert (await state_of(session)).last_error_code == "PROVIDER_RATE_LIMIT"
    run_db(body)


# 10. 나을 수 있는 실패는 몇 시간 뒤 정해진 횟수만 다시 실행한다.

def requests(module, instance) -> list[RunRequest]:
    found = module.definitions.get_sensor_def("forest_collection_rerun")(build_sensor_context(instance=instance))
    return [item for item in found if isinstance(item, RunRequest)]


@pytest.fixture
def schedule_running(monkeypatch):
    def turn(module, running: bool):
        monkeypatch.setattr(module, "regular_schedule_running", lambda *_args, **_kwargs: running)
    return turn


def test_recoverable_failures_run_again_a_limited_number_of_times(dagster_module, network, schedule_running, monkeypatch):
    module, now = dagster_module, time.time()
    network.answers["15098010", 2] = lambda: code("22")
    with DagsterInstance.ephemeral() as instance:
        schedule_running(module, True)
        tags: dict[str, str] = {}
        for attempt in range(1, 5):
            failed = execute(module, instance, tags=tags)
            assert not failed.success and requests(module, instance) == []
            monkeypatch.setattr(module.time, "time", lambda: now + 7 * 3600)
            schedule_running(module, False)
            assert requests(module, instance) == []
            schedule_running(module, True)
            [request] = requests(module, instance)
            assert request.job_name == TRAIL_POINTS.job_name and failed.run_id in request.run_key
            tags = dict(request.tags)
            assert tags["kortravelforest/rerun_attempt"] == str(attempt)
            monkeypatch.setattr(module.time, "time", lambda: now)
        execute(module, instance, tags=tags)
        monkeypatch.setattr(module.time, "time", lambda: now + 48 * 3600)
        assert requests(module, instance) == []
        # 한도가 풀리면 이어 받는다. 성공한 뒤에는 다시 실행하지 않는다.
        network.answers.clear()
        network.calls.clear()
        assert execute(module, instance).success and network.pages() == [2, 3, 4]
        assert requests(module, instance) == []


def test_inherited_rerun_plan_is_ignored(dagster_module, network, schedule_running, monkeypatch):
    """Dagster 화면에서 다시 실행하면 앞 실행의 tag가 물려진다. 그 예약은 앞 실행의 것이다."""
    schedule_running(dagster_module, True)
    now = time.time()
    with DagsterInstance.ephemeral() as instance:
        network.answers["15098010", 2] = lambda: httpx.Response(504)
        first = execute(dagster_module, instance)
        plan = instance.get_run_by_id(first.run_id).tags["kortravelforest/rerun_at"]
        network.answers["15098010", 2] = lambda: code("30")
        assert not execute(dagster_module, instance, tags={"kortravelforest/rerun_at": plan}).success
        monkeypatch.setattr(dagster_module.time, "time", lambda: now + 48 * 3600)
        assert requests(dagster_module, instance) == []


def test_failures_that_need_a_person_are_not_repeated(dagster_module, network, schedule_running, monkeypatch):
    schedule_running(dagster_module, True)
    now = time.time()
    # 한 자료는 서버 오류, 다른 자료는 키 오류다. 다시 받아도 모두 받지 못한다.
    network.answers["15097947", 1] = lambda: code("30")
    network.answers["15098010", 2] = lambda: httpx.Response(504)
    with DagsterInstance.ephemeral() as instance:
        assert not execute(dagster_module, instance).success
        monkeypatch.setattr(dagster_module.time, "time", lambda: now + 48 * 3600)
        assert requests(dagster_module, instance) == []


# 11. 관리 화면이 실패 종류를 안다.

def test_provider_status_names_a_refused_shrink_for_every_dataset(test_settings, network):
    test_settings.data_go_kr_service_key = KEY
    test_settings.trusted_hosts_csv = "testserver,127.0.0.1"
    with TestClient(create_app(test_settings), client=("127.0.0.1", 50123)) as client:
        async def collect():
            async with client.app.state.session_factory() as session:
                await collector(test_settings, TRAIL_POINTS).collect(session)

        asyncio.run(collect())
        network.data["15098010"] = rows(15)
        with pytest.raises(Exception):
            asyncio.run(collect())
        items = {row["source"]: row for row in client.get("/v1/forest/providers", headers=ADMIN_HEADERS).json()["items"]}
        assert items[TRAIL_POINTS.key]["status"] == "failed"
        assert items[TRAIL_POINTS.key]["error_code"] == "source_feature_shrink_refused"


# 실행 시간 상한에 걸리면 받은 페이지를 남기고 원인을 상한으로 적는다.

def test_run_deadline_is_recorded_and_pages_are_kept(dagster_module, network, monkeypatch, run_db):
    async def slow(_transport, request):
        if request.url.params["pageNo"] == "3":
            await asyncio.sleep(30)
        return await network.handle(_transport, request)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", lambda self, request: slow(self, request))
    monkeypatch.setattr(dagster_module, "_run_deadline_seconds", lambda _seconds: 3)
    with DagsterInstance.ephemeral() as instance:
        result = execute(dagster_module, instance)
        assert not result.success
        assert "kortravelforest/rerun_at" in instance.get_run_by_id(result.run_id).tags

    async def body(session):
        assert (await state_of(session)).last_error_code == "RUN_DEADLINE_EXCEEDED" and await saved(session) == 3
    run_db(body)


# 숲길 편의·안내시설은 한 시간씩 나눠 받는다. 사이에 산사태 예보가 돈다.

FACILITIES = DATASETS["krmount_trail_facilities"]


def test_long_collection_stops_at_its_own_limit_and_resumes(dagster_module, network, monkeypatch, schedule_running):
    """첫 실행이 한 시간에 걸려 끝나면 6시간 뒤 실행이 받은 쪽의 다음부터 받는다."""
    limits, blocked, now = [], [True], time.time()
    data = [{"poiId": str(number), "frtrlId": "1", "frtrlNm": "길", "plcNm": f"쉼터 {number}", "plcTypeCd": "REST", "lat": 36.0 + number / 1000,
             "lot": 128.0, "crtrDt": "2027-01-02 06:22:10"} for number in range(35)]
    calls: list[tuple[str, int]] = []

    async def handle(_transport, request):
        params = request.url.params
        page, size = int(params["pageNo"]), int(params["numOfRows"])
        calls.append((request.url.path, page))
        if page == 3 and blocked[0]:
            await asyncio.sleep(30)
        return ok(data[(page - 1) * size:page * size], page, len(data))

    def deadline(seconds):
        limits.append(seconds)
        return 4 if blocked[0] else 60

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", lambda self, request: handle(self, request))
    monkeypatch.setattr(dagster_module, "_run_deadline_seconds", deadline)
    monkeypatch.setitem(trail_points.PAGE_SIZES, FACILITIES.key, PAGE)
    schedule_running(dagster_module, True)
    with DagsterInstance.ephemeral() as instance:
        first = execute(dagster_module, instance, FACILITIES)
        assert not first.success and limits == [3600]
        assert instance.get_run_by_id(first.run_id).tags["dagster/max_runtime"] == "3600"
        path = calls[0][0]
        assert [page for name, page in calls if name == path] == [1, 2, 3]
        monkeypatch.setattr(dagster_module.time, "time", lambda: now + 5.9 * 3600)
        assert requests(dagster_module, instance) == []
        monkeypatch.setattr(dagster_module.time, "time", lambda: now + 6.1 * 3600)
        [request] = requests(dagster_module, instance)
        calls.clear()
        blocked[0] = False
        monkeypatch.setattr(dagster_module.time, "time", lambda: now)
        assert execute(dagster_module, instance, FACILITIES, tags=dict(request.tags)).success
        assert [page for name, page in calls if name == path] == [3, 4]


def test_landslide_forecasts_run_between_the_resumed_parts():
    """forest의 실행은 하나씩만 돈다. 7월 19일에 시설 수집이 매번 상한까지 돌아도 산사태 예보는 두 시간을 넘겨 비지 않는다."""
    minute, hour, *_rest = FACILITIES.cron.split()
    landslide = DATASETS["krforest_landslide_forecast_issues"]
    assert landslide.cron[0].split()[:2] == ["20", "*"]
    limit = int(FACILITIES.run_limit.total_seconds() / 60)
    for sensor_lag in range(11):
        # 분 단위. 실패한 때부터 6시간 뒤, 센서가 도는 10분 안에 다시 시작한다.
        free_at, due = 0, int(hour) * 60 + int(minute)
        facility, forecasts = [], []
        for now in range(0, 47 * 60):
            waiting_forecast = len(forecasts) < (now - 20) // 60 + 1 if now >= 20 else False
            if now < free_at:
                continue
            if len(facility) < 5 and now >= due:
                facility.append(now)
                free_at = now + limit
                due = free_at + int(RERUN_DELAY.total_seconds() / 60) + sensor_lag
            elif waiting_forecast:
                # 밀린 것은 한 번만 돈다고 본다. 더 느슨한 가정이다.
                forecasts += [now] * ((now - 20) // 60 + 1 - len(forecasts))
                free_at = now + 1
        gaps = [later - earlier for earlier, later in zip(forecasts, forecasts[1:], strict=False)]
        assert len(facility) == 5 and max(gaps) <= 120
        # 자료가 새로 만들어지는 이튿날 06:22 전에 네 번, 곧 네 시간을 쓴다.
        assert sum(start + limit <= 24 * 60 + 6 * 60 + 22 for start in facility) >= 4
