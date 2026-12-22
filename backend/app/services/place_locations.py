"""공식 장소 검색에서 검증된 항구·버스 터미널 위치만 저속으로 보강한다."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import asynccontextmanager
from datetime import UTC, timedelta
from typing import Any

from kortravelcommon.backoff import exponential_delay
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from vworld import (VworldAuthError, VworldClient, VworldNoDataError, VworldRateLimitError,
                    parse_search_response, process_search_response, parse_geocode_response)

from app.services.place_targets import iter_missing_place_targets, matching_place_names
from app.services.rail_locations import choose_rail_address, rail_address_query, rail_address_signature
from app.services.rail_station_mapping import lock_rail_station_reference_catalog
from app.services.schema_drift import (SOURCE_WIDE_DRIFT_PREFIX, check_schema_drift, classified_error_name,
                                      is_schema_drift_error, is_source_wide_drift_record, provider_secrets,
                                      run_error_message)
from app.core.config import Settings
from app.core.time_utils import now_utc
from app.models import BusTerminalReference, CollectionRun, FerryPort, RawApiResponse

LOCATION_SOURCE = "vworld_place"
TRIGGER = "dagster_place_locations"
#: 대상 하나의 호출 실패(서버 오류·응답 형식·네트워크)는 그 대상만 실패로 남기고 다음 대상으로 넘어간다.
#: 연속으로 이만큼 실패하면 제공기관 전체 장애로 보고 이번 실행을 멈춘다(`provider_blocked=1`). 인증·쿼터
#: 오류는 첫 번째에 멈춘다. 예전에는 네트워크가 아닌 실패 하나에 바로 멈춰, 매일 같은 오류를 내는 대상 하나가
#: 그 뒤 대상 전부를 막고 job을 매일 실패시켰다(운영 2026-11: 주소 칸에 줄바꿈이 섞인 철도역 1곳).
MAX_CONSECUTIVE_PROVIDER_FAILURES = 3
#: 실패한 대상의 재호출 간격. 연속 실패 n번째 뒤 2^(n-1)일, 최대 30일(성공 영수증의 재확인 주기와 같다).
#: 결정적으로 실패하는 대상이 매일 호출 1회·부분 완료 1회를 만들지 않게 한다.
FAILED_TARGET_MAX_BACKOFF_DAYS = 30
#: 연속 실패 수를 셀 때 보는 최근 영수증 수(2^5=32일이 30일 상한을 넘으므로 그 이상은 볼 필요가 없다).
FAILED_TARGET_HISTORY = 6


#: 대상 하나의 잘못이 아니라 키 전체의 문제로 남긴 실패(인증·쿼터). 대상별 지수 대기에 세지 않는다. 연속 실패로 멈춘
#: 실행의 실패는 센다 — 매일 같은 오류를 내는 대상이 셋 이상이면 장애와 구분할 수 없고, 세지 않으면 지수 대기가 무력해진다.
KEY_WIDE_FAILURES = frozenset({"VworldAuthError", "VworldRateLimitError"})
#: 하루 한 번 schedule은 매일 같은 시각보다 조금 이르거나 늦게 돈다. 대기(N일)를 정확히 N×24시간으로 비교하면 하루씩 더
#: 밀리므로 이만큼 여유를 둔다.
FAILED_TARGET_BACKOFF_SLACK = timedelta(hours=2)
#: 원천 형식 변경을 원천 전체 문제로 보는 서로 다른 대상 수. 한 대상의 특이 응답(예: 세종 주소의 `level2` 부재)이
#: 하루 실행 전체를 멈추고 뒤 대상을 굶기지 않게, 대상 하나의 drift는 그 대상의 실패로만 남긴다(대상별 대기에 센다).
SOURCE_WIDE_DRIFT_TARGETS = 2

# VWorld 응답은 라이브러리(`vworld`)가 dict 그대로 넘긴다 — 필드 해석은 이 모듈(과 `rail_locations`)이 한다.
# 아래 키가 응답 전체에서 사라지면(형식 변경) 모든 후보가 조용히 "불일치"로 빠지므로 실행 실패로 드러낸다.
#: 장소 검색(`search` type=place) 결과 행에서 읽는 필드.
VWORLD_SEARCH_ITEM_FIELDS: dict[str, tuple[str, ...]] = {
    "title": ("title",), "category": ("category",), "address": ("address",), "point": ("point",),
}
VWORLD_SEARCH_ITEM_KNOWN_KEYS = ("id",)
VWORLD_POINT_FIELDS: dict[str, tuple[str, ...]] = {"longitude": ("x",), "latitude": ("y",)}
#: 지번·도로명 중 하나만 오는 행이 있어 둘을 한 필드의 alias로 본다.
VWORLD_SEARCH_ADDRESS_FIELDS: dict[str, tuple[str, ...]] = {"address": ("parcel", "road")}
#: 주소 좌표 변환(`getcoord`) 응답에서 `rail_locations.choose_rail_address`가 읽는 필드.
VWORLD_GEOCODE_FIELDS: dict[str, tuple[str, ...]] = {"refined": ("refined",), "result": ("result",)}
VWORLD_GEOCODE_KNOWN_KEYS = ("status", "service", "input", "error")
VWORLD_REFINED_FIELDS: dict[str, tuple[str, ...]] = {"text": ("text",), "structure": ("structure",)}
VWORLD_STRUCTURE_FIELDS: dict[str, tuple[str, ...]] = {
    "sido": ("level1",), "sigungu": ("level2",), "road_or_dong": ("level4L",), "number": ("level5",),
}
VWORLD_STRUCTURE_KNOWN_KEYS = ("level0", "level3", "level4LC", "level4A", "level4AC", "detail")
VWORLD_GEOCODE_RESULT_FIELDS: dict[str, tuple[str, ...]] = {"crs": ("crs",), "point": ("point",)}


def check_vworld_search_drift(processed: Any) -> None:
    """검색 결과가 정상(OK)일 때만 본다. NOT_FOUND·빈 결과는 볼 키가 없다."""
    if processed is None or processed.status != "OK":
        return
    endpoint = "search(place)"
    # `record.total`은 검사하지 않는다 — 없으면 이미 `incomplete`(좌표 미확정·deferred, 영수증 parse_status)로 드러난다
    # (test_missing_search_total_never_confirms_coordinate). 조용히 틀린 값이 되는 경로가 아니다.
    items = processed.items
    check_schema_drift(LOCATION_SOURCE, endpoint + " items", items, VWORLD_SEARCH_ITEM_FIELDS,
                       known=VWORLD_SEARCH_ITEM_KNOWN_KEYS)
    check_schema_drift(LOCATION_SOURCE, endpoint + " items.point",
                       [item.get("point") for item in items if isinstance(item, Mapping)], VWORLD_POINT_FIELDS)
    check_schema_drift(LOCATION_SOURCE, endpoint + " items.address",
                       [item.get("address") for item in items if isinstance(item, Mapping)],
                       VWORLD_SEARCH_ADDRESS_FIELDS)


def check_vworld_geocode_drift(response: Mapping[str, Any]) -> None:
    """주소 좌표 변환 응답이 정상(OK)일 때만 본다. 응답 하나가 한 행이라 키가 없으면 곧 형식 변경이다."""
    if response.get("status") != "OK":
        return
    endpoint = "getcoord"
    check_schema_drift(LOCATION_SOURCE, endpoint, [response], VWORLD_GEOCODE_FIELDS, known=VWORLD_GEOCODE_KNOWN_KEYS)
    refined, result = response.get("refined"), response.get("result")
    check_schema_drift(LOCATION_SOURCE, endpoint + " refined", [refined], VWORLD_REFINED_FIELDS)
    if isinstance(refined, Mapping):
        check_schema_drift(LOCATION_SOURCE, endpoint + " refined.structure", [refined.get("structure")],
                           VWORLD_STRUCTURE_FIELDS, known=VWORLD_STRUCTURE_KNOWN_KEYS)
    check_schema_drift(LOCATION_SOURCE, endpoint + " result", [result], VWORLD_GEOCODE_RESULT_FIELDS)
    if isinstance(result, Mapping):
        check_schema_drift(LOCATION_SOURCE, endpoint + " result.point", [result.get("point")], VWORLD_POINT_FIELDS)


def _target_failure(status: str | None, error: str | None) -> bool | None:
    """대상 자신의 실패면 True, 키 전체 문제(세지 않음)면 None, 실패가 아니면 False.

    원천 전체의 형식 변경으로 판정한 실패(`SOURCE_WIDE_DRIFT_PREFIX`)도 세지 않는다 — 세면 원천이 고쳐진 뒤에도 그
    대상이 최대 30일 불리지 않는다. 한 대상에서만 난 drift는 그 대상의 실패로 센다(매일 같은 대상을 다시 부르지 않게).
    """
    if status != "failed":
        return False
    if error in KEY_WIDE_FAILURES or is_source_wide_drift_record(error):
        return None
    return True


def failed_target_backoff(consecutive_failures: int) -> timedelta:
    """연속 실패 횟수에 따른 다음 호출까지의 대기(1→1일, 2→2일, 3→4일 …, 최대 30일)."""
    exponent = min(max(consecutive_failures, 1) - 1, FAILED_TARGET_HISTORY - 1)
    return timedelta(days=exponential_delay(1, exponent, cap=FAILED_TARGET_MAX_BACKOFF_DAYS))


def _province(value: str) -> str:
    for prefix, canonical in (
        ("강원", "강원"), ("경기", "경기"), ("경상남", "경남"), ("경상북", "경북"),
        ("전라남", "전남"), ("전남광주", "전남"), ("전라북", "전북"),
        ("충청남", "충남"), ("충청북", "충북"), ("제주", "제주"),
        ("경남", "경남"), ("경북", "경북"), ("전남", "전남"), ("전북", "전북"),
        ("충남", "충남"), ("충북", "충북"),
        ("서울", "서울"), ("부산", "부산"), ("대구", "대구"), ("인천", "인천"),
        ("광주", "광주"), ("대전", "대전"), ("울산", "울산"), ("세종", "세종"),
    ):
        if value.startswith(prefix):
            return canonical
    return ""


def _candidate(item: Mapping[str, Any]) -> dict[str, Any] | None:
    point = item.get("point")
    address = item.get("address")
    if not isinstance(point, Mapping):
        return None
    try:
        lon, lat = float(point.get("x")), float(point.get("y"))
    except (TypeError, ValueError):
        return None
    if not (124 <= lon <= 132 and 32 <= lat <= 39.5):
        return None
    return {
        "title": str(item.get("title") or "").strip(),
        "category": str(item.get("category") or ""),
        "address": str((address.get("parcel") or address.get("road") or "") if isinstance(address, Mapping) else ""),
        "longitude": lon,
        "latitude": lat,
    }


def choose_bus_location(
    items: list[Mapping[str, Any]], *, name: str, service_type: str, city_name: str | None,
) -> dict[str, Any] | None:
    """이름·시설 분류·시도가 일치하는 단일 승차 터미널만 채택한다."""
    if not name or "_" in name:
        return None
    expected = {name, *(name + suffix for suffix in ("고속버스터미널", "시외버스터미널", "종합버스터미널", "버스터미널", "터미널"))}
    target_subtype = "고속버스터미널" if service_type == "express" else "시외버스터미널"
    matches: list[tuple[int, dict[str, Any]]] = []
    for item in items:
        candidate = _candidate(item)
        if candidate is None or candidate["title"] not in expected:
            continue
        category = candidate["category"]
        if "버스터미널/정류장" not in category or "버스정류장" in category:
            continue
        if target_subtype not in category and "종합버스터미널" not in category and not category.endswith("버스터미널/정류장"):
            continue
        if _province(city_name or "") and _province(city_name or "") != _province(candidate["address"]):
            continue
        priority = 2 if target_subtype in category else 1
        matches.append((priority, candidate))
    if not matches:
        return None
    highest = max(priority for priority, _ in matches)
    precise = {(candidate["longitude"], candidate["latitude"]): candidate
               for priority, candidate in matches if priority == highest}
    return next(iter(precise.values())) if len(precise) == 1 else None


def choose_port_location(items: list[Mapping[str, Any]], *, name: str) -> dict[str, Any] | None:
    """섬 중심점·항로 안내 점을 제외하고 이름이 정확한 단일 여객항 시설만 채택한다."""
    if not name or "_" in name:
        return None
    expected = name if name.endswith("항") else name + "항"
    matches = []
    for item in items:
        candidate = _candidate(item)
        if candidate and candidate["title"] == expected and "항만시설 > 페리/해운" in candidate["category"]:
            matches.append(candidate)
    distinct = {(candidate["longitude"], candidate["latitude"]): candidate for candidate in matches}
    return next(iter(distinct.values())) if len(distinct) == 1 else None


class PlaceLocationCollectionService:
    """한 키의 외부 검색 총량을 24시간 단위로 제한하며 미확인 장소를 순차 보강한다."""

    def __init__(self, settings: Settings, *, client_factory: Callable[..., VworldClient] = VworldClient) -> None:
        self.settings = settings
        self.client_factory = client_factory

    async def collect(self, session: AsyncSession, *, kinds=None) -> dict[str, Any]:
        if not self.settings.place_location_collection_enabled or not self.settings.vworld_api_key:
            return {"status": "skipped", "reason": "place location collection or VWorld key is disabled"}
        async with self._postgres_collection_lease(session) as acquired:
            if not acquired:
                return {"status": "skipped", "reason": "another VWorld place collection is active"}
            return await self._collect_unlocked(session, kinds=kinds)

    @asynccontextmanager
    async def _postgres_collection_lease(self, session: AsyncSession) -> AsyncIterator[bool]:
        engine = session.bind
        if engine is None or engine.dialect.name != "postgresql":
            yield True
            return
        async with engine.connect() as connection:
            acquired = bool(await connection.scalar(text(
                "SELECT pg_try_advisory_lock(hashtext('kor_travel_forest:vworld_place_collection'))"
            )))
            # Session-level lock은 transaction commit 뒤에도 유지된다. 긴 검색 동안 idle transaction을 남기지 않는다.
            await connection.commit()
            try:
                yield acquired
            finally:
                if acquired:
                    released = bool(await connection.scalar(text(
                        "SELECT pg_advisory_unlock(hashtext('kor_travel_forest:vworld_place_collection'))"
                    )))
                    await connection.commit()
                    if not released:
                        raise RuntimeError("VWorld place collection advisory lock was not released")

    @staticmethod
    async def _retry_after(session: AsyncSession, endpoint: str, previous: RawApiResponse) -> timedelta:
        """직전 영수증 상태별 재호출 간격. 성공 30일, 실패는 연속 실패 수에 따라 늘리고, 그 밖(incomplete 등)은 1일."""
        if previous.parse_status == "success":
            return timedelta(days=30)
        if previous.parse_status != "failed":
            return timedelta(days=1)
        if _target_failure(previous.parse_status, previous.parse_error) is None:
            # 키 교체·제공기관 회복 뒤 바로 다시 부른다(다음 정기 실행).
            return timedelta(days=1) - FAILED_TARGET_BACKOFF_SLACK
        recent = (await session.execute(select(RawApiResponse.parse_status, RawApiResponse.parse_error).where(
            RawApiResponse.source == LOCATION_SOURCE, RawApiResponse.endpoint == endpoint,
        ).order_by(RawApiResponse.received_at.desc(), RawApiResponse.id.desc())
            .limit(2 * FAILED_TARGET_HISTORY))).all()
        streak = 0
        for status, error in recent:
            own = _target_failure(status, error)
            if own is None:
                continue  # 키 전체 문제는 세지도 끊지도 않는다.
            if not own:
                break
            streak += 1
        return failed_target_backoff(streak) - FAILED_TARGET_BACKOFF_SLACK

    async def _collect_unlocked(self, session: AsyncSession, *, kinds=None) -> dict[str, Any]:
        run = CollectionRun(started_at=now_utc(), status="running", trigger=TRIGGER)
        session.add(run)
        await session.commit()
        summary = {"provider_calls": 0, "bus_locations": 0, "port_locations": 0, "rail_locations": 0, "unmatched": 0,
                   "deferred": 0, "provider_failed": 0, "provider_blocked": 0, "backoff_skipped": 0}
        consecutive_failures = 0
        #: 이번 실행에서 형식 변경이 난 대상(영수증 endpoint → (영수증 id, 예외)).
        drift: dict[str, tuple[int, BaseException]] = {}
        try:
            async with self.client_factory(
                api_key=self.settings.vworld_api_key, timeout=self.settings.api_timeout_seconds,
                max_retries=0, max_rps=100.0,
            ) as client:
                async for kind, row in iter_missing_place_targets(session, include_rail=True, kinds=kinds):
                    await session.refresh(row)
                    if row.latitude is not None or getattr(row, "location_source", None) == "admin_manual":
                        continue
                    rail_query = rail_address_query(row) if kind == "rail" else None
                    if kind == "rail":
                        if rail_query is None:
                            summary["unmatched"] += 1
                            continue
                        name = row.station_name.strip()
                        query, address_type = rail_query
                        endpoint = f"vworld:rail-address:{row.id}"
                        input_signature = rail_address_signature(row.station_name, row.road_address, row.lot_address)
                    elif kind == "bus":
                        if await matching_place_names(session, kind, row) != 1:
                            continue
                        name = row.terminal_name.strip()
                        suffix = "고속버스터미널" if row.service_type == "express" else "시외버스터미널"
                        query = name if "터미널" in name else name + suffix
                        endpoint = f"vworld:bus:{row.service_type}:{row.terminal_id}"
                    else:
                        if await matching_place_names(session, kind, row) != 1:
                            continue
                        name = row.port_name.strip()
                        query = name if name.endswith("항") else name + "항"
                        endpoint = f"vworld:port:{row.port_id}"
                    if not name or "_" in name:
                        continue
                    previous = await session.scalar(select(RawApiResponse).where(
                        RawApiResponse.source == LOCATION_SOURCE, RawApiResponse.endpoint == endpoint,
                    ).order_by(RawApiResponse.received_at.desc(), RawApiResponse.id.desc()).limit(1))
                    now = now_utc()
                    if previous is not None:
                        received = previous.received_at.replace(tzinfo=UTC) if previous.received_at.tzinfo is None else previous.received_at
                        if ((previous.request_params_json or {}).get("query") == query
                                and (previous.request_params_json or {}).get("name") == name
                                and (kind != "rail" or (previous.request_params_json or {}).get("input_signature") == input_signature)
                                and (previous.request_params_json or {}).get("city_name") == (
                                    row.city_name if kind == "bus" else None)
                                and now - received < await self._retry_after(session, endpoint, previous)):
                            if previous.parse_status == "failed":
                                summary["backoff_skipped"] += 1  # 실패 대상 지수 대기로 이번에 부르지 않음
                            continue
                    if session.bind is not None and session.bind.dialect.name == "postgresql":
                        await session.execute(text("SELECT pg_advisory_xact_lock(420053)"))
                    # 다른 Dagster 실행이 먼저 예약했을 수 있으므로 lock 아래서 다시 확인한다.
                    latest_id = await session.scalar(select(RawApiResponse.id).where(
                        RawApiResponse.source == LOCATION_SOURCE, RawApiResponse.endpoint == endpoint,
                        RawApiResponse.received_at >= now - timedelta(days=1),
                    ).order_by(RawApiResponse.received_at.desc(), RawApiResponse.id.desc()).limit(1))
                    if latest_id is not None and (previous is None or latest_id != previous.id):
                        await session.commit()
                        continue
                    calls = int(await session.scalar(select(func.count()).select_from(RawApiResponse).where(
                        RawApiResponse.source == LOCATION_SOURCE,
                        RawApiResponse.received_at >= now - timedelta(days=1),
                    )) or 0)
                    if calls >= self.settings.place_location_max_calls_per_day:
                        summary["deferred"] += 1
                        await session.commit()
                        break
                    receipt = RawApiResponse(collection_run_id=run.id, source=LOCATION_SOURCE,
                        endpoint=endpoint, request_params_json={"query": query, "name": name,
                            **({"input_signature": input_signature, "address_type": address_type} if kind == "rail" else {}),
                            "city_name": row.city_name if kind == "bus" else None}, status_code=0,
                        body_text="null", received_at=now, parse_status="pending", parse_error=None)
                    session.add(receipt)
                    await session.commit()
                    summary["provider_calls"] += 1
                    try:
                        if kind == "rail":
                            try:
                                raw = await client.get_coord(query, address_type)
                                parsed = parse_geocode_response(raw).response
                                if parsed.get("status") not in ("OK", "NOT_FOUND"):
                                    raise RuntimeError("VWorld address lookup failed")
                                check_vworld_geocode_drift(parsed)
                                selected = choose_rail_address(parsed, address=query, address_type=address_type,
                                                               province=_province)
                            except VworldNoDataError:
                                selected = None
                            receipt.status_code, receipt.parse_status = 200, "success"
                            receipt.body_text = json.dumps({"selected": selected}, ensure_ascii=False)
                            if selected is None:
                                summary["unmatched"] += 1
                            else:
                                await lock_rail_station_reference_catalog(session)
                                await session.refresh(row, with_for_update=True)
                                if (row.latitude is None and row.longitude is None
                                        and input_signature == rail_address_signature(
                                            row.station_name, row.road_address, row.lot_address)):
                                    row.latitude, row.longitude = selected["latitude"], selected["longitude"]
                                    row.raw_item_json = {**(row.raw_item_json or {}),
                                        "_vworld_address": {**selected, "version": 1,
                                            "input_signature": input_signature}, "coordinate_source": "vworld_address"}
                                    summary["rail_locations"] += 1
                                else:
                                    summary["deferred"] += 1
                            await session.commit()
                            consecutive_failures = 0
                            await asyncio.sleep(self.settings.place_location_request_interval_seconds)
                            continue
                        try:
                            raw = await client.search_place(query, size=100)
                        except VworldNoDataError:
                            processed = None
                        else:
                            processed = process_search_response(parse_search_response(raw))
                            if processed.status not in ("OK", "NOT_FOUND"):
                                raise RuntimeError("VWorld search failed")
                            check_vworld_search_drift(processed)
                        raw_total = (processed.record or {}).get("total") if processed is not None else 0
                        try:
                            count = int(raw_total) if raw_total is not None else None
                        except (TypeError, ValueError):
                            count = None
                        incomplete = processed is not None and processed.status == "OK" and (
                            count is None or count != len(processed.items)
                        )
                        selected = None
                        if processed is not None and not incomplete:
                            selected = (choose_bus_location(processed.items, name=name,
                                service_type=row.service_type, city_name=row.city_name) if kind == "bus"
                                else choose_port_location(processed.items, name=name))
                        receipt.status_code = 200
                        receipt.parse_status = "incomplete" if incomplete else "success"
                        receipt.body_text = json.dumps({"selected": selected, "returned": len(processed.items) if processed else 0,
                            "total": count}, ensure_ascii=False)
                        if incomplete:
                            summary["deferred"] += 1
                        elif selected is None:
                            summary["unmatched"] += 1
                        else:
                            await session.refresh(row, with_for_update=True)
                            if row.latitude is None and row.location_source != "admin_manual":
                                row.latitude = selected["latitude"]
                                row.longitude = selected["longitude"]
                                row.location_source = LOCATION_SOURCE
                                row.raw_item_json = {**(row.raw_item_json or {}), "_vworld_place": selected}
                                summary["bus_locations" if kind == "bus" else "port_locations"] += 1
                        await session.commit()
                        consecutive_failures = 0
                    except Exception as exc:
                        await session.rollback()
                        stored = await session.get(RawApiResponse, receipt.id)
                        assert stored is not None
                        stored.parse_status = "failed"
                        # 키 전체 실패(`KEY_WIDE_FAILURES`)는 하위 클래스여도 기반 이름으로 남겨 대기 분류가 놓치지 않게 한다.
                        stored.parse_error = (classified_error_name(exc, (VworldAuthError, VworldRateLimitError))
                                              or run_error_message(exc, secrets=provider_secrets(self.settings)))
                        await session.commit()
                        if is_schema_drift_error(exc):
                            # 대상 하나의 drift는 그 대상의 실패다(다음 대상으로 넘어간다, 연속 실패에 세지 않는다).
                            # 서로 다른 대상 SOURCE_WIDE_DRIFT_TARGETS곳에서 나면 원천 전체로 보고 멈춘다(아래 실행 끝).
                            drift.setdefault(endpoint, (receipt.id, exc))
                            summary["deferred"] += 1
                            summary["provider_failed"] += 1
                            summary["schema_drift_targets"] = len(drift)
                            if len(drift) >= SOURCE_WIDE_DRIFT_TARGETS:
                                break
                            continue
                        summary["deferred"] += 1
                        summary["provider_failed"] += 1
                        consecutive_failures += 1
                        # 인증·쿼터는 키 전체의 문제라 바로 멈춘다. 그 밖의 실패는 대상 하나의 문제일 수 있어
                        # 다음 대상으로 넘어가되, 연속 실패가 이어지면 제공기관 장애로 보고 멈춘다.
                        if (isinstance(exc, (VworldAuthError, VworldRateLimitError))
                                or consecutive_failures >= MAX_CONSECUTIVE_PROVIDER_FAILURES):
                            summary["provider_blocked"] = 1
                            break
                        await asyncio.sleep(2)
                        continue
                    await asyncio.sleep(self.settings.place_location_request_interval_seconds)
            if len(drift) >= SOURCE_WIDE_DRIFT_TARGETS:
                # 원천 전체의 형식 변경: 대상 영수증은 대상 실패 대기에서 빼고(원천이 고쳐지면 다음 실행에 다시 부른다)
                # 실행은 첫 drift 예외로 실패시킨다(메시지에 사라진 필드).
                for receipt_id, _exc in drift.values():
                    stored = await session.get(RawApiResponse, receipt_id)
                    if stored is not None and not is_source_wide_drift_record(stored.parse_error):
                        stored.parse_error = SOURCE_WIDE_DRIFT_PREFIX + (stored.parse_error or "")
                await session.commit()
                raise next(iter(drift.values()))[1]
            run.status = "partial_success" if summary["deferred"] else "success"
            run.finished_at = now_utc()
            await session.commit()
            return {"status": run.status, "run_id": run.id, **summary}
        except BaseException as exc:
            await session.rollback()
            stored = await session.get(CollectionRun, run.id)
            if stored is not None:
                stored.status = "failed"
                stored.finished_at = now_utc()
                stored.error_message = run_error_message(exc, secrets=provider_secrets(self.settings))
                await session.commit()
            raise
