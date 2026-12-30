"""자연휴양림 수집: Map과 같은 식별자, 전체 집합 교체, 내보내기, 관리 조회, Dagster 작업.

`fixtures/recreation_forests.json`의 `rows`는 2026-12-22에 받은 공개 파일의 일부(70행)이고, `map`은 kor-travel-map
`d2e269f3e`의 변환 코드가 같은 70행에서 만든 값이다. 이 값이 달라지면 Map의 `feature_id`가 바뀐다.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

from conftest import ADMIN_HEADERS
import pytest
from dagster import DefaultScheduleStatus
from datagokr.exceptions import TransportError
from datagokr.models import PublicRecreationForest
from fastapi.testclient import TestClient
from kortravelcommon.feature.ids import make_feature_id
from sqlalchemy import select

from app.core.time_utils import now_utc
from app.db.session import create_engine_and_session_factory, init_database
from app.main import create_app
from app.models import CollectionRun, ForestCollectionState, RawApiResponse, SourceFeature
from app.services.recreation_forests import natural_key, select_recreation_forests, split_status
from app.services.source_feature_identity import current_sido_name, make_payload_hash
from app.services.collection_failures import EmptySourceFeatureSetError, ShrunkSourceFeatureSetError
from app.services.source_feature_types import Fetched
from app.services.source_features import DATASETS, RECREATION_FORESTS, SourceFeatureCollectionService

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "recreation_forests.json").read_text(encoding="utf-8"))
TOKEN = "forest-test-token-Zq7Lw2Xc9Rb4Tn6Vm1"
HEADERS = {"X-Kor-Travel-Forest-Service-Token": TOKEN}


def forest(raw: dict) -> PublicRecreationForest:
    return PublicRecreationForest.model_validate(
        {**{key.lower(): value or None for key, value in raw.items()}, "raw": raw})


ROWS = [forest(raw) for raw in FIXTURE["rows"]]


def renamed(name: str, sido: str = "경기도", **values) -> PublicRecreationForest:
    return forest({**FIXTURE["rows"][0], "RCRFRST_NM": name, "CTPRVN_NM": sido, **values})


def test_identity_matches_map():
    """원천 식별자·원본 해시·`source_record_key`·`feature_id`가 Map이 만든 값과 같다."""
    records = {row.source_entity_id: row for row in select_recreation_forests(ROWS).records}
    assert records.keys() == {row["source_entity_id"] for row in FIXTURE["map"]}
    spec = RECREATION_FORESTS
    source = f"{spec.provider}:{spec.key}"
    for expected in FIXTURE["map"]:
        record = records[expected["source_entity_id"]]
        assert record.name == expected["name"]
        assert record.operating_status == expected["operating_status"]
        assert record.raw_payload_hash == expected["raw_payload_hash"] == make_payload_hash(record.raw)
        key = "|".join((spec.provider, spec.key, spec.entity_type, record.source_entity_id, record.raw_payload_hash))
        assert "sr_" + hashlib.sha1(key.encode()).hexdigest()[:20] == expected["source_record_key"]
        for bjd_code, field in ((None, "feature_id"), ("4181025000", "feature_id_in_4181025000")):
            assert make_feature_id(
                bjd_code=bjd_code, kind=spec.kind, category=spec.category, source_type=source,
                source_natural_key=record.source_entity_id,
            ) == expected[field]


def test_dataset_constants_match_map():
    spec = DATASETS["krforest_recreation_forests"]
    assert (spec.provider, spec.entity_type, spec.kind, spec.category) == (
        "python-krforest-api", "recreation_forest", "place", "03030000")


def test_selection_counts_and_order_independence():
    selection = select_recreation_forests(ROWS)
    assert selection.received == 70 and len(selection.records) == 51
    assert selection.excluded == {"province_refile": 15, "unnamed": 0, "duplicate_key": 4}
    backwards = select_recreation_forests(list(reversed(ROWS)))
    assert {row.source_entity_id: row for row in backwards.records} == {
        row.source_entity_id: row for row in selection.records}


def test_natural_key_survives_status_and_province_rename():
    assert split_status("간월자연휴양림(임시 미운영)") == ("간월자연휴양림", "임시 미운영")
    assert split_status("중산자연휴양림(산청)") == ("중산자연휴양림(산청)", None)
    assert natural_key("계명산자연휴양림(휴장)", "충청북도") == natural_key("계명산자연휴양림", "충청북도")
    assert natural_key("가", "강원도") == natural_key("가", "강원특별자치도") == "가::강원특별자치도"
    assert current_sido_name("전라남도") == current_sido_name("광주광역시") == "전남광주통합특별시"
    assert current_sido_name(" 모르는곳 ") == "모르는곳" and current_sido_name(" ") is None


def test_known_absences_are_explained():
    selection = select_recreation_forests(ROWS)
    present = {row.source_entity_id for row in selection.records}
    assert selection.explains_absent("구재봉자연휴양림(하동)::경상남도", present)  # 도청 재등록
    old = next(row for row in ROWS if row.ctprvn_nm == "강원도")
    assert selection.explains_absent(f"{old.rcrfrst_nm}::강원도", present)  # 옛 시도 이름
    assert not selection.explains_absent("없던휴양림::경기도", present)


def service(settings, rows, **kwargs):
    async def fetch(_context):
        return Fetched(rows)
    return SourceFeatureCollectionService(settings, replace(RECREATION_FORESTS, fetch=fetch), **kwargs)


@pytest.fixture
def run_db(test_settings):
    """한 event loop 안에서 엔진을 만들고 시험 본문을 돌린다."""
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


async def features(session) -> dict[str, SourceFeature]:
    session.expire_all()
    return {row.source_entity_id: row for row in (await session.scalars(select(SourceFeature))).all()}


def test_collection_replaces_the_whole_set(test_settings, run_db):
    async def body(session):
        first = await service(test_settings, ROWS).collect(session)
        assert (first["status"], first["received"], first["stored"], first["added"]) == ("success", 70, 51, 51)
        before = {key: (row.id, row.revision, row.changed_at) for key, row in (await features(session)).items()}

        again = await service(test_settings, ROWS).collect(session)
        assert (again["added"], again["changed"], again["retired"]) == (0, 0, 0)
        assert {key: (row.id, row.revision, row.changed_at) for key, row in (await features(session)).items()} == before

        # 한 곳은 전화가 바뀌고, 한 곳은 사라지고, 한 곳은 새로 생긴다.
        gone = "춘천숲자연휴양림::강원특별자치도"
        rows = [row for row in ROWS if row.rcrfrst_nm != "춘천숲자연휴양림"] + [renamed("새자연휴양림")]
        target = next(row for row in rows if row.ctprvn_nm == "제주특별자치도")
        rows[rows.index(target)] = forest({**target.raw, "TELEPHONE_NUMBER": "064-000-0000"})
        changed_key = natural_key(target.rcrfrst_nm, target.ctprvn_nm)
        third = await service(test_settings, rows).collect(session)
        assert (third["added"], third["changed"], third["retired"], third["retired_explained"]) == (1, 1, 1, 0)
        stored = await features(session)
        assert stored[gone].retired_at is not None and stored[gone].revision == 2
        assert stored[gone].last_seen_at < stored[changed_key].last_seen_at
        assert stored[changed_key].phone_number == "064-000-0000" and stored[changed_key].revision == 2
        assert stored[changed_key].raw_item_json["phone_number"] == "064-000-0000"

        # 돌아오면 같은 행이 되살아난다.
        back = await service(test_settings, [*rows, ROWS[0]]).collect(session)
        assert (back["added"], back["changed"], back["retired"]) == (0, 1, 0)
        stored = await features(session)
        assert stored[gone].id == before[gone][0]
        assert (stored[gone].retired_at, stored[gone].revision) == (None, 3)

        runs = (await session.scalars(select(CollectionRun).order_by(CollectionRun.id))).all()
        assert {(run.trigger, run.status) for run in runs} == {("dagster_recreation_forest", "success")}
        assert runs[0].field_completeness["krforest_recreation_forests"]["status"] == "ok"
        assert len((await session.scalars(select(RawApiResponse))).all()) == 4
    run_db(body)


def test_partial_or_empty_response_keeps_the_previous_set(test_settings, run_db):
    async def body(session):
        await service(test_settings, ROWS).collect(session)
        with pytest.raises(ShrunkSourceFeatureSetError):
            await service(test_settings, ROWS[:30]).collect(session)
        with pytest.raises(EmptySourceFeatureSetError):
            await service(test_settings, []).collect(session)
        assert all(row.retired_at is None for row in (await features(session)).values())
        state = await session.scalar(select(ForestCollectionState))
        assert state.last_error.startswith("EmptySourceFeatureSetError") and state.last_success_at is not None
        assert [run.status for run in (await session.scalars(select(CollectionRun).order_by(CollectionRun.id))).all()] == [
            "success", "failed", "failed"]
    run_db(body)


def test_fetch_retries_only_transient_errors(test_settings, run_db):
    async def body(session):
        calls, waits = [], []

        async def download():
            calls.append(1)
            if len(calls) < 3:
                raise TransportError("https://example.test/?serviceKey=secret", 504)
            return Fetched(ROWS)

        async def sleep(seconds):
            waits.append(seconds)

        collector = SourceFeatureCollectionService(
            test_settings, replace(RECREATION_FORESTS, fetch=lambda context: context.retry(download)), sleep=sleep)
        assert (await collector.collect(session))["stored"] == 51
        assert len(calls) == 3 and len(waits) == 2

        calls.clear()

        async def missing():
            calls.append(1)
            raise TransportError("https://example.test/?serviceKey=secret", 404)

        with pytest.raises(TransportError):
            await SourceFeatureCollectionService(
                test_settings, replace(RECREATION_FORESTS, fetch=lambda context: context.retry(missing)), sleep=sleep).collect(session)
        assert len(calls) == 1
        run = (await session.scalars(select(CollectionRun).order_by(CollectionRun.id.desc()))).first()
        assert run.status == "failed" and "secret" not in run.error_message
    run_db(body)


@pytest.fixture
def client(test_settings):
    test_settings.forest_service_export_token = TOKEN
    test_settings.trusted_hosts_csv = "testserver,127.0.0.1"
    with TestClient(create_app(test_settings), client=("127.0.0.1", 50123)) as value:
        yield value


def _with_session(client, action):
    async def main():
        async with client.app.state.session_factory() as session:
            result = await action(session)
            await session.commit()
            return result
    return asyncio.run(main())


def test_service_export(client, test_settings):
    path = "/v1/service/exports/source-features/krforest_recreation_forests"
    assert client.get(path).status_code == 404
    assert client.get("/v1/service/exports/source-features/unknown", headers=HEADERS).status_code == 404
    empty = client.get(path, headers=HEADERS)
    assert (empty.status_code, empty.json()["code"]) == (503, "EXPORT_NO_HISTORY")

    _with_session(client, lambda session: service(test_settings, ROWS).collect(session))
    items, cursor = [], None
    while True:
        page = client.get(path, headers=HEADERS, params={"limit": 20, **({"cursor": cursor} if cursor else {})}).json()
        items += page["items"]
        cursor = page["next_cursor"]
        if not page["has_more"]:
            break
    assert page["dataset"]["provider"] == "python-krforest-api" and page["collection"]["stale"] is False
    exported = {item["source_entity_id"]: item for item in items}
    assert len(items) == len(exported) == 51
    # Map이 좌표로 법정동을 찾아 `feature_id`를 만든다. 좌표가 원천의 문자열과 같은 값으로 나가야 한다.
    for record in select_recreation_forests(ROWS).records:
        item = exported[record.source_entity_id]
        assert (item["latitude"], item["longitude"]) == (record.latitude, record.longitude)
        assert (str(item["latitude"]), str(item["longitude"])) == (record.raw["latitude"], record.raw["longitude"])
        assert item["raw"] == record.raw and item["raw_payload_hash"] == make_payload_hash(item["raw"])
    assert client.get(path, headers=HEADERS, params={"cursor": "x"}).status_code == 422

    async def age(session):
        state = await session.scalar(select(ForestCollectionState).where(ForestCollectionState.source == RECREATION_FORESTS.key))
        state.last_success_at = now_utc() - timedelta(days=94)
    _with_session(client, age)
    stale = client.get(path, headers=HEADERS)
    assert (stale.status_code, stale.json()["code"]) == (503, "EXPORT_SOURCE_NOT_CURRENT")


def test_retired_rows_leave_the_export_and_the_list(client, test_settings):
    _with_session(client, lambda session: service(test_settings, ROWS).collect(session))
    _with_session(client, lambda session: service(test_settings, ROWS[1:]).collect(session))
    export = client.get("/v1/service/exports/source-features/krforest_recreation_forests", headers=HEADERS).json()
    assert "춘천숲자연휴양림" not in {item["name"] for item in export["items"]}
    path = "/v1/forest/source-features/krforest_recreation_forests"
    assert client.get(path, headers=ADMIN_HEADERS, params={"q": "춘천숲"}).json()["total"] == 0
    retired = client.get(path, headers=ADMIN_HEADERS, params={"q": "춘천숲", "include_retired": True}).json()
    assert retired["total"] == 1 and retired["items"][0]["retired_at"]


def test_admin_list_filters(client, test_settings):
    path = "/v1/forest/source-features/krforest_recreation_forests"
    empty = client.get(path, headers=ADMIN_HEADERS).json()
    assert (empty["total"], empty["items"], empty["last_success_at"]) == (0, [], None)
    _with_session(client, lambda session: service(test_settings, ROWS).collect(session))
    body = client.get(path, headers=ADMIN_HEADERS, params={"limit": 10}).json()
    assert body["total"] == 51 and len(body["items"]) == 10 and "강원특별자치도" in body["regions"]
    jeju = client.get(path, headers=ADMIN_HEADERS, params={"region": "제주특별자치도"}).json()
    assert jeju["total"] == len(jeju["items"]) > 0 and {row["region_name"] for row in jeju["items"]} == {"제주특별자치도"}
    assert client.get(path, headers=ADMIN_HEADERS, params={"q": "%"}).json()["total"] == 0
    assert client.get("/v1/forest/source-features/unknown", headers=ADMIN_HEADERS).status_code == 404
    providers = {row["source"]: row for row in client.get("/v1/forest/providers", headers=ADMIN_HEADERS).json()["items"]}
    assert providers[RECREATION_FORESTS.key]["status"] == "success"
    assert providers[RECREATION_FORESTS.key]["job_name"] == "recreation_forest_collection_job"


def test_dagster_job_is_registered_and_stopped():
    from app.core.ops_dagster import LAUNCHABLE
    from app.dagster.definitions import definitions

    for spec in DATASETS.values():
        assert definitions.get_job_def(spec.job_name) and spec.job_name in LAUNCHABLE
        schedule = definitions.get_schedule_def(f"{spec.job_name}_schedule")
        assert schedule.default_status is DefaultScheduleStatus.STOPPED
        assert schedule.cron_schedule == (spec.cron if isinstance(spec.cron, str) else list(spec.cron))
        assert len(spec.trigger) <= 30 and len(spec.key) <= 40


def test_dagster_job_collects(test_settings, monkeypatch):
    from app.dagster import definitions as module

    async def fetch(_context):
        return Fetched(ROWS)

    async def prepare():
        engine, _factory = create_engine_and_session_factory(test_settings.database_url)
        await init_database(engine)
        await engine.dispose()

    asyncio.run(prepare())
    monkeypatch.setattr(module, "_settings", lambda _dataset: test_settings)
    result = module._source_feature_job(replace(RECREATION_FORESTS, fetch=fetch)).execute_in_process()
    assert result.success and result.output_for_node("collect_recreation_forest")["stored"] == 51
