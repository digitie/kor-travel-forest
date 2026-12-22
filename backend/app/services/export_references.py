"""Map 저변동 기준정보: source별 성공 membership + 고정 DTO 페이지."""

from __future__ import annotations

import hashlib
import json
import math
import sys
from dataclasses import dataclass
from collections.abc import AsyncIterator, Callable
from datetime import timedelta
from types import SimpleNamespace
from uuid import UUID, uuid4

from krairport import get_airport_or_none

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.core.conditional import matches_export_etag
from app.core.config import Settings
from app.core.export_guard import ExportDeadlineRoute
from app.core.problems import FAST_SOURCE_RETRY_AFTER_SECONDS, RETRY_AFTER_SECONDS, ProblemCode, unavailable
from app.core.read_timing import observe_fingerprint, observe_page_build
from app.core.time_utils import now_utc, serialize_utc
from app.models import BusTerminalReference, FerryPort, RailStationReference, ParkingCurrent, ReferenceExportState, ReferenceExportArtifact, ReferenceExportArtifactItem, ServiceExportSnapshot, ServiceExportSnapshotItem
from app.schemas import BusTerminalExportPage, FerryPortExportPage, RailStationExportPage, ParkingCurrentExportPage, ServiceExportMeta
from app.services.bus_collection import TAGO_BUS_SOURCE
from app.services.rail_maritime_collection import KRIC_FILE_SOURCE, MARITIME_SOURCE, PORT_GUIDELINE_SOURCE
from app.services.general_rail_reference import KRIC_GENERAL_SOURCE, KRIC_GENERAL_SCOPE
from app.core import time_utils as _time_utils_module
from app.services import export_addresses as _export_addresses_module
from app.services import rail_station_mapping as _rail_station_mapping_module
from app.services import reference_artifacts as _reference_artifacts_module
from app.services import reference_export_revision as _reference_export_revision_module
from app.services.rail_station_mapping import persisted_mapping_context, persisted_station_links
from app.services.reference_payload_fingerprint import FINGERPRINT_SCHEME, payload_code_fingerprint
from app.services.parking_exports import parking_scope, parking_sources
from app.services.export_addresses import export_admin_addresses
from app.services.export_current import BATCH_SIZE, MAX_SNAPSHOT_BYTES, MAX_SNAPSHOT_ITEMS, SnapshotRace, budget_exceeded, build_started, cache_generation, _snapshot_transaction, expire_snapshots, gc_quietly, read_snapshot_with_retry, snapshot_expires_at
from app.services.export_price_history import _decode_cursor, _encode_cursor, _response
from app.services.reference_export_revision import reference_payload_revision
from app.services.reference_artifacts import prepare_artifact, collect_unused_artifact

@dataclass(frozen=True)
class ReferenceSpec:
    path: str
    kind: str
    reference_kind: str
    scope: str
    scope_keys: tuple[str, ...]
    max_age: timedelta
    page_model: type
    payload_batches: Callable
    optional_scope_keys: tuple[str, ...] = ()
    #: 첫 성공 전(EXPORT_NO_HISTORY)·0건 head(EXPORT_EMPTY_SET)의 Retry-After 힌트(초). 5분 주기 집합은 300이다.
    retry_after_seconds: int = RETRY_AFTER_SECONDS[ProblemCode.EXPORT_NO_HISTORY]


_FIELDS = ("id", "source", "service_type", "terminal_id", "terminal_name", "city_name", "latitude", "longitude", "location_source")


async def _reference_heads(session, spec):
    heads = list((await session.scalars(select(ReferenceExportState).where(
        ReferenceExportState.kind == spec.reference_kind,
        ReferenceExportState.scope_key.in_(spec.scope_keys + spec.optional_scope_keys),
    ).order_by(ReferenceExportState.scope_key))).all())
    return heads


#: 승인 head 하나의 membership 상한. 넘으면 export 상한 문제(EXPORT_TOO_LARGE)다.
MAX_HEAD_MEMBERS = 10000


def _head_problem(heads, spec):
    """첫 고정 전 승인 head를 판정한다. 낼 수 있으면 None, 아니면 (code, detail, retry_after).

    - 설정에 이 기준정보의 source가 하나도 없음(예: 주차장 source 없음) → EXPORT_DISABLED
    - 설정에 활성인 scope의 승인 head가 아직 없음(첫 성공 전) → EXPORT_NO_HISTORY
    - 완결 증거가 있는 head의 membership이 상한 초과 → EXPORT_TOO_LARGE, 0건 → EXPORT_EMPTY_SET
    - 그 밖(모르는 scope·중복 head·완결 증거 없음·중복 member) → EXPORT_SOURCE_INCONSISTENT
    """
    if not spec.scope_keys:
        return ProblemCode.EXPORT_DISABLED, "이 기준정보의 source가 설정되지 않았습니다.", None
    scopes = {h.scope_key for h in heads}
    if not set(spec.scope_keys) <= scopes:
        return ProblemCode.EXPORT_NO_HISTORY, "기준정보 source의 완결 성공 집합이 없습니다.", spec.retry_after_seconds
    # 정합 문제의 문구는 예전과 같다.
    inconsistent = (ProblemCode.EXPORT_SOURCE_INCONSISTENT, "기준정보 source의 완결 성공 집합이 없습니다.", None)
    if not scopes <= set(spec.scope_keys + spec.optional_scope_keys) or len(scopes) != len(heads):
        return inconsistent
    if not all(h.proof.get("complete") for h in heads):
        return inconsistent
    if any(len(h.member_ids) > MAX_HEAD_MEMBERS for h in heads):
        return ProblemCode.EXPORT_TOO_LARGE, "기준정보 source 집합이 export 상한을 넘었습니다.", None
    if any(not h.member_ids for h in heads):
        return ProblemCode.EXPORT_EMPTY_SET, "기준정보 source의 완결 집합이 비었습니다(삭제로 읽히지 않게 내지 않습니다).", \
            spec.retry_after_seconds
    if any(len(set(h.member_ids)) != len(h.member_ids) for h in heads):
        return inconsistent
    return None


def _valid_heads(heads, spec):
    return _head_problem(heads, spec) is None


async def _bus_payload_batches(session, heads):
    for head in heads:
        ids = sorted(head.member_ids)
        for offset in range(0, len(ids), BATCH_SIZE):
            selected = ids[offset:offset + BATCH_SIZE]
            rows = list((await session.execute(select(
                *(getattr(BusTerminalReference, field) for field in _FIELDS),
                BusTerminalReference.raw_item_json["_manual_location"]["revision"].as_string().label("manual_revision"),
            ).where(BusTerminalReference.id.in_(selected),
                    BusTerminalReference.source == TAGO_BUS_SOURCE,
                    BusTerminalReference.service_type == head.scope_key,
                    BusTerminalReference.last_seen_at == head.confirmed_at).order_by(BusTerminalReference.id))).mappings())
            if len(rows) != len(selected):
                raise unavailable(ProblemCode.EXPORT_SOURCE_INCONSISTENT, "터미널 성공 membership이 일치하지 않습니다.")
            addresses = await export_admin_addresses(session, "bus_terminal", [SimpleNamespace(**row) for row in rows])
            payloads = []
            for row in rows:
                if not row["terminal_id"] or not row["terminal_name"]:
                    raise unavailable(ProblemCode.EXPORT_SOURCE_INCONSISTENT, "확인된 터미널 이름·코드가 없습니다.")
                address = addresses.get(row["id"])
                payloads.append({
                    "natural_key": f"{row['source']}:{row['service_type']}:{row['terminal_id']}",
                    "source": row["source"], "service_type": row["service_type"], "terminal_id": row["terminal_id"],
                    "name": row["terminal_name"], "city_name": row["city_name"], "latitude": row["latitude"],
                    "longitude": row["longitude"], "location_source": row["location_source"],
                    "manual_location_revision": row["manual_revision"] if row["location_source"] == "admin_manual" else None,
                    "admin": address.model_dump(mode="json") if address else None,
                })
            yield payloads


async def _ferry_payload_batches(session, heads):
    head = heads[0]
    ids = sorted(head.member_ids)
    fields = ("id", "source", "port_id", "port_name", "latitude", "longitude", "location_source", "location_point_count")
    for offset in range(0, len(ids), BATCH_SIZE):
        selected = ids[offset:offset + BATCH_SIZE]
        rows = list((await session.execute(select(
            *(getattr(FerryPort, field) for field in fields),
            FerryPort.raw_item_json["_manual_location"]["revision"].as_string().label("manual_revision"),
        ).where(FerryPort.id.in_(selected), FerryPort.source == MARITIME_SOURCE,
                FerryPort.last_seen_at == head.confirmed_at).order_by(FerryPort.id))).mappings())
        if len(rows) != len(selected):
            raise unavailable(ProblemCode.EXPORT_SOURCE_INCONSISTENT, "항구 source 성공 membership이 일치하지 않습니다.")
        projected = []
        for row in rows:
            item = dict(row)
            lon, lat = item["longitude"], item["latitude"]
            valid = (item["location_source"] != PORT_GUIDELINE_SOURCE and lon is not None and lat is not None
                     and math.isfinite(lon) and math.isfinite(lat) and -180 <= lon <= 180 and -90 <= lat <= 90)
            if not valid:
                item.update(longitude=None, latitude=None, location_point_count=0)
            projected.append(SimpleNamespace(**item))
        addresses = await export_admin_addresses(session, "ferry_port", projected)
        payloads = []
        for row in projected:
            if not row.port_id or not row.port_name:
                raise unavailable(ProblemCode.EXPORT_SOURCE_INCONSISTENT, "확인된 항구 이름·코드가 없습니다.")
            address = addresses.get(row.id)
            payloads.append({
                "natural_key": f"{row.source}:{row.port_id}", "source": row.source,
                "port_id": row.port_id, "name": row.port_name, "latitude": row.latitude, "longitude": row.longitude,
                "location_source": row.location_source, "location_point_count": row.location_point_count,
                "manual_location_revision": row.manual_revision if row.location_source == "admin_manual" else None,
                "admin": address.model_dump(mode="json") if address else None,
            })
        yield payloads


async def _rail_payload_batches(session, heads):
    ids = sorted(member for head in heads for member in head.member_ids)
    sources = {"nationwide": KRIC_FILE_SOURCE, KRIC_GENERAL_SCOPE: KRIC_GENERAL_SOURCE}
    owners = {member: head for head in heads for member in head.member_ids}
    if len(owners) != len(ids):
        raise unavailable(ProblemCode.EXPORT_SOURCE_INCONSISTENT, "철도 source membership이 중복됩니다.")
    try:
        context = await persisted_mapping_context(session)
    except ValueError as exc:
        raise unavailable(ProblemCode.EXPORT_SOURCE_INCONSISTENT, str(exc)) from exc
    fields = ("id", "source", "identity_key", "station_name", "rail_operator_name", "operating_line_name",
              "station_number", "latitude", "longitude", "last_seen_at")
    for offset in range(0, len(ids), BATCH_SIZE):
        selected = ids[offset:offset + BATCH_SIZE]
        rows = list((await session.execute(select(*(getattr(RailStationReference, field) for field in fields))
                    .where(RailStationReference.id.in_(selected))
                    .order_by(RailStationReference.id))).mappings())
        if len(rows) != len(selected):
            raise unavailable(ProblemCode.EXPORT_SOURCE_INCONSISTENT, "역사 source 성공 membership이 일치하지 않습니다.")
        if any(row["source"] != sources[owners[row["id"]].scope_key]
               or serialize_utc(row["last_seen_at"]) != serialize_utc(owners[row["id"]].confirmed_at) for row in rows):
            raise unavailable(ProblemCode.EXPORT_SOURCE_INCONSISTENT, "역사 source·승인시각이 일치하지 않습니다.")
        try:
            links = await persisted_station_links(session, selected, context)
        except ValueError as exc:
            raise unavailable(ProblemCode.EXPORT_SOURCE_INCONSISTENT, str(exc)) from exc
        projected = []
        for row in rows:
            item = dict(row)
            lon, lat = item["longitude"], item["latitude"]
            if (lon is None or lat is None or not math.isfinite(lon) or not math.isfinite(lat)
                    or not 124 <= lon <= 132 or not 32 <= lat <= 39.5):
                item.update(latitude=None, longitude=None)
            projected.append(SimpleNamespace(**item))
        addresses = await export_admin_addresses(session, "rail_station", projected)
        payloads = []
        for row in projected:
            if not row.station_name:
                raise unavailable(ProblemCode.EXPORT_SOURCE_INCONSISTENT, "확인된 역명이 없습니다.")
            link = links.get(row.id, {})
            address = addresses.get(row.id)
            payloads.append({
                "natural_key": row.identity_key, "source": row.source, "name": row.station_name,
                "operator_name": row.rail_operator_name, "line_name": row.operating_line_name,
                "station_number": row.station_number, "latitude": row.latitude, "longitude": row.longitude,
                "operator_code": link.get("operator_code"), "line_code": link.get("line_code"),
                "station_code": link.get("station_code"), "code_station_name": link.get("code_station_name"),
                "code_collected_at": serialize_utc(link["code_collected_at"]).isoformat() if link else None,
                "code_active": bool(link), "mapping_method": link.get("mapping_method"),
                "mapping_revision": context["revision"], "admin": address.model_dump(mode="json") if address else None,
            })
        yield payloads


async def _parking_payload_batches(session, heads):
    for head in heads:
        source = head.proof.get("source")
        if source not in {"kac_parking", "incheon_parking"}:
            raise unavailable(ProblemCode.EXPORT_SOURCE_INCONSISTENT, "주차장 source 확인이 필요합니다.")
        ids = sorted(head.member_ids)
        for offset in range(0, len(ids), BATCH_SIZE):
            selected = ids[offset:offset + BATCH_SIZE]
            rows = list((await session.scalars(select(ParkingCurrent).where(
                ParkingCurrent.source == source, ParkingCurrent.scope_key == head.scope_key,
                ParkingCurrent.generation == head.generation, ParkingCurrent.parking_lot_id.in_(selected),
            ).order_by(ParkingCurrent.parking_lot_id))).all())
            if len(rows) != len(selected):
                raise unavailable(ProblemCode.EXPORT_SOURCE_INCONSISTENT, "주차장 current 성공 membership이 일치하지 않습니다.")
            payloads = []
            for row in rows:
                airport = get_airport_or_none(row.airport_code)
                point = airport.coordinate if airport else None
                payloads.append({
                    "natural_key": f"{row.source}:{row.airport_code}:{row.lot_code}",
                    "source": row.source, "airport_code": row.airport_code, "lot_code": row.lot_code,
                    "name": row.name, "latitude": point.lat if point else None,
                    "longitude": point.lon if point else None, "location_source": "airport_anchor",
                    "total_spaces": row.total_spaces, "occupied_spaces": row.occupied_spaces,
                    "available_spaces": row.available_spaces,
                    "observed_at": serialize_utc(row.observed_at).isoformat(),
                    "collected_at": serialize_utc(row.collected_at).isoformat(),
                })
            yield payloads


async def _artifact_snapshot(session, heads, spec, input_revision, started):
    now = now_utc()
    generation = cache_generation(input_revision, now)
    cached_pair = (await session.execute(select(ServiceExportSnapshot, ReferenceExportArtifact)
        .outerjoin(ReferenceExportArtifact, ReferenceExportArtifact.id == ServiceExportSnapshot.artifact_id)
        .where(ServiceExportSnapshot.kind == spec.kind, ServiceExportSnapshot.scope_key == spec.scope,
               ServiceExportSnapshot.generation == generation, ServiceExportSnapshot.expires_at > now))).one_or_none()
    if cached_pair is not None:
        # 같은 RR의 handle/본문 metadata를 한 번 읽고 호출자까지 강한 참조를 유지한다.
        # ORM identity map의 약한 참조만으로 두면 검증 뒤 같은 본문을 다시 SELECT한다.
        cached, artifact = cached_pair
        if (artifact is None or artifact.input_revision != input_revision
                or cached.item_count != artifact.item_count or cached.content_digest != artifact.content_digest):
            raise unavailable(ProblemCode.EXPORT_SOURCE_INCONSISTENT, "handle과 reference 본문이 일치하지 않습니다.")
        return cached, artifact
    artifact, _ = await prepare_artifact(session, heads, spec, input_revision, started=started)
    await gc_quietly(session, expire_snapshots)
    table = ServiceExportSnapshot.__table__
    snapshot_id = str(uuid4())
    admitted = await session.scalar(pg_insert(table).values(
        id=snapshot_id, kind=spec.kind, scope_key=spec.scope, generation=generation,
        source_collected_at=artifact.source_collected_at, created_at=now, expires_at=snapshot_expires_at(now),
        item_count=artifact.item_count, content_digest=artifact.content_digest, artifact_id=artifact.id,
    ).on_conflict_do_nothing(index_elements=["kind", "scope_key", "generation"]).returning(table.c.id))
    if admitted is None:
        raise SnapshotRace()
    await gc_quietly(session, collect_unused_artifact)
    return await session.get(ServiceExportSnapshot, snapshot_id), artifact


async def _freeze_reference(session, heads, spec, *, code_fingerprint=None):
    # 요청 경로의 재시도는 첫 시도의 예산을 이어 쓴다(`read_snapshot_with_retry`).
    started = build_started()
    input_revision = await reference_payload_revision(session, heads, spec.kind, code_fingerprint)
    if input_revision is not None:
        return await _artifact_snapshot(session, heads, spec, input_revision, started)
    observe_fingerprint()
    size = count = 0
    digest = hashlib.sha256()
    # 기존 16MiB 상한 안의 canonical bytes만 보관한다. 신규 snapshot을 만들 때
    # 같은 source/주소/매핑을 다시 조회하지 않고 검산한 내용 그대로 저장한다.
    encoded_payloads: list[bytes] = []
    async for batch in spec.payload_batches(session, heads):
        if budget_exceeded(started):
            raise unavailable(ProblemCode.EXPORT_PREPARE_TIMEOUT, "터미널 snapshot 준비 시간 상한을 초과했습니다.")
        for item in batch:
            body = json.dumps(item, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
            size += len(body)
            count += 1
            if size > MAX_SNAPSHOT_BYTES or count > MAX_SNAPSHOT_ITEMS:
                raise unavailable(ProblemCode.EXPORT_TOO_LARGE, "터미널 snapshot 크기 상한을 초과했습니다.")
            digest.update(body + b"\n")
            encoded_payloads.append(body)
    content = digest.hexdigest()
    namespace = json.dumps([[h.generation, serialize_utc(h.confirmed_at).isoformat()] for h in heads]) + content
    # 같은 시각으로 epoch generation과 만료를 정한다(epoch 경계에서 둘이 어긋나지 않게).
    now = now_utc()
    generation = cache_generation(input_revision or hashlib.sha256(namespace.encode()).hexdigest(), now)
    cached = await session.scalar(select(ServiceExportSnapshot).where(
        ServiceExportSnapshot.kind == spec.kind, ServiceExportSnapshot.scope_key == spec.scope,
        ServiceExportSnapshot.generation == generation,
        ServiceExportSnapshot.expires_at > now,
    ).order_by(ServiceExportSnapshot.created_at.desc()).limit(1))
    if cached:
        return cached, None
    await gc_quietly(session, expire_snapshots)
    table = ServiceExportSnapshot.__table__
    factory = pg_insert if session.bind.dialect.name == "postgresql" else sqlite_insert
    snapshot_id = str(uuid4())
    admitted = await session.scalar(factory(table).values(
        id=snapshot_id, kind=spec.kind, scope_key=spec.scope, generation=generation,
        source_collected_at=min(serialize_utc(h.confirmed_at) for h in heads),
        created_at=now, expires_at=snapshot_expires_at(now), item_count=count, content_digest=content,
    ).on_conflict_do_nothing(index_elements=["kind", "scope_key", "generation"]).returning(table.c.id))
    if admitted is None:
        raise SnapshotRace()
    snapshot = await session.get(ServiceExportSnapshot, snapshot_id)
    ordinal = 0
    for offset in range(0, len(encoded_payloads), BATCH_SIZE):
        if budget_exceeded(started):
            raise unavailable(ProblemCode.EXPORT_PREPARE_TIMEOUT, "터미널 snapshot 저장 시간 상한을 초과했습니다.")
        values = []
        for body in encoded_payloads[offset:offset + BATCH_SIZE]:
            ordinal += 1
            values.append({"snapshot_id": snapshot.id, "ordinal": ordinal, "payload": json.loads(body)})
        await session.execute(insert(ServiceExportSnapshotItem), values)
    if ordinal != count:
        raise unavailable(ProblemCode.EXPORT_SOURCE_INCONSISTENT, "터미널 snapshot의 완결 수량이 달라졌습니다.")
    return snapshot, None


def reference_specs(settings):
    specs = (
        ReferenceSpec("/bus-terminals", "bus-terminals-v1", "bus-terminal",
                      hashlib.sha256(b"bus-terminals:express+intercity:v1").hexdigest(),
                      ("express", "intercity"), timedelta(days=9), BusTerminalExportPage, _bus_payload_batches),
        ReferenceSpec("/ferry-ports", "ferry-ports-v1", "ferry-port",
                      hashlib.sha256(b"ferry-ports:all:v1").hexdigest(),
                      ("ports",), timedelta(days=9), FerryPortExportPage, _ferry_payload_batches),
        ReferenceSpec("/rail-stations", "rail-stations-v1", "rail-station",
                      hashlib.sha256(b"rail-stations:nationwide:v1").hexdigest(),
                      ("nationwide",), timedelta(days=6), RailStationExportPage, _rail_payload_batches,
                      optional_scope_keys=(KRIC_GENERAL_SCOPE,)),
    )
    sources = parking_sources(settings)
    scopes = tuple(parking_scope(settings, source) for source in sources)
    specs += (ReferenceSpec("/parking/current", "parking-current-v1", "parking-current",
                            hashlib.sha256(("parking:" + ",".join(scopes)).encode()).hexdigest(),
                            scopes, timedelta(minutes=15), ParkingCurrentExportPage, _parking_payload_batches,
                            retry_after_seconds=FAST_SOURCE_RETRY_AFTER_SECONDS),)
    return specs


def build_reference_export_router(settings: Settings, get_db: Callable[..., AsyncIterator[AsyncSession]]) -> APIRouter:
    router = APIRouter(route_class=ExportDeadlineRoute)
    key = hashlib.sha256((settings.forest_service_export_token or "").encode()).digest()

    def endpoint_for(spec):
        async def endpoint(request: Request, limit: int = Query(default=1000, ge=1, le=5000),
                                cursor: str | None = Query(default=None, min_length=1, max_length=4096),
                                session: AsyncSession = Depends(get_db)) -> Response:
            if not settings.forest_map_current_enabled:
                raise unavailable(ProblemCode.EXPORT_DISABLED, "터미널 export가 활성화되지 않았습니다.")
            page, revision, etag = await read_snapshot_with_retry(
                session, lambda: read_page(session, limit, cursor, request))
            if isinstance(page, Response):
                return page
            return _response(page, request, cursor_epoch=None, cursor_revision=revision, etag_override=etag)

        async def read_page(session, limit, cursor, request):
            await _snapshot_transaction(session)
            heads = await _reference_heads(session, spec)
            after = 0
            artifact = None
            if cursor:
                value = _decode_cursor(cursor, key)
                try:
                    snapshot_id = str(UUID(value["snapshot"]))
                    after = value["after"]
                    if (value.get("kind") != spec.kind or value.get("scope") != spec.scope or value.get("limit") != limit
                            or type(after) is not int or after < 0):
                        raise ValueError("scope")
                except (KeyError, ValueError, TypeError, AttributeError) as exc:
                    raise HTTPException(422, "cursor 범위가 일치하지 않습니다.") from exc
                snapshot = await session.get(ServiceExportSnapshot, snapshot_id)
                if snapshot is None or serialize_utc(snapshot.expires_at) <= now_utc():
                    raise HTTPException(410, "snapshot이 만료되었습니다. 첫 페이지부터 다시 요청하세요.")
                if snapshot.kind != spec.kind or snapshot.scope_key != spec.scope or after >= snapshot.item_count:
                    raise HTTPException(422, "cursor snapshot 범위가 일치하지 않습니다.")
            else:
                problem = _head_problem(heads, spec)
                if problem is not None:
                    code, detail, retry_after = problem
                    raise unavailable(code, detail, retry_after=retry_after)
                snapshot, artifact = await _freeze_reference(session, heads, spec,
                                                             code_fingerprint=REFERENCE_PAYLOAD_FINGERPRINT)
            stale = (not _valid_heads(heads, spec) or any(h.last_error is not None for h in heads)
                     or now_utc() - serialize_utc(snapshot.source_collected_at) > spec.max_age)
            if snapshot.artifact_id is not None:
                if artifact is None:
                    artifact = await session.get(ReferenceExportArtifact, snapshot.artifact_id)
                if (artifact is None or artifact.kind != spec.kind or artifact.scope_key != spec.scope
                        or artifact.item_count != snapshot.item_count or artifact.content_digest != snapshot.content_digest
                        or serialize_utc(artifact.source_collected_at) != serialize_utc(snapshot.source_collected_at)):
                    raise unavailable(ProblemCode.EXPORT_SOURCE_INCONSISTENT, "handle의 reference 본문이 일치하지 않습니다.")
                model, identity = ReferenceExportArtifactItem, ReferenceExportArtifactItem.artifact_id == artifact.id
            else:
                model, identity = ServiceExportSnapshotItem, ServiceExportSnapshotItem.snapshot_id == snapshot.id
            # 불변 본문의 digest와 페이지/상태/만료 metadata만으로 조건부 응답을 판정한다.
            # 조회 경로·envelope가 바뀐 배포에서 옛 응답을 304로 재사용하지 않게 본문 코드 지문(이 모듈 전체 포함)과
            # 지문 구성 방식을 넣는다. 지문 입력 밖에서 envelope를 바꾸면 "reference-page-vN"을 올린다.
            semantic = ["reference-page-v3", FINGERPRINT_SCHEME, REFERENCE_PAYLOAD_FINGERPRINT,
                        spec.kind, spec.scope, snapshot.content_digest,
                        snapshot.id, serialize_utc(snapshot.expires_at).isoformat(),
                        serialize_utc(snapshot.source_collected_at).isoformat(), snapshot.item_count,
                        after, limit, "stale" if stale else "ok"]
            etag = 'W/"' + hashlib.sha256(json.dumps(semantic, separators=(",", ":")).encode()).hexdigest() + '"'
            if matches_export_etag(request.headers.get("if-none-match"), etag):
                await session.commit()
                return Response(status_code=304, headers={"ETag": etag, "Vary": "Accept-Encoding",
                                "Cache-Control": "private, no-cache"}), snapshot.content_digest, etag
            observe_page_build()
            rows = list((await session.execute(select(model.ordinal, model.payload).where(
                identity, model.ordinal > after,
            ).order_by(model.ordinal).limit(limit + 1))).all())
            if (len(rows) != min(limit + 1, snapshot.item_count - after)
                    or any(row.ordinal != after + i + 1 for i, row in enumerate(rows))):
                raise unavailable(ProblemCode.EXPORT_SOURCE_INCONSISTENT, "snapshot membership이 일치하지 않습니다.")
            items, has_more = [row.payload for row in rows[:limit]], len(rows) > limit
            next_cursor = _encode_cursor({"v": 1, "kind": spec.kind, "scope": spec.scope, "snapshot": snapshot.id,
                                          "after": after + len(items), "limit": limit}, key) if has_more else None
            page = spec.page_model(
                meta=ServiceExportMeta(generated_at=now_utc(), source_collected_at=serialize_utc(snapshot.source_collected_at),
                                       source_status="stale" if stale else "ok", item_count=len(items)),
                snapshot_id=snapshot.id, snapshot_expires_at=serialize_utc(snapshot.expires_at),
                total_count=snapshot.item_count, items=items, next_cursor=next_cursor, has_more=has_more,
            )
            revision = snapshot.content_digest
            await session.commit()
            return page, revision, etag

        return endpoint

    specs = reference_specs(settings)
    for spec in specs:
        router.add_api_route(spec.path, endpoint_for(spec), methods=["GET"], response_model=spec.page_model,
                             name=spec.path.strip("/").replace("-", "_"), responses={304: {}, 404: {}, 410: {}, 422: {}, 503: {}})
    return router


#: 본문 코드 지문에 **전체 소스**가 들어가는 모듈(ADR-016). 함수 단위 허용 목록이 아니라 모듈 단위다 — 이 모듈
#: (builder·spec 배선·조회 경로), 주소 DTO, 철도 매핑, 시각 직렬화(serialize_utc), artifact 저장, 입력 revision.
#: builder에서 닿는 `app.*` 코드가 여기(또는 시험의 사유 있는 제외 목록)에 없으면
#: `test_reference_payload_fingerprint.py`가 실패한다. 새 helper 모듈을 builder에서 부르면 여기에 넣는다.
PAYLOAD_CODE = (sys.modules[__name__], _export_addresses_module, _rail_station_mapping_module, _time_utils_module,
                _reference_artifacts_module, _reference_export_revision_module)
PAYLOAD_PAGE_MODELS = (BusTerminalExportPage, FerryPortExportPage, RailStationExportPage, ParkingCurrentExportPage)

#: 본문 코드 지문. import 때 한 번 계산한다 — 입력 revision namespace에 RELEASE_SHA 대신 들어간다. 이 모듈 전체가
#: 들어가므로 조회 경로(ETag·cursor·envelope) 변경도 새 namespace·새 handle이 된다(더 무효화되는 쪽이 안전하다).
#: None이면 artifact 경로가 꺼지고 `/health`의 `reference_artifacts`가 "disabled"다.
REFERENCE_PAYLOAD_FINGERPRINT: str | None = payload_code_fingerprint(
    code=PAYLOAD_CODE, constant_modules=(sys.modules[__name__],), page_models=PAYLOAD_PAGE_MODELS,
)
