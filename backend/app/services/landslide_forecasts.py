"""산림청 산사태 예보 발령(15074798) → 아직 발효 중이거나 끝난 지 7일이 안 된 예보.

원본: kor-travel-map `d2e269f3e` `src/kortravelmap/providers/krforest_safety.py`. 원천 식별자는 Map과 같다.

원천은 2006년부터의 발령을 모두 준다. 지난 예보는 여행에 쓸모가 없으므로 끝난 때(모르면 발령한 때)부터 7일만 저장한다(2026-12-23 소유자). 7일이 지난
것은 받을 때 거르고 저장한 것도 지운다. 그래서 저장할 것이 하나도 없는 날이 많고, 그것이 정상이다.

저장한 것이 사라져도 이유를 묻지 않는다. 대신 원천이 이력 전체를 주었는지(`MIN_SOURCE_ROWS`), 그 값을 읽을 수 있는지(`check_readable`)를 받을 때
확인하고, 아니면 실패로 남긴다. 저장한 것은 그대로다.

**지금 발효 중인가**는 저장하지 않는다. 저장한 값은 다음 수집까지 낡는다. 원천의 상태(`발령`)만 보고 정할 수도 없다. 2026년 발령 131건은
모두 끝난 지금도 상태가 `발령`이다. 쓰는 쪽이 `ends_at`과 지금 시각을 비교한다. `ends_at`은 원천의 해제 시각이고, 없으면
발령 시각에서 이틀 뒤다(자동 해제된 예보에는 시각이 없다).

좌표가 없다. 원천이 주는 위치는 발령한 시군구 이름뿐이라 짐작한 점을 찍지 않는다.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import httpx
from krforest import ForestClient, ForestNoDataError
from krforest.models import LandslideForecastIssue
from krforest.parser import parse_datetime

from app.core.time_utils import now_utc
from app.services.collection_failures import MissingServiceKeyError, SourceFileError
from app.services.provider_files import sido_of
from app.services.provider_transport import ProviderTransport
from app.services.source_feature_identity import make_payload_hash, normalize_korean_text
from app.services.source_feature_types import FetchContext, Fetched, SelectContext, Selection, SourceFeatureRecord

PAGE_SIZE = 1000
#: 2026년 12월에 약 10,600건이다. 이 쪽수를 넘으면 원천이 달라진 것으로 보고 멈춘다.
MAX_PAGES = 50
#: 이력은 늘기만 한다. 이보다 적으면 원천이 일부만 준 것이다. 그대로 믿으면 발효 중인 예보를 지운다.
MIN_SOURCE_ROWS = 10_000
#: 발령 시각, 기관, 종류 가운데 하나라도 읽지 못한 행의 상한. 저장된 이력 10,372건에는 하나도 없다(2026-12-23). 넘으면 원천의 표기가 바뀐 것이다.
MAX_UNREADABLE_RATIO = 0.001
#: 해제 시각이 있는 행의 하한. 같은 이력에서는 78%다. 필드 이름이 바뀌면 0%가 된다.
MIN_ENDED_RATIO = 0.5
KEPT_FOR = timedelta(days=7)
#: 해제 시각이 없는 예보를 끝난 것으로 보는 시간. 해제 시각이 있는 예보의 97%가 이 안에 끝났다.
ASSUMED_DURATION = timedelta(hours=48)


@dataclass(frozen=True, slots=True)
class ForecastRows:
    rows: tuple[LandslideForecastIssue, ...]
    #: 이보다 먼저 끝난 예보는 저장하지 않는다. 끝난 때를 모르면 발령한 때로 본다.
    since: datetime


async def fetch_landslide_forecasts(context: FetchContext, *, transport: httpx.AsyncBaseTransport | None = None) -> Fetched:
    key = context.settings.data_go_kr_service_key
    if not key:
        raise MissingServiceKeyError(f"{context.source}: DATA_GO_KR_SERVICE_KEY가 없습니다")
    borrowed = ProviderTransport(transport)
    client = ForestClient(api_key=key, http_transport=borrowed)
    rows: list[LandslideForecastIssue] = []
    try:
        for number in range(1, MAX_PAGES + 1):
            async def load(number: int = number) -> Any:
                return await client.safety.landslide_forecast_issues(page_no=number, num_of_rows=PAGE_SIZE)

            try:
                page = await context.retry(load)
            except ForestNoDataError as exc:
                raise SourceFileError(f"{context.source}: {number}쪽에 자료가 없습니다") from exc
            rows.extend(page.items)
            if len(rows) >= page.total_count:
                break
    finally:
        await client.aclose()
        await borrowed.aclose()
    # 중간에 빈 쪽이 오면 라이브러리가 실패로 알린다. 받는 사이 새 예보가 나와 겹친 행은 고를 때 뺀다.
    if len(rows) < page.total_count:
        raise SourceFileError(f"{context.source}: {page.total_count}건 가운데 {len(rows)}건만 받았습니다")
    if page.total_count < MIN_SOURCE_ROWS:
        raise SourceFileError(f"{context.source}: 이력이 {page.total_count}건뿐입니다({MIN_SOURCE_ROWS}건 이상이어야 합니다)")
    return Fetched(ForecastRows(tuple(rows), now_utc() - KEPT_FOR), {
        "pages": number, "source_rows": page.total_count, **check_readable(context.source, rows)})


def check_readable(source: str, rows: Sequence[LandslideForecastIssue]) -> dict[str, int]:
    """원천의 표기나 필드 이름이 바뀌었으면 실패한다. 읽지 못한 행을 지난 예보로 보고 저장분을 지우지 않게 한다.

    해제 시각이 원래 없는 행(`no_end`)과 있는데 읽지 못한 행(`unreadable_end`)을 나눠 센다.
    """
    ends = [normalize_korean_text(str(row.raw.get("lastFrcstRmvDt") or "")) for row in rows]
    counts = {
        "unreadable": sum(row.issued_at is None or not normalize_korean_text(row.issuing_institution)
                          or not normalize_korean_text(row.issue_kind_name) for row in rows),
        "no_end": sum(not end for end in ends), "unreadable_end": sum(bool(end) and parse_datetime(end) is None for end in ends)}
    for name, title in (("unreadable", "발령 시각, 기관, 종류"), ("unreadable_end", "해제 시각")):
        if counts[name] > len(rows) * MAX_UNREADABLE_RATIO:
            raise SourceFileError(f"{source}: {len(rows)}건 가운데 {counts[name]}건의 {title}을 읽지 못했습니다. 원천의 표기가 바뀌었는지 봅니다")
    if len(rows) - counts["no_end"] < len(rows) * MIN_ENDED_RATIO:
        raise SourceFileError(f"{source}: {len(rows)}건 가운데 {counts['no_end']}건에 해제 시각이 없습니다. 필드 이름이 바뀌었는지 봅니다")
    return counts


def _forecast(row: LandslideForecastIssue, issued: datetime, institution: str, kind: str) -> SourceFeatureRecord:
    ended = parse_datetime(row.raw.get("lastFrcstRmvDt"))
    analyzed = parse_datetime(row.raw.get("prctnInfoAnlssDt"))
    code = normalize_korean_text(row.issue_kind_code) or kind
    return SourceFeatureRecord(
        source_entity_id=f"{code}::{institution}::{issued.isoformat()}", name=f"{institution} 산사태 {kind}",
        region_name=sido_of(institution),
        attributes={
            "forecast_kind": kind, "issuing_institution": institution, "source_status": normalize_korean_text(row.status),
            "issued_at": issued.isoformat(), "ends_at": (ended or issued + ASSUMED_DURATION).isoformat(),
            "is_end_assumed": ended is None, "analyzed_at": analyzed.isoformat() if analyzed else None,
        },
        raw=dict(row.raw), raw_payload_hash=make_payload_hash(row.raw))


def select_landslide_forecasts(received: ForecastRows, _context: SelectContext | None = None) -> Selection:
    excluded: Counter[str] = Counter(no_issued_at=0, ended_long_ago=0, no_institution=0, no_kind=0, duplicate_key=0)
    records: dict[str, SourceFeatureRecord] = {}

    def rank(record: SourceFeatureRecord) -> Sequence[Any]:
        return not record.attributes["is_end_assumed"], record.attributes["ends_at"], record.raw_payload_hash

    for row in received.rows:
        issued = row.issued_at
        institution, kind = normalize_korean_text(row.issuing_institution), normalize_korean_text(row.issue_kind_name)
        if issued is None:
            excluded["no_issued_at"] += 1
        elif max(issued, parse_datetime(row.raw.get("lastFrcstRmvDt")) or issued) < received.since:
            excluded["ended_long_ago"] += 1
        elif institution is None:
            excluded["no_institution"] += 1
        elif kind is None:
            excluded["no_kind"] += 1
        else:
            record = _forecast(row, issued, institution, kind)
            if (previous := records.get(record.source_entity_id)) is not None:
                excluded["duplicate_key"] += 1
                # 순서와 관계없이 해제 시각이 있고 더 늦은 행이 남는다.
                record = max(previous, record, key=rank)
            records[record.source_entity_id] = record

    return Selection(tuple(records.values()), len(received.rows), dict(excluded), explains_absent=lambda _key, _present: True)
