"""교통 자료 동기화. 원문과 인증 정보는 저장하지 않는다."""

import argparse
import asyncio
import hashlib
import json
import logging
from dataclasses import fields
from datetime import timedelta
from typing import get_args

from kortravelcommon.page_progress import check_page_progress
from kric import (
    KricAuthError,
    KricError,
    KricInvalidParameterError,
    KricNetworkError,
    KricRateLimitError,
    KricSchemaDriftError,
    KricServerError,
)
from kric import maritime as maritime_sdk
from kric.maritime import KomsaPagination

from app.core.config import get_settings
from app.core.time_utils import SEOUL_TZ, now_utc
from app.db.session import create_engine_and_session_factory
from app.mobility import Dataset, attach, publish


def text(value):
    return str(value).strip() if value is not None else ""


def number(value):
    s = text(value)
    return int(s) if s.isdecimal() else None


def coordinate(value, low, high):
    try:
        n = float(value)
        return n if low <= n <= high else None
    except (ValueError, TypeError):
        return None


def parking(row, at, operations=None, realtime=None):
    live = "prk_center_id" in row
    identifier = text(row.get("prk_center_id" if live else "주차장 관리번호"))
    name = text(row.get("prk_plce_nm" if live else "주차장명"))
    address = text(row.get("prk_plce_adres" if live else "주차장 주소"))
    if not identifier or not name or text(row.get("주차장 폐지일자")):
        return None
    rt = realtime or {}
    capacity = number(rt.get("pkfc_ParkingLots_total"))
    if capacity is None:
        capacity = number(row.get("prk_cmprt_co" if live else "주차장의 총 주차구획 수"))
    free = number(rt.get("pkfc_Available_ParkingLots_total"))
    if free is not None and capacity is not None and free > capacity:
        free = None
    return dict(
        provider_id=identifier,
        source="15099883" if live else "15134478",
        name=name,
        address=address or None,
        capacity=capacity,
        available_spaces=free,
        availability_collected_at=at.isoformat() if free is not None else None,
        free_minutes=number((operations or {}).get("opertn_bs_free_time")),
        latitude=coordinate(row.get("prk_plce_entrc_la" if live else "주차장 입구위치 위도"), 32, 40),
        longitude=coordinate(row.get("prk_plce_entrc_lo" if live else "주차장 입구위치 경도"), 124, 132),
    )


PARKING_MAX_PAGES = 9999


async def parking_index(method):
    index = {}
    total = None
    count = 0
    previous = None
    page_no = 1
    while True:
        page = await method(page_no=page_no, num_of_rows=100)
        if total is None:
            total = page.total_count
        if total != page.total_count or page.page_no != page_no:
            raise ValueError("주차장 페이지 변경")
        count += len(page.items)
        keys = [text(item.raw.get("prk_center_id")) for item in page.items]
        fingerprint = json.dumps(keys, ensure_ascii=False)
        has_next = page_no < page.total_pages
        progress = check_page_progress(
            previous, fingerprint, page_number=page_no, max_pages=PARKING_MAX_PAGES, has_next=has_next,
        )
        if progress.repeated:
            # 같은 ID 목록도 응답 건수에는 포함하되 모두 중복이므로 다른 자료와 연결하지 않는다.
            index.update(dict.fromkeys(key for key in keys if key))
        else:
            for key, item in zip(keys, page.items, strict=True):
                if key:
                    index[key] = None if key in index else item.raw
        if not has_next:
            if count != total:
                raise ValueError("주차장 응답 누락")
            return index
        if progress.limit_exceeded:
            raise ValueError("주차장 페이지 한도 초과")
        previous = fingerprint
        page_no += 1


def _parking_failure(error):
    from datagokr.exceptions import ApiErrorResponse, ResponseParseError, TransportError

    if type(error) is TransportError:
        status = error.status_code
        if type(status) is int and 100 <= status <= 599:
            return "http", status, status in (500, 502, 503, 504)
        # 고정 SDK에서 전송 3회 소진에만 쓰는 표식. 다른 상태 없는 요청 오류는 제외한다.
        if status is None and error.args == ("HTTP transport failed after 3 attempts",):
            return "network_exhausted", "-", True
        return "forest_other", "-", False
    if isinstance(error, ApiErrorResponse):
        return "provider_result", "-", False
    if isinstance(error, ResponseParseError):
        return "parse", "-", False
    if isinstance(error, asyncio.CancelledError):
        return "cancelled", "-", False
    return "other", "-", False


async def lots(client, live, at, *, check_owner=None, log=None):
    if not live:
        return [
            item
            async for row in client.file_data.iter_file_all("datagokr_parking_facilities")
            if (item := parking(row.raw, at))
        ]
    api = client.parking_info
    log = log if log is not None else logging.getLogger(__name__)
    retried = False

    async def read(stage, method):
        if check_owner is not None:
            check_owner()

        async def request(*, page_no, num_of_rows):
            nonlocal retried
            attempt = 1
            while True:
                try:
                    page = await method(page_no=page_no, num_of_rows=num_of_rows)
                except (Exception, asyncio.CancelledError) as error:
                    reason, status, transient = _parking_failure(error)
                    retry = transient and not retried
                    log.warning(
                        "datagokr parking-live stage=%s page=%d size=%d attempt=%d reason=%s status=%s retry=%s",
                        stage, page_no, num_of_rows, attempt, reason, status, retry,
                    )
                    if not retry:
                        raise
                else:
                    if attempt == 2:
                        log.info("datagokr parking-live stage=%s page=%d attempt=2 recovered=True", stage, page_no)
                    return page
                # 세 자료가 추가 SDK 호출 한 번을 공유한다. 페이지 검증과 적재는 재시도하지 않는다.
                retried = True
                attempt += 1
                await asyncio.sleep(2)
                if check_owner is not None:
                    check_owner()

        return await parking_index(request)

    facilities = await read("facilities", api.facilities)
    operations = await read("operations", api.operations)
    realtime = await read("realtime", api.realtime)
    return [
        item
        for key, row in facilities.items()
        if row and (item := parking(row, at, operations.get(key), realtime.get(key)))
    ]


async def shelters(client):
    result = []
    for row in (await client.facility.drowsy_shelters()).items:
        item = row.model_dump(mode="json", exclude={"raw"})
        identity = [row.name, row.route_no, row.direction, row.latitude, row.longitude]
        item["provider_id"] = hashlib.sha256(str(identity).encode()).hexdigest()
        result.append(item)
    return result


def _maritime_fields(item):
    return {
        f.name: getattr(item, f.name)
        for f in fields(item)
        if f.name not in {"raw", "remarks", "cancellation_other_reason", "vessel_number", "operator_name"}
    }


async def pages(method, *, allow_initial_denial=False, **kwargs):
    pagination = KomsaPagination()
    rows = []
    for n in range(1, 101):
        try:
            page = await method(page_no=n, num_of_rows=100, pagination=pagination, **kwargs)
        except KricAuthError:
            # 한쪽만 승인된 경우 첫 페이지 거절만 대체한다. 중간에 끊긴 자료로는 교체하지 않는다.
            if n == 1 and allow_initial_denial:
                return []
            raise
        rows.extend(_maritime_fields(x) for x in page)
        if pagination.complete or len(page) < 100:
            return rows
    raise ValueError("항로 페이지 한도 초과")


_ROUTES = ("licensed", "operating")


def _forecast_identity(row):
    # 같은 원천에서는 코드가 있으면 이름 변경을 무시하고, 없으면 이름을 보존한다.
    identity = []
    for kind in _ROUTES:
        code = text(row.get(f"{kind}_route_code"))
        identity.append((code, "" if code else text(row.get(f"{kind}_route_name"))))
    return tuple(identity)


def _compatible_routes(left, right):
    shared = False
    for kind in _ROUTES:
        a, b = (text(row.get(f"{kind}_route_code")) for row in (left, right))
        if not (a and b):
            a, b = (text(row.get(f"{kind}_route_name")) for row in (left, right))
        if a and b:
            if a != b:
                return False
            shared = True
    # 양쪽 모두 항로 정보가 있으면 실제로 일치하는 차원이 필요하다.
    # 한쪽이 완전히 비었을 때만 기존 선박·출항시각의 일대일 판정을 허용한다.
    return shared or any(not any(code or name for code, name in _forecast_identity(row)) for row in (left, right))


_ROUTE_NAMES = tuple(f"{kind}_route_name" for kind in _ROUTES)
_FORECAST_IDS = ("branch_code", "departure_port_code", "direction_code", "route_category_code")
_FORECAST_FLAGS = (
    "operation_flag", "cancellation_flag", "non_operation_flag", "delay_flag", "review_flag",
)
_STATUS_PAIRS = tuple(
    (f"{kind}_code", f"{kind}_name")
    for kind in ("operation_type", "control_reason", "non_operation_reason", "delay_reason")
)


def _forecast_decision(row):
    # 숫자 코드, 사유, 지연·검토 여부 또는 부정 플래그만으로 운항·결항을 추정하지 않는다.
    label = text(row.get("operation_type_name")).replace(" ", "")
    operating = label in {"운항", "정상운항"} or row.get("operation_flag") == "Y"
    cancelled = label in {"결항", "비운항", "운항취소"} or any(
        row.get(field) == "Y" for field in ("cancellation_flag", "non_operation_flag")
    )
    if operating and cancelled:
        raise ValueError("예보 운항 여부가 모순됩니다.")
    if operating or cancelled:
        return operating
    return None


def _record_forecast(feed, row):
    # 같은 원천의 모든 페이지에서 비어 있지 않은 근거를 누적한다. 항로 별칭만 관측한 쌍으로 보존한다.
    evidence, aliases, witnessed = feed.setdefault(_forecast_identity(row), ({}, set(), set()))
    witnessed.update(pair for pair in _STATUS_PAIRS if all(text(row.get(key)) for key in pair))
    for field, raw in row.items():
        if field in _ROUTE_NAMES:
            evidence.setdefault(field, None)
            continue
        value = text(raw)
        if field.endswith("_flag"):
            value = value.upper()
        if field == "departure_time" and value:
            value = value.zfill(4)
        if value and evidence.get(field) and evidence[field] != value:
            raise ValueError("예보 운항 정보가 중복 행에서 다릅니다.")
        if value or field not in evidence:
            evidence[field] = value or None
    _forecast_decision(evidence)
    aliases.add(tuple(text(row.get(field)) for field in _ROUTE_NAMES))


def _ordered_variants(group):
    evidence, aliases, witnessed = group
    # 같은 항목의 값 충돌은 이미 거부했다. 모든 페이지를 본 뒤 실제로 함께 나온 쌍인지 확인한다.
    for pair in _STATUS_PAIRS:
        if pair not in witnessed and all(evidence.get(key) for key in pair):
            raise ValueError("예보 운항 코드와 명칭의 대응을 확인할 수 없습니다.")
    return [
        evidence | {field: value or None for field, value in zip(_ROUTE_NAMES, names) if value}
        for names in sorted(aliases, key=lambda names: (names.count(""), names))
    ]


def _merge_status_pairs(merged, preferred, other, *, fill_empty_pairs):
    for code, name in _STATUS_PAIRS:
        selected = preferred
        if not preferred.get(code) and not preferred.get(name):
            if not fill_empty_pairs or not (other.get(code) or other.get(name)):
                continue
            selected = other
        elif not preferred.get(code) or not preferred.get(name):
            # 한쪽만 있으면 그 값이 일치하는 완전한 쌍에서만 보완한다.
            key = code if preferred.get(code) else name
            if other.get(key) == preferred[key] and other.get(code) and other.get(name):
                selected = other
        merged[code], merged[name] = selected.get(code), selected.get(name)


def _merge_forecast_pair(detail, basic):
    primary, fallback = _forecast_decision(detail), _forecast_decision(basic)
    if primary is not None and fallback is not None and primary != fallback:
        raise ValueError("예보 운항 여부가 모순됩니다.")
    merged = detail.copy()
    for field in _FORECAST_IDS:
        if basic.get(field):
            if detail.get(field) and detail[field] != basic[field]:
                raise ValueError("예보 운항 식별자가 원천별로 다릅니다.")
            merged[field] = basic[field]
    for kind in ("branch", "departure_port"):
        name, code = f"{kind}_name", f"{kind}_code"
        if not basic.get(name):
            continue
        if detail.get(name) and detail[name] != basic[name] and not (detail.get(code) and basic.get(code)):
            raise ValueError("예보 운항 식별 명칭이 원천별로 다릅니다.")
        if not detail.get(name):
            merged[name] = basic[name]
    # 명확한 판정이 있는 원천을 우선하고, 양쪽 모두 판정이 없으면 상세의 빈 항목만 보완한다.
    if primary is None:
        for field in _FORECAST_FLAGS:
            if basic.get(field) and (fallback is not None or not detail.get(field)):
                merged[field] = basic[field]
    if primary is None and fallback is not None:
        _merge_status_pairs(merged, basic, detail, fill_empty_pairs=True)
    else:
        _merge_status_pairs(merged, detail, basic, fill_empty_pairs=primary is None)
    for kind in _ROUTES:
        field = f"{kind}_route_code"
        if not text(detail.get(field)) and text(basic.get(field)):
            merged[field] = basic[field]
    return merged


def _merge_sailing(detail, basic):
    # 같은 날짜·선박·출항시각 안에서 코드로 확정된 쌍을 먼저 제외한다.
    exact = {key for key in detail.keys() & basic.keys() if any(code for code, _ in key)}
    remaining = {key: _ordered_variants(rows) for key, rows in basic.items() if key not in exact}
    used = set()
    result = []
    for left, group in detail.items():
        variants = _ordered_variants(group)
        if left in exact:
            result.append(_merge_forecast_pair(variants[0], _ordered_variants(basic[left])[0]))
            continue
        match = None
        for right, candidates in remaining.items():
            # 별칭 여러 개가 일치해도 같은 코드끼리는 한 쌍이다. 첫 행만 보면 다른 코드의 별칭을 놓친다.
            pair = next(((a, b) for a in variants for b in candidates if _compatible_routes(a, b)), None)
            if pair is None:
                continue
            if match is not None or right in used:
                raise ValueError("예보 항로 대응이 모호합니다.")
            match = pair
            used.add(right)
        if match is None:
            result.append(variants[0])
            continue
        result.append(_merge_forecast_pair(*match))
    result.extend(rows[0] for key, rows in remaining.items() if key not in used)
    return result


async def forecasts(client, target):
    sailings = {}
    for detailed in (True, False):
        batch = await pages(
            client.get_coastal_ferry_forecasts, forecast_date=target, detailed=detailed,
            allow_initial_denial=detailed or bool(sailings),
        )
        for row in batch:
            if row["forecast_date"] != target.strftime("%Y%m%d"):
                raise ValueError("예보 대상일 불일치")
            sailing = (row["vessel_code"], row["departure_time"].zfill(4))
            detail, basic = sailings.setdefault(sailing, ({}, {}))
            _record_forecast(detail if detailed else basic, row)
    return [row for detail, basic in sailings.values() for row in _merge_sailing(detail, basic)]


# SDK는 오류 응답과 페이지·필드 검증 오류 모두 KricServerError로 전달한다.
# 정확히 식별한 일시 오류만 재호출한다. 원문·선박명·인증 URL은 로그에 넣지 않는다.
def _ferry_reason(error):
    if isinstance(error, KricAuthError):
        return "auth"
    if isinstance(error, KricRateLimitError):
        return "quota"
    if isinstance(error, KricInvalidParameterError):
        return "parameter"
    if isinstance(error, KricSchemaDriftError):
        return "schema"
    if type(error) is KricNetworkError:
        return "network"
    if type(error) is not KricServerError:
        return "other"
    message = error.args[0] if len(error.args) == 1 else None
    if not isinstance(message, str):
        return "server_unknown"
    if message in {f"data.go.kr maritime request failed: HTTP {n}" for n in (500, 502, 503, 504)}:
        return "http_transient"
    if message.startswith("data.go.kr maritime request failed: HTTP "):
        return "http_other"
    if message == "data.go.kr maritime API returned an error":
        return "provider_result"
    if message == "data.go.kr maritime response is not JSON":
        return "invalid_json"
    if message.startswith(("KOMSA 페이지", "KOMSA 누적", "KOMSA 전체", "KOMSA totalCount", "KOMSA 응답 pageNo")):
        return "pagination"
    if message == "KRIC KOMSA is missing required fields: nvg_seawy_cd":
        return "missing_operating_code"
    if message.startswith(("KRIC ", "KOMSA 응답 식별자")):
        return "fields"
    if message.startswith(("KOMSA ", "data.go.kr maritime ")):
        return "response"
    return "server_unknown"


def _route_reader(client):
    # 고정 SDK의 공개 항로 메서드는 변환 실패 시 페이지 메타데이터를 반환하지 않는다.
    # 같은 SDK의 요청·페이지 검증·행 변환을 사용하되 분할 전 부모 응답부터 총건수를 고정한다.
    total = None
    echoed_page = False

    async def read_page(*, page_no, num_of_rows, pagination):
        nonlocal total, echoed_page
        params = maritime_sdk._page_params(page_no, num_of_rows)
        payload = await client._komsa_payload("oprt-rt-info-v3", params)
        missing = None
        with maritime_sdk._komsa_page(payload, num_of_rows, page_no, pagination) as rows:
            body = payload.get("response", payload)["body"]
            if "totalCount" not in body:
                raise KricServerError("KOMSA totalCount 변경 또는 누락")
            current = maritime_sdk._total_count(payload)
            if total is not None and current != total:
                raise KricServerError("KOMSA totalCount 변경 또는 누락")
            total = current
            if echoed_page and "pageNo" not in body:
                raise KricServerError("KOMSA 응답 pageNo 누락")
            echoed_page = "pageNo" in body
            try:
                return tuple(maritime_sdk._parse_route(row) for row in rows)
            except KricServerError as error:
                if num_of_rows != 1 or _ferry_reason(error) != "missing_operating_code":
                    raise
                # 단일 결측만 정상적으로 문맥을 종료해 SDK가 실제 행 수와 총건수를 기록하게 한다.
                missing = error
        raise missing

    return read_page


async def _ferry_routes(request, log):
    # 코드 누락은 페이지 전체가 아닌 단일 행에서 재확인한 경우에만 제외한다.
    # 페이지 크기를 바꿔도 원래 범위 밖을 읽지 않게 0 기반 절대 위치로 분할한다.
    pagination = KomsaPagination()
    omitted = 0

    async def block(offset, size):
        nonlocal omitted
        try:
            page = await request(page_no=offset // size + 1, num_of_rows=size, pagination=pagination)
        except KricServerError as error:
            if _ferry_reason(error) != "missing_operating_code":
                raise
        else:
            return [_maritime_fields(item) for item in page], len(page)

        if size == 1:
            omitted += 1
            return [], 1
        width = {100: 25, 25: 5, 5: 1}[size]
        rows = []
        count = 0
        before = omitted
        for start in range(offset, offset + size, width):
            part, scanned = await block(start, width)
            rows.extend(part)
            count += scanned
            if pagination.complete or scanned < width:
                break
        if omitted == before:
            raise ValueError("분할 조회에서 누락 항로를 확인하지 못했습니다.")
        return rows, count

    routes = []
    for offset in range(0, 10_000, 100):
        batch, scanned = await block(offset, 100)
        routes.extend(batch)
        if pagination.complete or scanned < 100:
            if omitted:
                log.warning("KOMSA ferry stage=route reason=missing_operating_code omitted=%d", omitted)
            return routes
    raise ValueError("항로 페이지 한도 초과")


async def _ferry_snapshot(client, day, dataset, check_owner, log):
    target = day.strftime("%Y%m%d")
    retried = False

    async def read(stage, method, *, ordinal=0, **params):
        calls = 0
        seen = set()

        async def request(**kwargs):
            nonlocal calls, retried
            page_no = kwargs["page_no"]
            while True:
                if calls >= 100:
                    log.warning("KOMSA %s stage=%s reason=request_limit", dataset, stage)
                    raise ValueError("항로 페이지 한도 초과")
                calls += 1
                try:
                    page = await method(**kwargs)
                    break
                except KricError as error:
                    reason = _ferry_reason(error)
                    retry = (
                        dataset == "ferry" and not retried and calls < 100
                        and reason in {"network", "http_transient"}
                    )
                    log.warning(
                        "KOMSA %s stage=%s reason=%s page=%d size=%d vessel_index=%d retry=%s",
                        dataset, stage, reason, page_no, kwargs["num_of_rows"], ordinal, retry,
                    )
                    if not retry:
                        raise
                # 실패한 요청은 SDK 페이지 상태를 전진시키지 않는다. 실행 전체에서 한 번만 재시도한다.
                retried = True
                await asyncio.sleep(2)
                if check_owner is not None:
                    check_owner()
            if len(page) == 100:
                data = json.dumps([_maritime_fields(x) for x in page], sort_keys=True)
                fingerprint = hashlib.sha256(data.encode()).digest()
                if fingerprint in seen:
                    log.warning("KOMSA %s stage=%s reason=repeated_page page=%d", dataset, stage, page_no)
                    raise ValueError("여객선 페이지 중복")
                seen.add(fingerprint)
            return page

        if stage == "route":
            return await _ferry_routes(request, log)
        result = await pages(request, **params)
        if not result and stage != "specs":
            log.warning("KOMSA %s stage=%s reason=empty vessel_index=%d", dataset, stage, ordinal)
            raise ValueError("여객선 조회 결과 누락")
        return result

    rows = await read("status", client.get_coastal_ferry_statuses, schedule_date=day)
    vessels = {}
    for row in rows:
        name = text(row.get("vessel_name"))
        code = text(row.get("vessel_code"))
        if not name or not code or row.get("schedule_date") != target:
            log.warning("KOMSA %s stage=status reason=identity", dataset)
            raise ValueError("여객선 운항상태 식별 정보 불일치")
        vessels.setdefault(name, set()).add(code)

    if dataset == "specs":
        specs = []
        for ordinal, name in enumerate(sorted(vessels), 1):
            specs.extend(await read("specs", client.get_coastal_ferry_specs, ordinal=ordinal, vessel_name=name))
        return specs

    routes = await read("route", _route_reader(client))
    keys = ["licensed_route_code", "operating_route_code"]
    attach(rows, routes, keys, "route")
    unmatched = sum(row["route"] is None for row in rows)
    if unmatched:
        log.warning("KOMSA ferry stage=route reason=unmatched status_rows=%d", unmatched)
    schedules = []
    for ordinal, name in enumerate(sorted(vessels), 1):
        batch = await read(
            "schedule", client.get_coastal_ferry_schedules, ordinal=ordinal,
            schedule_date=day, vessel_name=name,
        )
        # 선박명 검색은 부분 일치할 수 있다. 다른 선박의 행으로 이번 조회를 채우지 않는다.
        matched = [row for row in batch if row.get("vessel_code") in vessels[name]]
        if (any(row.get("schedule_date") != target for row in batch)
                or {row["vessel_code"] for row in matched} != vessels[name]):
            log.warning("KOMSA %s stage=schedule reason=identity vessel_index=%d", dataset, ordinal)
            raise ValueError("여객선 스케줄 식별 정보 불일치")
        schedules.extend(matched)
    attach(rows, schedules, [*keys, "vessel_code", "schedule_date", "departure_time"], "schedule")
    return rows


async def maritime(client, dataset, day, vessel, *, forecast_today=False, check_owner=None, maritime_log=None):
    if dataset == "forecast":
        # 07시 정기 수집은 전날 발표한 당일 운항분, 수동 CLI는 기존 익일 조회다.
        return await forecasts(client, day if forecast_today else day + timedelta(days=1))
    if dataset not in ("specs", "ferry"):
        raise ValueError("지원하지 않는 해양 자료")
    if dataset == "specs" and vessel:
        return await pages(client.get_coastal_ferry_specs, vessel_name=vessel)
    return await _ferry_snapshot(client, day, dataset, check_owner, maritime_log or logging.getLogger(__name__))


async def collect(
    factory, dataset, key=None, vessel=None, incremental=False, *,
    forecast_today=False, check_owner=None, maritime_log=None, parking_log=None,
):
    if vessel is not None and (dataset != "specs" or not vessel.strip()):
        raise ValueError("선박명은 제원 미리보기에만 사용합니다.")
    at = now_utc()
    if dataset not in ("shelters", "parking") and not key:
        raise ValueError("서비스 키 필요")
    if dataset == "shelters":
        from krex import KrexClient

        async with KrexClient() as client:
            items = await shelters(client)
    elif dataset.startswith("parking"):
        from datagokr import DataGoKrClient

        async with DataGoKrClient(
            api_key=key if dataset == "parking-live" else None, timeout=60, max_rps=1
        ) as client:
            if dataset == "parking-live":
                items = await lots(client, True, at, check_owner=check_owner, log=parking_log)
            else:
                items = await lots(client, False, at)
    elif dataset == "ev":
        from app.services.ev_collection import stations

        items = await stations(factory, key, incremental, at)
        if incremental:
            return items
    else:
        from kric import DataGoKrMaritimeClient

        async with DataGoKrMaritimeClient(key) as client:
            items = await maritime(
                client, dataset, at.astimezone(SEOUL_TZ).date(), vessel, forecast_today=forecast_today,
                check_owner=check_owner, maritime_log=maritime_log,
            )
    if vessel is not None:
        return len(items)
    if check_owner is not None:
        check_owner()
    async with factory.begin() as session:
        await publish(session, dataset, items, at)
        # 잠금 대기나 대량 삽입 중 종료된 실행도 commit 전에 되돌린다.
        if check_owner is not None:
            check_owner()
    return len(items)


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("dataset", choices=get_args(Dataset))
    parser.add_argument("--vessel", help="제원 건수만 확인하고 저장하지 않음")
    parser.add_argument("--incremental", action="store_true")
    args = parser.parse_args()
    settings = get_settings()
    engine, factory = create_engine_and_session_factory(settings.database_url, collector=True)
    try:
        print(
            "specs preview" if args.vessel is not None else args.dataset,
            await collect(
                factory, args.dataset, settings.data_go_kr_service_key, args.vessel, args.incremental
            ),
        )
    except Exception as exc:
        raise SystemExit(type(exc).__name__) from None
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
