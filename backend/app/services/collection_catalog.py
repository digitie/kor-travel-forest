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
_AFTER_TRAILS = "월 1회만 받는다(소유자 결정). 숲길과 등산로를 받은 뒤여야 붙일 곳을 찾는다."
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
    "knps_trail_controls": _About(
        "국립공원 탐방로의 지난 통제 이력, 공지, 계획. 지금의 통제 여부가 아니다",
        reason="통제는 산불 기간과 날씨에 따라 바뀐다. 날마다 받아 한 번 실패해도 다음 날 메운다.", apply_url="https://www.data.go.kr/data/15179686/openapi.do"),
    "knps_visit_courses": _About("국립공원 탐방코스의 난이도, 거리, 걸리는 시간", apply_url="https://www.data.go.kr/data/15179682/openapi.do"),
    "knps_trail_sections": _About("국립공원 탐방로 구간의 길이와 폭", apply_url="https://www.data.go.kr/data/15179646/openapi.do"),
    "knps_camp_shelters": _About("국립공원 야영장과 대피소의 수용 규모", apply_url="https://www.data.go.kr/data/15179676/openapi.do"),
    "knps_visitor_offices": _About("국립공원 탐방안내소와 탐방지원센터의 주소와 사무소", apply_url="https://www.data.go.kr/data/15179680/openapi.do"),
    "knps_park_overviews": _About("국립공원의 지정일, 면적, 탐방객 수, 시설 수", apply_url="https://www.data.go.kr/data/15179630/openapi.do"),
    "knps_reservation_units": _About("국립공원 야영장의 자리 유형, 요금, 이용 조건. 빈자리는 없다", "연간"),
    "knps_scenic_resources": _About("국립공원의 봉우리, 폭포, 기암 같은 명소", terms="공공누리 제1유형. 출처를 적는다"),
    "knps_viewpoints": _About("국립공원 조망점의 위치와 방향", _ONCE),
    "krforest_recreation_details": _About("국립자연휴양림의 소개, 객실과 야영데크, 예약 정책", "연간"),
    "krforest_arboretum_details": _About("수목원의 요금, 쉬는 날, 계절별 식물(2022년)"),
    "krforest_healing_forests": _About("치유의숲의 주소, 전화번호, 참여 방법(2022년)"),
    "krforest_barrier_free_trails": _About("휠체어와 유모차로 갈 수 있는 숲길의 선"),
    "krforest_gardens": _About("국가·지방·민간 정원의 주소, 운영시간, 요금"),
    "krforest_kid_forests": _About("유아숲체험원의 주소, 운영 기간, 참여 방법", "연간"),
    "krforest_renowned_forests": _About("산림청이 고른 국유림 명품숲의 주소와 수종", "연간"),
    "krforest_ecotour_places": _About("생태관광지의 위치", _ONCE),
    "krforest_top_mountains": _About("100대 명산의 소개, 고른 이유, 산행 정보", reason=_AFTER_TRAILS),
    "krforest_trail_grades": _About("국가숲길 노선의 경사, 폭, 이용등급(2022년)", reason=_AFTER_TRAILS),
    "krforest_mountain_infos": _About("산의 높이, 소재지, 소개, 교통편", "실시간(포털 표시)", reason=_AFTER_TRAILS,
                                      apply_url="https://www.data.go.kr/data/15158978/openapi.do"),
    "krforest_dulle_sections": _About("지리산둘레길 구간의 소개와 걸리는 시간. 실제 응답 미확인(첫 수집 때 형식을 확인한다)", "실시간(포털 표시)", reason=_AFTER_TRAILS,
                                      apply_url="https://www.data.go.kr/data/15158968/openapi.do"),
    "krmount_trail_facilities": _About("숲길의 화장실, 쉼터, 샘터, 들머리, 안내판", "실시간(포털 표시)", reason=(
        "월 1회만 받는다(소유자 결정). 원천이 06:22쯤 자료를 새로 만들어 그 뒤에 시작한다. 한 번에 한 시간만 받고 나머지는 6시간 뒤 이어 받는다."),
                                       apply_url="https://www.data.go.kr/data/15125108/openapi.do"),
    "krmount_peaks": _About("100대 명산 봉우리의 위치", "실시간(포털 표시)", reason=_AFTER_TRAILS,
                            apply_url="https://www.data.go.kr/data/15097953/openapi.do"),
}


def schedule_name(dataset: SourceDataset) -> str:
    return f"{dataset.job_name}_schedule"


def _spec(dataset: SourceDataset) -> CollectionSpec:
    about, fixed = _ABOUT[dataset.key], dataset.busy_interval is not None
    return CollectionSpec(
        schedule=schedule_name(dataset), label=dataset.title, kind="forecast" if fixed else "place",
        provides=about.provides, source=dataset.attribution, source_update=about.source_update, terms=about.terms,
        quota=Quota(daily_limit=TO_CONFIRM if dataset.needs_service_key else NOT_REQUIRED),
        apply_url=about.apply_url, docs_url=dataset.source_url,
        recommended=Recommendation(cron=dataset.cron, reason=about.reason, decided_by_owner=fixed),
        # 월 1회나 하루 1회라는 간격은 바꾸지 않는다. 날짜와 시각만 바꾼다.
        edit=EditRule() if fixed else EditRule(editable=frozenset({"time", "switch"})),
    )


CATALOG = CollectionCatalog(
    specs=tuple(_spec(dataset) for dataset in DATASETS.values()),
    schedules={schedule_name(dataset): dataset.cron for dataset in DATASETS.values()},
    to_confirm=frozenset({
        *((schedule_name(DATASETS[key]), "source_update") for key in (
            "krforest_arboretums", "krmount_courses", "krmount_points", "krforest_mountain_trails", "krforest_dulle_trails",
            "knps_trail_controls", "knps_visit_courses", "knps_trail_sections", "knps_camp_shelters",
            "knps_visitor_offices", "knps_park_overviews", "knps_scenic_resources", "krforest_arboretum_details",
            "krforest_healing_forests", "krforest_barrier_free_trails", "krforest_gardens", "krforest_top_mountains",
            "krforest_trail_grades")),
        *((schedule_name(DATASETS[key]), "terms") for key in ("krforest_mountain_trails", "krforest_dulle_trails")),
        *((schedule_name(dataset), "quota") for dataset in DATASETS.values() if dataset.needs_service_key),
    }),
)
