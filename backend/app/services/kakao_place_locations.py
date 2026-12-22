"""카카오 키워드 검색으로 VWorld에서 놓친 항구·버스 터미널 위치를 보강한다.

HTTP 호출·응답 파싱은 `python-places-api`(`placesapi.KakaoLocalClient`)가 맡는다. 원천 형식이 바뀌면
(`documents`·`meta` 키가 모든 행에서 사라짐) 라이브러리가 `PlacesApiSchemaDriftError`를 내고, 이 수집기는
다른 호출 실패처럼 실패 영수증으로 남긴다(조용히 `incomplete`로 넘어가지 않는다).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import Mapping
from contextlib import asynccontextmanager
from datetime import UTC, timedelta
from typing import Any

import httpx
from placesapi import (
    KakaoLocalClient,
    PlacesApiAuthError,
    PlacesApiError,
    PlacesApiRateLimitError,
    PlacesApiSchemaDriftError,
)
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.place_targets import iter_missing_place_targets, matching_place_names, missing_place_count
from app.core.config import Settings
from app.core.time_utils import now_utc
from app.models import BusTerminalReference, CollectionRun, FerryPort, RawApiResponse
from app.services.schema_drift import (
    SOURCE_WIDE_DRIFT_PREFIX, is_source_wide_drift_record, provider_secrets, run_error_message,
)
from app.services.place_locations import (
    FAILED_TARGET_BACKOFF_SLACK, FAILED_TARGET_HISTORY, MAX_CONSECUTIVE_PROVIDER_FAILURES, _province,
    failed_target_backoff,
)


SOURCE = "kakao_place"
#: 키 전체의 문제(인증·한도)로 남은 실패. 대상별 지수 대기에 세지 않는다(VWorld `KEY_WIDE_FAILURES`와 같은 뜻).
KEY_WIDE_STATUS_CODES = frozenset({401, 403, 429})


async def _failed_target_wait(session: AsyncSession, endpoint: str) -> timedelta:
    """실패 영수증 뒤 재호출 간격. 연속 실패 n번째 뒤 2^(n-1)일(최대 30일) — VWorld(`failed_target_backoff`)와 같다.

    예전에는 1일 고정이라, 결정적으로 실패하는 대상 하나가 매일 호출 1회를 만들었다. 호출 전량 실패를 run 실패로
    올린 뒤(2026-11-24)에는 그 대상 하나가 매일 job FAILURE가 되므로 VWorld처럼 간격을 늘린다.
    """
    recent = (await session.execute(select(
        RawApiResponse.parse_status, RawApiResponse.status_code, RawApiResponse.parse_error,
    ).where(
        RawApiResponse.source == SOURCE, RawApiResponse.endpoint == endpoint,
    ).order_by(RawApiResponse.received_at.desc(), RawApiResponse.id.desc()).limit(2 * FAILED_TARGET_HISTORY))).all()
    streak = 0
    for status, code, error in recent:
        if status == "failed" and (code in KEY_WIDE_STATUS_CODES or is_source_wide_drift_record(error)):
            continue  # 키·원천 전체 문제(인증·한도·형식 변경)는 대상별 연속 실패로 세지도 끊지도 않는다.
        if status != "failed":
            break
        streak += 1
    return failed_target_backoff(streak) - FAILED_TARGET_BACKOFF_SLACK
TRIGGER = "dagster_kakao_place_locations"


def choose_kakao_location(items: list[Mapping[str, Any]], *, query: str, kind: str,
                          city_name: str | None = None, service_type: str | None = None) -> dict[str, Any] | None:
    """이름·시설 종류·시도가 일치하는 고유 시설점만 선택한다."""
    if not query or "_" in query:
        return None
    matches: dict[tuple[float, float], dict[str, Any]] = {}
    for item in items:
        title = str(item.get("place_name") or "").strip()
        category = str(item.get("category_name") or "")
        if title != query:
            continue
        if kind == "port":
            if "항구,포구" not in category:
                continue
        elif "고속,시외버스터미널" not in category:
            continue
        if kind == "bus" and ((service_type == "express" and "시외" in title) or
                              (service_type == "intercity" and "고속" in title)):
            continue
        address = str(item.get("address_name") or "")
        if kind == "bus" and _province(city_name or "") and _province(city_name or "") != _province(address):
            continue
        try:
            lon, lat = float(item["x"]), float(item["y"])
        except (KeyError, TypeError, ValueError):
            continue
        if not (124 <= lon <= 132 and 32 <= lat <= 39.5):
            continue
        matches[(lon, lat)] = {"title": title, "category": category, "address": address,
                               "longitude": lon, "latitude": lat, "provider_id": str(item.get("id") or "")}
    return next(iter(matches.values())) if len(matches) == 1 else None


class KakaoPlaceCollectionService:
    """단일 순차 배치와 DB 영수증으로 카카오 앱 키의 호출량을 제한한다."""

    def __init__(self, settings: Settings, *, client_factory: Any = httpx.AsyncClient) -> None:
        # client_factory는 httpx.AsyncClient(또는 하위 클래스)를 만든다. 키 헤더는 KakaoLocalClient가 붙인다.
        self.settings = settings
        self.client_factory = client_factory

    async def collect(self, session: AsyncSession) -> dict[str, Any]:
        if not self.settings.kakao_place_collection_enabled or not self.settings.kakao_rest_api_key:
            return {"status": "skipped", "reason": "Kakao place collection or REST API key is disabled"}
        async with self._lease(session) as acquired:
            if not acquired:
                return {"status": "skipped", "reason": "another Kakao place collection is active"}
            return await self._collect_unlocked(session)

    @asynccontextmanager
    async def _lease(self, session: AsyncSession):
        engine = session.bind
        if engine is None or engine.dialect.name != "postgresql":
            yield True
            return
        async with engine.connect() as connection:
            acquired = bool(await connection.scalar(text(
                "SELECT pg_try_advisory_lock(hashtext('kor_travel_forest:kakao_place_collection'))"
            )))
            await connection.commit()
            try:
                yield acquired
            finally:
                if acquired:
                    released = bool(await connection.scalar(text(
                        "SELECT pg_advisory_unlock(hashtext('kor_travel_forest:kakao_place_collection'))"
                    )))
                    await connection.commit()
                    if not released:
                        raise RuntimeError("Kakao place collection advisory lock was not released")

    async def _collect_unlocked(self, session: AsyncSession) -> dict[str, Any]:
        run = CollectionRun(started_at=now_utc(), status="running", trigger=TRIGGER)
        session.add(run)
        await session.commit()
        summary = {"provider_calls": 0, "bus_locations": 0, "port_locations": 0,
                   "unmatched": 0, "incomplete": 0, "deferred": 0, "provider_failed": 0, "provider_blocked": 0,
                   "backoff_skipped": 0}
        consecutive_failures = 0
        try:
            key_fingerprint = hashlib.sha256(self.settings.kakao_rest_api_key.encode()).hexdigest()
            budget_time = now_utc()
            day_calls = int(await session.scalar(select(func.count()).select_from(RawApiResponse).where(
                RawApiResponse.source == SOURCE,
                RawApiResponse.received_at >= budget_time - timedelta(days=1),
            )) or 0)
            month_calls = int(await session.scalar(select(func.count()).select_from(RawApiResponse).where(
                RawApiResponse.source == SOURCE,
                RawApiResponse.received_at >= budget_time - timedelta(days=31),
            )) or 0)
            # 429는 키 전체의 한도 응답이다. 재실행이 다른 장소를 다시 호출하지
            # 않도록 24시간 유예한다. 401/403은 키 교체 직후 재검증할 수 있어야 한다.
            recent_quota_error = await session.scalar(select(RawApiResponse.id).where(
                RawApiResponse.source == SOURCE,
                RawApiResponse.status_code == 429,
                RawApiResponse.received_at >= budget_time - timedelta(days=1),
                RawApiResponse.request_params_json["key_fingerprint"].as_string() == key_fingerprint,
            ).limit(1))
            target_count = await missing_place_count(session)
            if target_count and recent_quota_error is not None:
                summary["deferred"] = target_count
                run.status = "partial_success"
                run.finished_at = now_utc()
                await session.commit()
                return {"status": run.status, "run_id": run.id, **summary}
            async with self.client_factory(timeout=self.settings.api_timeout_seconds) as http_client:
                # 재시도 없음(max_retries=0, 라이브러리 기본): 호출 1회 = 영수증 1장 = 예산 1회를 지킨다.
                client = KakaoLocalClient(self.settings.kakao_rest_api_key, http_client=http_client)
                async for kind, row in iter_missing_place_targets(session):
                    await session.refresh(row)
                    if row.latitude is not None or row.location_source == "admin_manual":
                        continue
                    if kind == "bus":
                        if await matching_place_names(session, kind, row) != 1:
                            continue
                        name = row.terminal_name.strip()
                        suffix = "고속버스터미널" if row.service_type == "express" else "시외버스터미널"
                        query = name if "터미널" in name else name + suffix
                        endpoint = f"kakao:bus:{row.service_type}:{row.terminal_id}"
                    else:
                        if await matching_place_names(session, kind, row) != 1:
                            continue
                        name = row.port_name.strip()
                        query = name if name.endswith("항") else name + "항"
                        endpoint = f"kakao:port:{row.port_id}"
                    if not name or "_" in name:
                        continue
                    now = now_utc()
                    previous = await session.scalar(select(RawApiResponse).where(
                        RawApiResponse.source == SOURCE, RawApiResponse.endpoint == endpoint,
                    ).order_by(RawApiResponse.received_at.desc(), RawApiResponse.id.desc()).limit(1))
                    if previous is not None:
                        received = previous.received_at.replace(tzinfo=UTC) if previous.received_at.tzinfo is None else previous.received_at
                        params = previous.request_params_json or {}
                        # 인증 실패·원천 형식 변경 영수증은 대상 탓이 아니라 다음 실행에서 바로 다시 확인한다
                        # (형식 변경은 실행마다 첫 호출 1회에서 멈추므로 호출이 불어나지 않는다).
                        if (previous.status_code not in (401, 403) and
                                not is_source_wide_drift_record(previous.parse_error) and
                                not (previous.status_code == 429 and
                                     params.get("key_fingerprint") != key_fingerprint) and
                                params.get("query") == query and params.get("name") == name and
                                params.get("city_name") == (row.city_name if kind == "bus" else None)):
                            if previous.parse_status == "success":
                                wait = timedelta(days=30)
                            elif previous.parse_status == "failed" and previous.status_code not in KEY_WIDE_STATUS_CODES:
                                wait = await _failed_target_wait(session, endpoint)
                            else:
                                wait = timedelta(days=1)
                            if now - received < wait:
                                if previous.parse_status == "failed":
                                    summary["backoff_skipped"] += 1  # 실패 대상 대기로 이번에 부르지 않음
                                continue
                    # session-level lease가 같은 collector의 동시 실행을 배제한다.
                    if (day_calls >= self.settings.kakao_place_max_calls_per_day or
                            month_calls >= self.settings.kakao_place_max_calls_per_month):
                        summary["deferred"] += 1
                        await session.commit()
                        break
                    receipt = RawApiResponse(collection_run_id=run.id, source=SOURCE, endpoint=endpoint,
                        request_params_json={"query": query, "name": name,
                            "city_name": row.city_name if kind == "bus" else None,
                            "key_fingerprint": key_fingerprint, "page": 1}, status_code=0,
                        body_text="null", received_at=now, parse_status="pending", parse_error=None)
                    session.add(receipt)
                    await session.commit()
                    summary["provider_calls"] += 1
                    day_calls += 1
                    month_calls += 1
                    try:
                        page = await client.search_keyword(query, page=1, size=15)
                        items = [document.raw for document in page.documents]
                        total = page.meta.total_count
                        incomplete = page.meta.is_end is not True or total is None or total != len(items)
                        selected = None if incomplete else choose_kakao_location(
                            items, query=query, kind=kind, city_name=row.city_name if kind == "bus" else None,
                            service_type=row.service_type if kind == "bus" else None,
                        )
                        receipt.status_code = 200  # 라이브러리는 2xx만 결과로 돌려준다.
                        receipt.parse_status = "incomplete" if incomplete else "success"
                        receipt.body_text = json.dumps({"selected": selected, "returned": len(items),
                            "total": total}, ensure_ascii=False)
                        if incomplete:
                            summary["incomplete"] += 1
                        elif selected is None:
                            summary["unmatched"] += 1
                        else:
                            await session.refresh(row, with_for_update=True)
                            if row.latitude is None and row.location_source != "admin_manual":
                                row.latitude, row.longitude = selected["latitude"], selected["longitude"]
                                row.location_source = SOURCE
                                row.raw_item_json = {**(row.raw_item_json or {}), "_kakao_place": selected}
                                summary["bus_locations" if kind == "bus" else "port_locations"] += 1
                        await session.commit()
                    except Exception as exc:
                        await session.rollback()
                        stored = await session.get(RawApiResponse, receipt.id)
                        assert stored is not None
                        stored.parse_status = "failed"
                        stored.parse_error = type(exc).__name__
                        if isinstance(exc, PlacesApiSchemaDriftError):
                            # 카카오 형식 변경 판정은 한 응답의 **모든 문서**에서 키가 사라진 것이라 대상 하나가 아니라
                            # 원천 전체의 문제다(VWorld는 대상 응답이 특이할 수 있어 2곳을 보지만, 여기선 첫 판정으로 충분).
                            # #329 규칙대로 원천 전체 drift 표지로 남겨 대상별 대기에서 빼고, 실행을 바로 실패시킨다
                            # (영수증 1장, collection_runs.error_message에 사라진 필드).
                            stored.parse_error = SOURCE_WIDE_DRIFT_PREFIX + run_error_message(
                                exc, secrets=provider_secrets(self.settings))
                            await session.commit()
                            raise
                        status_code = exc.http_status if isinstance(exc, PlacesApiError) else None
                        if isinstance(exc, PlacesApiRateLimitError):
                            # 의도한 매핑: 카카오는 한도 초과를 HTTP 400 본문 코드 -10으로도 준다. 영수증 status_code는
                            # "이 키가 한도에 걸렸다"는 뜻으로 쓰이므로(24시간 냉각·키 전체 문제 판정) 한도 오류는 실제
                            # HTTP 상태와 무관하게 429로 남긴다. 원래 상태는 body_text에 남긴다.
                            stored.body_text = json.dumps({"http_status": status_code, "code": exc.code})
                            status_code = 429
                        if status_code is not None:
                            stored.status_code = status_code
                        await session.commit()
                        summary["deferred"] += 1
                        summary["provider_failed"] += 1
                        consecutive_failures += 1
                        # 인증·한도(401/403/429)는 키 전체의 문제라 바로 멈춘다. 그 밖은 다음 대상으로 넘어가되
                        # 연속 실패가 이어지면 제공기관 장애로 보고 멈춘다(VWorld와 같은 규칙).
                        if (status_code in KEY_WIDE_STATUS_CODES or isinstance(exc, PlacesApiAuthError)
                                or consecutive_failures >= MAX_CONSECUTIVE_PROVIDER_FAILURES):
                            summary["provider_blocked"] = 1
                            break
                        await asyncio.sleep(2)
                        continue
                    consecutive_failures = 0
                    await asyncio.sleep(self.settings.kakao_place_request_interval_seconds)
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
                # 형식 변경은 사라진 필드까지, 그 밖은 예외 이름만(키 가림) — #329 `run_error_message` 규칙.
                stored.error_message = run_error_message(exc, secrets=provider_secrets(self.settings))
                await session.commit()
            raise
