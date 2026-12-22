"""같은 RR에서 읽은 기준정보 입력의 작은 지문. 상태 TTL이나 수정 시각에 의존하지 않는다."""

from __future__ import annotations

import hashlib
import json
import logging
from collections import OrderedDict
from weakref import WeakKeyDictionary

from kortravelcommon.address_providers import VworldKakaoAddressResolver
from kortravelcommon.pg_errors import original_sqlstate
from kortravelcommon.reverse_address import reverse_address_tables
from sqlalchemy import (
    DateTime,
    Float,
    Text,
    any_,
    bindparam,
    cast,
    func,
    literal,
    select,
    text,
    union_all,
)
from sqlalchemy.dialects.postgresql import ARRAY, aggregate_order_by
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import DBAPIError

from app.core.read_timing import observe_fingerprint
from app.models import (
    Base,
    BusTerminalReference,
    FerryPort,
    KricStationCode,
    KricStationMappingRegistry,
    ParkingCurrent,
    RailStationReference,
    ReferenceExportInputRevision,
    ReferenceExportRevisionMemo,
)

_REVISION_CACHE = WeakKeyDictionary()
_MAX_REVISIONS = 64
#: 공유 memo 키 구성 방식. 키에 들어가는 값이나 revision 계산 방식(namespace)이 바뀌면 올린다.
MEMO_SCHEME = "reference-revision-memo-v1"
#: 공유 memo를 종류마다 남기는 행 수. 주차 current head는 5분마다 바뀌므로 오래된 키는 다시 쓰이지 않는다.
_SHARED_PER_KIND = 16
#: 공유 memo 쓰기가 남의 행 잠금을 기다리는 상한. 넘으면 공유하지 않고 넘어간다.
_SHARE_LOCK_TIMEOUT = "50ms"
logger = logging.getLogger(__name__)


def _members(column, values):
    # 여러 source의 합계가 커도 asyncpg의 bind 개수 상한을 넘지 않는다.
    return column == any_(bindparam(None, value=values, type_=ARRAY(column.type)))


def _sha(value):
    return func.encode(func.sha256(func.convert_to(value, "UTF8")), "hex")


def _part(tag, table, fields, conditions):
    values = []
    for column in fields:
        if isinstance(column.type, DateTime) and column.type.timezone:
            values.append(func.timezone("UTC", column))
        elif isinstance(column.type, Float):
            # JSONB는 -0.0과0.0을 같게 저장하므로 원래 float 비트를 지문에 넣는다.
            values.append(func.encode(func.pg_catalog.float8send(column), "hex"))
        else:
            values.append(column)
    row = _sha(cast(func.jsonb_build_array(*values), Text))
    joined = func.string_agg(row, aggregate_order_by(literal(""), *table.primary_key.columns))
    return select(literal(tag).label("part"), func.count().label("rows"),
                  _sha(func.coalesce(joined, "")).label("digest")).select_from(table).where(*conditions)


async def reference_payload_revision(session, heads, kind: str, code_fingerprint: str | None) -> str | None:
    """DB 값·주소·저장 매핑과 본문 코드 지문을 모두 확인한다. 미지원 DB·지문 없음은 기존 완전 구성 경로다.

    `code_fingerprint`는 `export_references.REFERENCE_PAYLOAD_FINGERPRINT`(본문을 만드는 코드의 지문)다. 배포
    식별자(RELEASE_SHA)는 쓰지 않는다 — 관계없는 배포는 본문을 재사용하고, RELEASE_SHA 없이 띄운 컨테이너도 같은 값이다.
    """
    if session.bind.dialect.name != "postgresql" or not code_fingerprint:
        return None
    components = {
        "bus-terminals-v1": ("bus_source", "address_bus_terminal"),
        "ferry-ports-v1": ("ferry_source", "address_ferry_port"),
        "rail-stations-v1": ("rail_source", "address_rail_station", "rail_codes", "rail_registry"),
        "parking-current-v1": ("parking_source",),
    }.get(kind)
    if components is None:
        return None
    # 같은 RR에서 실제 입력별 transactional counter만 읽는다. 다른 DB/표의 commit은 키와 무관하다.
    records = (await session.execute(select(
        ReferenceExportInputRevision.component, ReferenceExportInputRevision.epoch, ReferenceExportInputRevision.revision,
        func.pg_current_xact_id_if_assigned().cast(Text).label("own_xid"),
        func.current_setting("transaction_isolation").label("isolation"),
        func.current_setting("transaction_read_only").label("read_only"),
    ).where(ReferenceExportInputRevision.component.in_(components))
      .order_by(ReferenceExportInputRevision.component))).all()
    if len(records) != len(components):
        from app.core.problems import ProblemCode, unavailable
        raise unavailable(ProblemCode.EXPORT_SOURCE_INCONSISTENT, "참조 입력 revision 구성이 완전하지 않습니다.")
    own_xid, isolation = records[0].own_xid, records[0].isolation
    input_versions = tuple((row.component, row.epoch, row.revision) for row in records)
    can_memo = isolation in {"repeatable read", "serializable"} and own_xid is None and not (
        session.new or session.dirty or session.deleted
    )
    cache = _REVISION_CACHE.setdefault(session.bind, OrderedDict())
    head_key = json.dumps([[h.scope_key, h.generation, h.confirmed_at.isoformat(), h.member_ids, h.proof]
                           for h in heads], sort_keys=True, separators=(",", ":"))
    cache_key = (input_versions, code_fingerprint, kind, head_key)
    if can_memo and cache_key in cache:
        cache.move_to_end(cache_key)
        return cache[cache_key]
    memo_key = await _shared_memo_key(session, components, input_versions, code_fingerprint, kind, head_key) if can_memo else None
    if memo_key is not None:
        shared = await session.scalar(select(ReferenceExportRevisionMemo.revision).where(
            ReferenceExportRevisionMemo.memo_key == memo_key))
        if shared is not None:
            _remember(cache, cache_key, shared)
            return shared
    ids = sorted({member for head in heads for member in head.member_ids})
    options = {
        "rail-stations-v1": (RailStationReference.__table__, "rail_station", "id"),
        "bus-terminals-v1": (BusTerminalReference.__table__, "bus_terminal", "id"),
        "ferry-ports-v1": (FerryPort.__table__, "ferry_port", "id"),
        "parking-current-v1": (ParkingCurrent.__table__, None, "parking_lot_id"),
    }
    if kind not in options:
        return None
    table, address_kind, identity = options[kind]
    fields = [column for column in table.columns if column.name != "raw_item_json"]
    if address_kind in {"bus_terminal", "ferry_port"}:
        fields.append(table.c.raw_item_json["_manual_location"]["revision"].as_string())
    parts = [_part("source", table, fields, [_members(table.c[identity], ids)])]
    if address_kind:
        entries, _ = reverse_address_tables(Base.metadata)
        keys = [f"{address_kind}:{row_id}" for row_id in ids]
        parts.append(_part("address", entries, [entries.c[name] for name in ADDRESS_FIELDS],
                           [_members(entries.c.target_key, keys),
                            entries.c.provider_id == VworldKakaoAddressResolver.provider_id,
                            entries.c.status.in_(("ok", "error"))]))
    if address_kind == "rail_station":
        codes = KricStationCode.__table__
        parts.append(_part("codes", codes, list(codes.columns),
                           [_members(codes.c.rail_station_id, ids), codes.c.active.is_(True)]))
        registry = KricStationMappingRegistry.__table__
        parts.append(_part("registry", registry, [registry.c[name] for name in REGISTRY_FIELDS], [registry.c.id == 1]))
    observe_fingerprint()
    rows = (await session.execute(union_all(*parts))).all()
    # v2: 두 번째 값이 RELEASE_SHA에서 본문 코드 지문으로 바뀌었다(첫 배포에서 한 번 모두 다시 만든다).
    namespace = ["reference-input-v2", code_fingerprint, kind,
                 [[head.scope_key, head.generation, head.confirmed_at.isoformat(), head.member_ids, head.proof] for head in heads],
                 [tuple(row) for row in rows]]
    result = hashlib.sha256(json.dumps(namespace, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    if can_memo:
        _remember(cache, cache_key, result)
        if memo_key is not None and records[0].read_only != "on":
            await _share(session, memo_key, kind, result)
    return result


#: 해시하는 주소·매핑 registry 열. 0043 trigger 투영이 이 열을 모두 보는지 시험이 확인한다(카운터를 믿는 근거).
ADDRESS_FIELDS = ("provider_id", "target_key", "coordinate_key", "status", "payload", "resolved_at")
REGISTRY_FIELDS = ("id", "catalog_sha256", "automatic_mappings_json", "manual_mappings_json")
_TRIGGER_ACTIONS = ("insert", "delete", "update", "truncate")
_TRUST = text("""
SELECT current_setting('session_replication_role') AS replication,
    (SELECT count(*) FROM pg_trigger t WHERE NOT t.tgisinternal AND t.tgenabled = 'O'
        AND t.tgname = ANY(CAST(:triggers AS text[]))
        AND t.tgfoid = to_regprocedure('public.' || regexp_replace(t.tgname, '_(insert|delete|update|truncate)$', '') || '()'))
        AS enabled,
    ARRAY(SELECT t.tgrelid::text || ':' || t.tgname || ':' || t.xmin::text FROM pg_trigger t
          WHERE t.tgname = ANY(CAST(:triggers AS text[])) ORDER BY t.tgrelid, t.tgname) AS trigger_ddl,
    ARRAY(SELECT p.oid::text || ':' || p.xmin::text FROM pg_proc p
          WHERE p.oid = ANY(ARRAY(SELECT to_regprocedure('public.' || f || '()') FROM unnest(CAST(:functions AS text[])) f))
          ORDER BY p.oid) AS function_ddl
""")


async def _shared_memo_key(session, components, input_versions, code_fingerprint, kind, head_key) -> str | None:
    """공유 memo 키. 입력 revision 카운터를 믿을 수 있을 때만 만든다(아니면 None — 공유 memo를 읽지도 쓰지도 않는다).

    카운터는 0043 문장 trigger가 원본과 같은 transaction에서 올린다. trigger를 지나치는 쓰기(`session_replication_role`
    replica, 꺼진 trigger)는 카운터를 그대로 둔 채 값만 바꾸므로, 그런 상태에서는 공유 memo를 쓰지 않는다(장소 지도 memo
    `place_map_cache`와 같은 확인). 키에는 trigger·trigger 함수 정의의 xmin도 넣어, trigger를 다시 만들면 옛 키가 맞지 않는다.
    이미 지나친 쓰기(복원·수동 수정)의 뒤처리는 표를 비우는 것이다(배포 런북 "0059·0060·0061 묶음 배포").
    """
    functions = [f"kt_reference_revision_{component}" for component in components]
    triggers = [f"{function}_{action}" for function in functions for action in _TRIGGER_ACTIONS]
    trust = (await session.execute(_TRUST, {"triggers": triggers, "functions": functions})).one()
    if trust.replication != "origin" or trust.enabled != len(triggers) or len(trust.function_ddl) != len(functions):
        return None
    return hashlib.sha256(json.dumps([MEMO_SCHEME, input_versions, code_fingerprint, kind, head_key,
                                      list(trust.trigger_ddl), list(trust.function_ddl)],
                                     separators=(",", ":")).encode()).hexdigest()


def _remember(cache, cache_key, value) -> None:
    cache[cache_key] = value
    cache.move_to_end(cache_key)
    while len(cache) > _MAX_REVISIONS:
        cache.popitem(last=False)


async def _share(session, memo_key: str, kind: str, revision: str) -> None:
    """계산한 revision을 다른 프로세스·다음 run과 나눈다. 실패해도 호출자의 transaction은 그대로다(savepoint).

    - 같은 키를 다른 transaction이 넣고 아직 commit하지 않았으면(본문 준비 중) INSERT가 그 행을 기다린다. savepoint 안에서만
      `lock_timeout`을 `_SHARE_LOCK_TIMEOUT`으로 줄여 곧 55P03으로 끝내고 넘어간다 — HTTP 요청이 남의 본문 준비를 기다리지 않는다.
    - REPEATABLE READ에서 다른 transaction이 같은 키를 먼저 commit했으면 40001로 끝난다 — 이미 공유된 값이다.
    둘 다 savepoint만 되돌린다(설정도 함께 돌아온다). 종류마다 최근 `_SHARED_PER_KIND`개만 남긴다.
    """
    table = ReferenceExportRevisionMemo.__table__
    previous = await session.scalar(text("SELECT current_setting('lock_timeout')"))
    try:
        async with session.begin_nested():
            await session.execute(text("SELECT set_config('lock_timeout', :value, true)"), {"value": _SHARE_LOCK_TIMEOUT})
            inserted = await session.execute(pg_insert(table).values(
                memo_key=memo_key, kind=kind, revision=revision, created_at=func.now(),
            ).on_conflict_do_nothing(index_elements=[table.c.memo_key]))
            if inserted.rowcount:
                keep = select(table.c.memo_key).where(table.c.kind == kind).order_by(
                    table.c.created_at.desc(), table.c.memo_key).limit(_SHARED_PER_KIND)
                await session.execute(table.delete().where(table.c.kind == kind, table.c.memo_key.not_in(keep)))
            await session.execute(text("SELECT set_config('lock_timeout', :value, true)"), {"value": previous})
    except DBAPIError as exc:
        logger.info("reference revision memo not shared kind=%s sqlstate=%s", kind,
                    original_sqlstate(exc))
