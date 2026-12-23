"""수집 화면의 수집 설명. 이름, 출처, cron은 `DATASETS`에서 가져오고 여기에는 나머지만 적는다.

빠진 일정과 빈 칸은 `tests/test_ops_collections.py`가 막는다.
이용 조건의 근거는 docs/architecture/forest-sources.md의 "이용 조건"이다.
"""

from __future__ import annotations

from dataclasses import dataclass

from kortravelcommon.collection_spec import (
    NOT_REQUIRED, TO_CONFIRM, CollectionCatalog, CollectionSpec, EditRule, Marker, Quota, Recommendation,
)

from app.services.source_features import DATASETS
from app.services.source_feature_types import SourceDataset

#: 공공데이터포털이 파일마다 적는 갱신 주기.
_ONCE = "수시(1회성)"
_FREE = "이용허락범위 제한 없음"
_MONTHLY = "월 1회만 받는다(소유자 결정). 다른 수집과 겹치지 않는 시각이다."


@dataclass(frozen=True, slots=True)
class _About:
    provides: str
    source_update: str | Marker = TO_CONFIRM
    terms: str | Marker = _FREE
    apply_url: str | Marker = NOT_REQUIRED
    reason: str = _MONTHLY


_ABOUT = {
    "krforest_recreation_forests": _About(
        "휴양림의 위치, 주소, 전화번호, 누리집", "반기", "이용허락범위 표시 없음. 출처를 적고 공개한다"),
    "krforest_arboretums": _About("수목원과 휴양림의 위치, 주소, 전화번호"),
    "krforest_welfare": _About("산림복지시설의 위치, 주소, 전화번호", _ONCE),
    "krmount_courses": _About("100대 명산과 숲길 코스의 선", terms="이용허락범위 제한 없음. 두 종주길은 확인 전이다"),
    "krmount_points": _About("숲길 주변의 전망, 편의, 안내 지점", apply_url="https://www.data.go.kr/data/15097947/openapi.do"),
    "knps_visitor_centers": _About("탐방안내소의 위치와 주소", _ONCE),
    "knps_shelters": _About("대피소의 위치와 주소", _ONCE),
    "knps_campgrounds": _About("야영장의 위치와 주소", _ONCE),
    "knps_restrooms": _About("화장실의 위치와 주소", _ONCE),
    "knps_geosites": _About("지질명소의 위치와 설명", _ONCE),
    "knps_trails": _About("국립공원 탐방로의 선", _ONCE),
    "knps_protected_areas": _About("국립공원과 보호지역의 경계", _ONCE),
    "krforest_mountain_trails": _About(
        "산림청 등산로의 선", terms=TO_CONFIRM,
        reason="월 1회만 받는다(소유자 결정). 숲길 코스와 국립공원 탐방로를 받은 뒤여야 같은 길을 가려낸다."),
    "krforest_dulle_trails": _About("지리산 둘레길 구간의 선", terms=TO_CONFIRM),
    "krforest_landslide_forecast_issues": _About(
        "산사태 주의보와 경보. 끝난 지 7일까지 둔다", "실시간(포털 표시)",
        apply_url="https://www.data.go.kr/data/15074798/openapi.do",
        reason="산사태가 잦은 5~10월에는 한 시간, 나머지 달에는 네 시간마다 받는다."),
}


def schedule_name(dataset: SourceDataset) -> str:
    return f"{dataset.job_name}_schedule"


def _spec(dataset: SourceDataset) -> CollectionSpec:
    about, monthly = _ABOUT[dataset.key], dataset.busy_interval is None
    return CollectionSpec(
        schedule=schedule_name(dataset), label=dataset.title, kind="place" if monthly else "forecast",
        provides=about.provides, source=dataset.attribution, source_update=about.source_update, terms=about.terms,
        quota=Quota(daily_limit=TO_CONFIRM if dataset.needs_service_key else NOT_REQUIRED),
        apply_url=about.apply_url, docs_url=dataset.source_url,
        recommended=Recommendation(cron=dataset.cron, reason=about.reason, decided_by_owner=not monthly),
        # 월 1회라는 간격은 소유자가 정했다. 날짜와 시각만 바꾼다.
        edit=EditRule(editable=frozenset({"time", "switch"})) if monthly else EditRule(),
    )


CATALOG = CollectionCatalog(
    specs=tuple(_spec(dataset) for dataset in DATASETS.values()),
    schedules={schedule_name(dataset): dataset.cron for dataset in DATASETS.values()},
    to_confirm=frozenset({
        *((schedule_name(DATASETS[key]), "source_update") for key in (
            "krforest_arboretums", "krmount_courses", "krmount_points", "krforest_mountain_trails", "krforest_dulle_trails")),
        *((schedule_name(DATASETS[key]), "terms") for key in ("krforest_mountain_trails", "krforest_dulle_trails")),
        *((schedule_name(DATASETS[key]), "quota") for key in ("krmount_points", "krforest_landslide_forecast_issues")),
    }),
)
