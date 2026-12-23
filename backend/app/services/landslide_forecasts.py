"""산림청 산사태 예보 발령(15074798) → 아직 발효 중이거나 끝난 지 7일이 안 된 예보.

원본: kor-travel-map `d2e269f3e` `src/kortravelmap/providers/krforest_safety.py`. 원천 식별자는 Map과 같다.

원천은 2006년부터의 발령을 모두 준다. 지난 예보는 여행에 쓸모가 없으므로 끝난 때(모르면 발령한 때)부터 7일만 저장한다(2026-12-23 소유자). 7일이 지난
것은 받을 때 거르고 저장한 것도 지운다. 그래서 저장할 것이 하나도 없는 날이 많고, 그것이 정상이다.

저장한 것이 사라져도 이유를 묻지 않는다. 대신 원천이 이력 전체를 주었는지(`MIN_SOURCE_ROWS`), 표기가 통째로 바뀌지 않았는지(`check_readable`)를
받을 때 확인하고, 아니면 실패로 남긴다. 저장한 것은 그대로다.

**끝난 지 7일이 지난 것이 확실하지 않은 행을 하나라도 못 읽으면** 읽은 예보만 반영하고, 없어 보이는 예보는 지우지 않는다. 못 읽은 행이 바로 그 예보일 수 있다. 저장한 예보는 제
시각과 7일 규칙으로만 빠진다. 실행은 실패로 끝내 사람이 보게 한다. 한 행 때문에 새 예보를 막지는 않는다.

**지금 발효 중인가**는 저장하지 않는다. 저장한 값은 다음 수집까지 낡는다. 원천의 상태(`발령`)만 보고 정할 수도 없다. 2026년 발령 131건은
모두 끝난 지금도 상태가 `발령`이다. 쓰는 쪽이 `ends_at`과 지금 시각을 비교한다. `ends_at`은 원천의 해제 시각이고, 없으면
발령 시각에서 이틀 뒤다(자동 해제된 예보에는 시각이 없다).

좌표가 없다. 원천이 주는 위치는 발령한 시군구 이름뿐이라 짐작한 점을 찍지 않는다.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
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
#: 2026-12-23에 10,563건이다. 이 쪽수를 넘으면 원천이 달라진 것으로 보고 멈춘다.
MAX_PAGES = 50
#: 이력은 늘기만 한다. 이보다 적으면 원천이 일부만 준 것이다. 그대로 믿으면 발효 중인 예보를 지운다.
MIN_SOURCE_ROWS = 10_000
#: 읽지 못한 행의 상한. 넘으면 원천의 표기가 바뀐 것으로 본다. 2026-12-23에 실제 API의 10,563건을 세어 정했다. 이력이 1만 건이 안 되면 그 전에
#: 멈추므로(`MIN_SOURCE_ROWS`) 비율이 아니라 건수로 둔다.
#: 지난 예보. 발령 시각, 종류, 해제 시각을 읽지 못한 것이 하나도 없었다.
MAX_UNREADABLE_PAST = 10
#: 지난 예보 가운데 기관만 빈 것. 156건 있었다. 필드 이름이 바뀌면 모두 빈다.
MAX_NO_INSTITUTION_PAST = 500
#: 지난 것이 확실하지 않은 행. 없었다. 기관이 빈 행이 가장 많던 해에도 한 해에 77건이다. 상한이 없으면 두 시각의 표기가 함께 바뀌었을 때 한 건도
#: 읽지 못하고도 새 자료로 보인다.
MAX_UNREADABLE_RECENT = 100
#: 해제 시각을 읽지 못해도 발령한 지 이만큼 지났으면 지난 예보로 본다.
OLD_AFTER = timedelta(days=365)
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
        raise MissingServiceKeyError(f"{context.source}: DATA_GO_KR_SERVICE_KEY를 쓸 수 없습니다(없거나 저장한 값을 읽지 못함)")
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


def _end_text(row: LandslideForecastIssue) -> str | None:
    return normalize_korean_text(str(row.raw.get("lastFrcstRmvDt") or ""))


def _unread_fields(row: LandslideForecastIssue) -> list[str]:
    """읽지 못한 값의 이름. 해제 시각은 원래 없을 수 있어, 적혀 있는데 읽지 못한 것만 센다."""
    end = _end_text(row)
    return [title for title, unread in (
        ("발령 시각", row.issued_at is None), ("기관", not normalize_korean_text(row.issuing_institution)),
        ("종류", not normalize_korean_text(row.issue_kind_name)), ("해제 시각", bool(end) and parse_datetime(end) is None)) if unread]


def _is_past(row: LandslideForecastIssue, since: datetime) -> bool:
    """다른 값을 읽지 못해도 저장할 예보가 아닌 것이 확실한지. 고를 때와 같이 끝난 때를, 비어 있으면 발령한 때를 본다."""
    end = parse_datetime(row.raw.get("lastFrcstRmvDt"))
    if _end_text(row) and end is None:
        return row.issued_at is not None and row.issued_at < since + KEPT_FOR - OLD_AFTER
    moments = [moment for moment in (row.issued_at, end) if moment is not None]
    return bool(moments) and max(moments) < since


def check_readable(source: str, rows: Sequence[LandslideForecastIssue], since: datetime | None = None) -> dict[str, int]:
    """원천의 표기나 필드 이름이 통째로 바뀌었으면 실패하고 아무것도 바꾸지 않는다.

    최근 행 몇 건을 읽지 못한 것은 여기서 막지 않는다. `select_landslide_forecasts`가 저장분을 지키면서 나머지를 반영한다.
    """
    since = since or now_utc() - KEPT_FOR
    unread = [(_is_past(row, since), fields) for row in rows if (fields := _unread_fields(row))]
    past = [fields for is_past, fields in unread if is_past]
    # 기관만 빈 지난 예보는 원천에 원래 있다. 따로 센다.
    changed = [fields for fields in past if fields != ["기관"]]
    counts = {"unreadable_past": len(changed), "no_institution_past": len(past) - len(changed),
              "unreadable_recent": len(unread) - len(past), "no_end": sum(not _end_text(row) for row in rows)}
    if (counts["unreadable_past"] > MAX_UNREADABLE_PAST or counts["no_institution_past"] > MAX_NO_INSTITUTION_PAST
            or counts["unreadable_recent"] > MAX_UNREADABLE_RECENT):
        raise SourceFileError(f"{source}: 예보 {len(unread)}건을 읽지 못했습니다({_by_field(fields for _is_past, fields in unread)}). "
                              "원천의 표기가 바뀌었는지 봅니다")
    if len(rows) - counts["no_end"] < len(rows) * MIN_ENDED_RATIO:
        raise SourceFileError(f"{source}: {len(rows)}건 가운데 {counts['no_end']}건에 해제 시각이 없습니다. 필드 이름이 바뀌었는지 봅니다")
    return counts


def _by_field(rows: Iterable[Sequence[str]]) -> str:
    counts = Counter(field for fields in rows for field in fields)
    return ", ".join(f"{field} {count}건" for field, count in counts.items())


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
    unread = [fields for row in received.rows if (fields := _unread_fields(row)) and not _is_past(row, received.since)]
    over: set[str] = set()
    guessed: set[str] = set()

    def rank(record: SourceFeatureRecord) -> Sequence[Any]:
        return not record.attributes["is_end_assumed"], record.attributes["ends_at"], record.raw_payload_hash

    for row in received.rows:
        issued = row.issued_at
        institution, kind = normalize_korean_text(row.issuing_institution), normalize_korean_text(row.issue_kind_name)
        if issued is None:
            excluded["no_issued_at"] += 1
        elif max(issued, parse_datetime(row.raw.get("lastFrcstRmvDt")) or issued) < received.since:
            excluded["ended_long_ago"] += 1
            if institution and kind and not _unread_fields(row):
                over.add(_forecast(row, issued, institution, kind).source_entity_id)
        elif institution is None:
            excluded["no_institution"] += 1
        elif kind is None:
            excluded["no_kind"] += 1
        else:
            record = _forecast(row, issued, institution, kind)
            if _unread_fields(row):
                guessed.add(record.source_entity_id)
            if (previous := records.get(record.source_entity_id)) is not None:
                excluded["duplicate_key"] += 1
                # 순서와 관계없이 해제 시각이 있고 더 늦은 행이 남는다.
                record = max(previous, record, key=rank)
            records[record.source_entity_id] = record

    def still_kept(key: str, stored: Mapping[str, Any]) -> bool:
        """원천이 끝났다고 한 예보와 저장한 시각으로 7일이 지난 예보만 지운다."""
        issued, ends = (datetime.fromisoformat(stored[name]) for name in ("issued_at", "ends_at"))
        return key not in over and (issued if stored["is_end_assumed"] else max(issued, ends)) >= received.since

    return Selection(
        tuple(records.values()), len(received.rows), dict(excluded), explains_absent=lambda _key, _present: True,
        unread=f"최근 것일 수 있는 예보 {len(unread)}건을 읽지 못했습니다({_by_field(unread)}). 읽은 예보는 반영했고, 저장한 예보는 지우지 않았습니다" if unread else None,
        keeps_absent=still_kept,
        # 해제 시각만 읽지 못한 예보다. 저장한 해제 시각이 있으면 짐작한 값으로 덮지 않는다. 처음 보는 예보면 48시간으로 보고 싣는다.
        guessed=frozenset(key for key in guessed if records[key].attributes["is_end_assumed"]))
