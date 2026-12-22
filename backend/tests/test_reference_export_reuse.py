"""DB 값이 같은 완료 집합은 재구성하지 않고, 변경·상태·cursor 경계는 그대로 지킨다."""

# ruff: noqa: F811

from datetime import datetime, timedelta

import pytest
from sqlalchemy import delete, update

from app.core.time_utils import now_utc, serialize_utc
from app.models import KricStationCode, KricStationMappingRegistry, RailStationReference, ReferenceExportState, ReferenceExportArtifactItem, ServiceExportSnapshot
from app.services import export_current, export_references
from test_rail_export import PATH, seed
from test_service_exports import HEADERS, _run, export_client  # noqa: F401


def _prepare(client):
    if client.app.state.engine.dialect.name != "postgresql":
        pytest.skip("PostgreSQL 입력 지문·RR 통합 검증")
    client.app.state.settings.forest_map_current_enabled = True
    client.app.state.settings.release_sha = "unknown"  # 본문 재사용은 RELEASE_SHA와 무관하다(ADR-016 코드 지문)
    _run(client, seed)


def _get(client, **kwargs):
    return client.get(PATH, headers=HEADERS, params={"limit": 1, **kwargs})


def test_completed_snapshot_and_next_epoch_do_not_rebuild_payload(export_client, monkeypatch):
    c = export_client
    _prepare(c)
    moment = now_utc()
    monkeypatch.setattr(export_references, "now_utc", lambda: moment)
    first = _get(c)
    assert first.status_code == 200, first.text
    original = first.json()
    async def forbidden(*_args, **_kwargs):
        raise AssertionError("완료 집합 재사용에서 source/주소 DTO를 다시 구성했습니다")
    monkeypatch.setattr(export_references, "export_admin_addresses", forbidden)
    same = c.get(PATH, headers={**HEADERS, "If-None-Match": first.headers["ETag"]}, params={"limit": 1})
    assert same.status_code == 304, same.text
    later = moment + export_current.SNAPSHOT_TTL
    monkeypatch.setattr(export_references, "now_utc", lambda: later)
    monkeypatch.setattr(export_current, "now_utc", lambda: later)
    renewed = _get(c)
    assert renewed.status_code == 200, renewed.text
    value = renewed.json()
    assert value["snapshot_id"] != original["snapshot_id"]
    assert value["items"] == original["items"]
    assert serialize_utc(datetime.fromisoformat(value["snapshot_expires_at"].replace("Z", "+00:00"))) >= later + timedelta(minutes=15)
    assert _get(c, cursor=original["next_cursor"]).status_code == 200
    assert _get(c, cursor=value["next_cursor"]).status_code == 200
    expired = later + timedelta(minutes=31)
    monkeypatch.setattr(export_references, "now_utc", lambda: expired)
    assert _get(c, cursor=original["next_cursor"]).status_code == 410


@pytest.mark.parametrize("change,expected", [
    ("name", 200), ("coordinates", 200), ("code_name", 200), ("inactive", 200),
    ("registry", 200), ("invalid_registry", 503), ("missing_row", 503), ("wrong_confirmation", 503),
])
def test_mutations_without_a_timestamp_bump_never_reuse_old_payload(export_client, change, expected):
    c = export_client
    _prepare(c)
    first = _get(c)
    assert first.status_code == 200, first.text
    old = first.json()
    async def mutate(s):
        if change == "name":
            await s.execute(update(RailStationReference).where(RailStationReference.identity_key == "rail-0").values(station_name="새 역명"))
        elif change == "coordinates":
            await s.execute(update(RailStationReference).where(RailStationReference.identity_key == "rail-0").values(latitude=37.6))
        elif change == "code_name":
            await s.execute(update(KricStationCode).values(station_name="새 공식명"))
        elif change == "inactive":
            await s.execute(update(KricStationCode).values(active=False))
        elif change == "registry":
            await s.execute(update(KricStationMappingRegistry).values(catalog_sha256="b" * 64))
        elif change == "invalid_registry":
            await s.execute(update(KricStationMappingRegistry).values(manual_mappings_json=[{"operator_code": "00"}]))
        elif change == "missing_row":
            await s.execute(delete(RailStationReference).where(RailStationReference.identity_key == "rail-1"))
        else:
            await s.execute(update(RailStationReference).values(last_seen_at=now_utc() + timedelta(seconds=1)))
    _run(c, mutate)
    response = _get(c)
    assert response.status_code == expected, response.text
    if expected == 200:
        assert response.json()["snapshot_id"] != old["snapshot_id"]
        assert response.json()["items"] != old["items"]


def test_failed_source_status_changes_immediately_without_payload_rebuild(export_client, monkeypatch):
    c = export_client
    _prepare(c)
    first = _get(c)
    assert first.status_code == 200, first.text
    async def fail(s):
        await s.execute(update(ReferenceExportState).values(last_error="new failure", last_attempt_at=now_utc()))
    _run(c, fail)
    async def forbidden(*_args, **_kwargs):
        raise AssertionError("상태 변경을 이유로 불변 본문을 다시 구성했습니다")
    monkeypatch.setattr(export_references, "export_admin_addresses", forbidden)
    result = c.get(PATH, headers={**HEADERS, "If-None-Match": first.headers["ETag"]}, params={"limit": 1})
    assert result.status_code == 200, result.text
    assert result.json()["meta"]["source_status"] == "stale"
    assert result.json()["snapshot_id"] == first.json()["snapshot_id"]


def test_incomplete_previous_epoch_snapshot_is_not_copied(export_client, monkeypatch):
    c = export_client
    _prepare(c)
    moment = now_utc()
    monkeypatch.setattr(export_references, "now_utc", lambda: moment)
    first = _get(c)
    assert first.status_code == 200, first.text
    async def remove(s):
        snapshot = await s.get(ServiceExportSnapshot, first.json()["snapshot_id"])
        await s.execute(delete(ReferenceExportArtifactItem).where(ReferenceExportArtifactItem.artifact_id == snapshot.artifact_id, ReferenceExportArtifactItem.ordinal == 2))
    _run(c, remove)
    monkeypatch.setattr(export_references, "now_utc", lambda: moment + export_current.SNAPSHOT_TTL)
    result = _get(c)
    assert result.status_code == 503, result.text


def test_rail_catalog_projection_preserves_linked_and_unlinked_places(export_client):
    c = export_client
    _run(c, seed)
    async def add(s):
        s.add(KricStationCode(operator_code="01", line_code="02", station_code="0003", operator_name="운영사",
                              line_name="노선", station_name="좌표 없음", active=True, last_seen_at=now_utc()))
    _run(c, add)
    from app.services.rail_catalog import metro_station_catalog
    async def read(s):
        result = await metro_station_catalog(s)
        assert len(s.identity_map) == 0
        return result
    result = _run(c, read)
    assert len(result.items) == 2
    assert result.items[0].provider_id == "00/01/001"
    assert result.items[0].name == "중앙역" and result.items[0].line_names == ["다른 노선 표기"]
    assert result.items[0].latitude == 37.5 and result.items[0].longitude == 127.1
    assert result.items[1].provider_id == "01/02/0003" and result.items[1].latitude is None
    assert result.items[1].address is None and result.items[1].facilities == []
    response = c.get("/v1/forest/rail/stations")
    assert response.status_code == 200
    assert response.json()["items"] == result.model_dump(mode="json")["items"]


def test_conditional_reference_does_not_read_or_validate_page(export_client, monkeypatch):
    from sqlalchemy import event
    c = export_client
    _prepare(c)
    first = _get(c)
    assert first.status_code == 200, first.text
    statements = []
    def seen(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)
    engine = c.app.state.engine.sync_engine
    event.listen(engine, "before_cursor_execute", seen)
    try:
        same = c.get(PATH, headers={**HEADERS, "If-None-Match": first.headers["ETag"]}, params={"limit": 1})
    finally:
        event.remove(engine, "before_cursor_execute", seen)
    assert same.status_code == 304, same.text
    assert not any("reference_export_artifact_items" in sql or "service_export_snapshot_items" in sql
                   for sql in statements)
    # limit와 stale 상태는 digest가 같아도 다른 표현이다.
    assert c.get(PATH, headers={**HEADERS, "If-None-Match": first.headers["ETag"]},
                 params={"limit": 2}).status_code == 200


def test_revision_memo_uses_precise_input_versions_and_not_generation_only(export_client):
    from sqlalchemy import event
    c = export_client
    _prepare(c)
    first = _get(c)
    assert first.status_code == 200, first.text
    # artifact 쓰기나 무관한 commit도 입력 revision을 바꾸지 않는다.
    assert _get(c).status_code == 200
    statements = []
    def seen(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)
    engine = c.app.state.engine.sync_engine
    event.listen(engine, "before_cursor_execute", seen)
    try:
        same = c.get(PATH, headers={**HEADERS, "If-None-Match": first.headers["ETag"]}, params={"limit": 1})
    finally:
        event.remove(engine, "before_cursor_execute", seen)
    assert same.status_code == 304, same.text
    assert not any("string_agg" in sql for sql in statements)
    async def change(s):
        await s.execute(update(RailStationReference).values(station_name="generation 그대로인 새 역명"))
    _run(c, change)
    result = c.get(PATH, headers={**HEADERS, "If-None-Match": first.headers["ETag"]}, params={"limit": 1})
    assert result.status_code == 200, result.text
    assert result.json()["items"][0]["name"] == "generation 그대로인 새 역명"


def test_revision_memo_bypasses_own_uncommitted_writes(export_client):
    from app.services.reference_export_revision import reference_payload_revision
    c = export_client
    _prepare(c)
    async def verify(s):
        await export_references._snapshot_transaction(s)
        spec = next(spec for spec in export_references.reference_specs(c.app.state.settings)
                    if spec.kind == "rail-stations-v1")
        heads = await export_references._reference_heads(s, spec)
        first = await reference_payload_revision(s, heads, spec.kind, "test-own-writes")
        await s.execute(update(RailStationReference).values(station_name="같은 transaction 첫 변경"))
        second = await reference_payload_revision(s, heads, spec.kind, "test-own-writes")
        await s.execute(update(RailStationReference).values(station_name="같은 transaction 둘째 변경"))
        third = await reference_payload_revision(s, heads, spec.kind, "test-own-writes")
        assert len({first, second, third}) == 3
    _run(c, verify)


async def _toggle(session, state):
    from sqlalchemy import text
    await session.execute(text(f"ALTER TABLE rail_station_references {state} TRIGGER kt_reference_revision_rail_source_update"))


def test_shared_revision_memo_skips_rehash_in_a_new_process_and_follows_input_changes(export_client, monkeypatch):
    """5분 준비 op는 run마다 새 프로세스다. 같은 입력이면 공유 memo(0061)로 행 해시를 다시 하지 않고, 입력이 바뀌면 다시 한다."""
    from app.services import reference_export_revision as rr
    c = export_client
    _prepare(c)
    hashed = []
    monkeypatch.setattr(rr, "observe_fingerprint", lambda: hashed.append(1))

    async def revision(s):
        rr._REVISION_CACHE.clear()  # 새 프로세스
        await export_references._snapshot_transaction(s)
        spec = next(spec for spec in export_references.reference_specs(c.app.state.settings)
                    if spec.kind == "rail-stations-v1")
        heads = await export_references._reference_heads(s, spec)
        value = await rr.reference_payload_revision(s, heads, spec.kind, "test-shared-memo")
        await s.commit()
        return value

    values = []

    async def collect(s):
        values.append(await revision(s))
    _run(c, collect)
    _run(c, collect)
    assert values[0] == values[1] and len(hashed) == 1

    async def rename(s):
        await s.execute(update(RailStationReference).where(RailStationReference.identity_key == "rail-0").values(station_name="memo 뒤 새 역명"))
    _run(c, rename)
    _run(c, collect)
    assert values[2] != values[0] and len(hashed) == 2

    async def read_only(s):
        # 읽기 전용 transaction은 memo를 읽기만 한다(쓰지 않는다).
        rr._REVISION_CACHE.clear()
        await export_references._snapshot_transaction(s)
        from sqlalchemy import text
        await s.execute(text("SET TRANSACTION READ ONLY"))
        spec = next(spec for spec in export_references.reference_specs(c.app.state.settings)
                    if spec.kind == "rail-stations-v1")
        heads = await export_references._reference_heads(s, spec)
        values.append(await rr.reference_payload_revision(s, heads, spec.kind, "test-shared-memo-ro"))
    _run(c, read_only)
    _run(c, read_only)
    assert len(hashed) == 4 and values[3] == values[4]

    # trigger 하나라도 꺼져 있으면(카운터가 쓰기를 놓칠 수 있다) 공유 memo를 읽지도 쓰지도 않는다.
    _run(c, lambda s: _toggle(s, "DISABLE"))
    try:
        _run(c, collect)
        _run(c, collect)
        assert len(hashed) == 6
    finally:
        _run(c, lambda s: _toggle(s, "ENABLE"))
    # 다시 켜면 trigger 행이 바뀌어(키에 trigger 정의 xmin이 있다) 한 번 다시 해시하고, 그다음부터 공유 값을 쓴다.
    _run(c, collect)
    _run(c, collect)
    assert len(hashed) == 7 and values[-1] == values[-2] == values[2]


@pytest.mark.parametrize("conflict", ["uncommitted", "committed_after_snapshot"])
def test_shared_memo_write_never_waits_or_breaks_the_callers_transaction(export_client, conflict):
    """같은 키를 다른 transaction이 쥐고 있으면(본문 준비 중, 55P03) 기다리지 않고, RR snapshot 뒤 commit됐으면(40001) 넘어간다.
    둘 다 savepoint만 되돌리고 호출자 transaction·`lock_timeout`은 그대로다."""
    import asyncio
    import time

    from sqlalchemy import text
    from app.services import reference_export_revision as rr
    c = export_client
    _prepare(c)
    factory = c.app.state.session_factory
    key = "f" * 64

    async def scenario():
        async with factory() as holder, factory() as caller:
            await export_references._snapshot_transaction(caller)
            await caller.execute(text("SET LOCAL lock_timeout = '3s'"))
            await caller.execute(text("SELECT 1 FROM reference_export_revision_memos LIMIT 1"))  # snapshot을 잡는다
            await holder.execute(text("INSERT INTO reference_export_revision_memos (memo_key, kind, revision, created_at) "
                                      "VALUES (:k, 'rail-stations-v1', 'held', now())"), {"k": key})
            if conflict == "committed_after_snapshot":
                await holder.commit()
            started = time.monotonic()
            await rr._share(caller, key, "rail-stations-v1", "mine")
            elapsed = time.monotonic() - started
            assert elapsed < 1.0, elapsed
            assert await caller.scalar(text("SELECT current_setting('lock_timeout')")) == "3s"
            assert await caller.scalar(text("SELECT 1")) == 1  # transaction이 살아 있다
            await caller.rollback()
            await holder.rollback()
            async with factory() as cleanup:
                await cleanup.execute(text("DELETE FROM reference_export_revision_memos WHERE memo_key = :k"), {"k": key})
                await cleanup.commit()
    asyncio.run(scenario())
