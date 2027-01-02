"""숲·산 원천 수집의 공통 흐름: 전체 집합을 받고, 확인하고, 한 transaction으로 바꾼다.

데이터셋을 더하려면 `DATASETS`에 등록하고 받기 함수와 고르기 함수를 준다. 저장 표, 실행 기록, 채움률 검사, 서비스
내보내기, 관리 화면, 수집 상태 목록은 등록 정보를 따라 그대로 동작한다.

1. 자료(`subsets`)마다 원천을 끝까지 받고 저장할 항목을 고른다. 일시 오류는 간격을 늘리며 다시 받는다. 이 동안 DB
   transaction을 잡지 않는다. 하나가 실패해도 나머지를 받아 보지만, 모두 받지 못하면 여기서 끝낸다.
2. 한 transaction을 연다. 자료마다 0건이거나 이유를 모르는 부재가 상한을 넘으면 실패다. 일부만 받은 결과로 기존 항목을 내리지
   않는다. 식별자가 다른 장소를 가리키거나 위치 값이 사라져도 실패다.
3. 새 항목을 넣고, 바뀐 항목의 개정 번호를 올리고, 사라진 항목에 `retired_at`을 적는다. 보강 자료와 그 대상이면 짝을 다시 맞춘다.
4. 필드 채움률을 판정하고 마지막 성공 시각과 함께 확정한다. 앞 실행이 받아 둔 것을 다시 썼으면 그것을 받은 시각을 적는다.

어느 단계에서 실패해도 활성 집합은 마지막 성공 수집 그대로다. 내보내기(`app/service_exports.py`)가 이 약속에 기댄다.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections import defaultdict
from collections.abc import Awaitable, Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import replace
from datetime import datetime, timedelta
from functools import partial
from hashlib import sha256
from typing import Any

from kortravelcommon.retrying import RetryPolicy, acall_with_retries
from sqlalchemy import and_, bindparam, delete, insert, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.time_utils import now_utc
from app.models import CollectionRun, PlaceId, RawApiResponse, SourceFeature
from app.services import added_places as added
from app.services import forest_supplements as forest
from app.services import park_supplements as park
from app.services.collection_failures import (
    ChangedSourceFeatureSetError,
    EmptySourceFeatureSetError,
    IncompleteSourceCollectionError,
    PartlyUnreadError,
    ShrunkSourceFeatureSetError,
    allowed_losses,
    failure_code,
    is_transient,
)
from app.services.fetch_pages import forget_saved_pages
from app.services.field_completeness import CompletenessSpec, record_field_completeness
from app.services.collection_state import get_or_create_state
from app.services.forest_places import fetch_arboretums, fetch_welfare, select_arboretums, select_welfare
from app.services.forest_trails import fetch_dulle_trails, fetch_mountain_trails, select_dulle_trails, select_mountain_trails
from app.services.landslide_forecasts import fetch_landslide_forecasts, select_landslide_forecasts
from app.services.mountain_courses import COURSE_SUBSETS, fetch_courses, select_courses
from app.services.national_park_routes import fetch_areas, fetch_trails, select_areas, select_trails
from app.services.national_parks import (
    fetch_facilities,
    fetch_geosites,
    select_facilities,
    select_geosites,
    select_shelters,
)
from app.services.place_ids import SAME_ID_DISTANCE_M, assign_place_ids, name_key
from app.services.recreation_forests import fetch_recreation_forests, select_recreation_forests
from app.services.schema_drift import provider_secrets, run_error_message
from app.services.source_feature_identity import haversine_meters, make_payload_hash
from app.services.source_feature_types import (
    FetchContext,
    Fetched,
    SelectContext,
    Selection,
    SourceDataset,
    SourceFeatureRecord,
    Supplement,
)
from app.services.supplements import linked_to, lock_links, relink
from app.services.trail_points import (
    FACILITY_SUBSETS, PEAK_SUBSETS, POINT_SUBSETS, fetch_added_points, fetch_points, select_added_points, select_points)

logger = logging.getLogger(__name__)

#: 파일 하나를 받는 재시도. 월 1회 수집이라 길게 기다려도 되지만 한 실행 안에서 끝낸다.
FETCH_RETRY_POLICY = RetryPolicy(max_attempts=4, base_seconds=15, cap_seconds=300, max_retry_after_seconds=600)
#: `always_stored`인 자료의 건수가 한 번에 이 비율보다 많이 줄면 원천의 고장으로 본다. 번호가 모두 바뀐 것은 건수가 그대로라 걸리지 않는다.
MAX_COUNT_DROP = 0.5
#: 같은 곳으로 보는 거리. 이보다 멀리 옮겨 다른 식별자의 자리와 이름을 물려받으면 번호가 다시 매겨진 것이다.
SAME_PLACE_M = 50.0
#: 비면 지도에서 사라지는 값과 이름. 채움률 검사의 차단 설정과 관계없이 늘 확인한다.
POSITION_FIELDS = {"latitude": "위도", "longitude": "경도", "geometry_wkb": "도형"}
#: 한 번에 보내는 행 수. 코스 도형이 커서 나눠 쓴다.
WRITE_BATCH = 1000


RECREATION_FORESTS = SourceDataset(
    key="krforest_recreation_forests",
    title="자연휴양림",
    provider="python-krforest-api",
    entity_type="recreation_forest",
    kind="place",
    category="03030000",
    attribution="공공데이터포털(자치단체 제공) 전국휴양림표준데이터",
    source_url="https://www.data.go.kr/data/15013111/standard.do",
    job_name="recreation_forest_collection_job",
    trigger="dagster_recreation_forest",
    interval=timedelta(days=31),
    cron="5 4 4 * *",
    completeness_fields=("latitude", "longitude", "region_name", "address", "phone_number", "homepage_url"),
    fetch=fetch_recreation_forests,
    select=select_recreation_forests,
)

MOUNTAIN_COURSES = SourceDataset(
    key="krmount_courses",
    title="숲길 코스",
    provider="python-krmount-api",
    entity_type="mount_course",
    kind="route",
    category="01080500",
    attribution="한국등산·트레킹지원센터 숲길 GPX",
    source_url="https://komount.or.kr/html/index.do?html=public_data2",
    job_name="mountain_course_collection_job",
    trigger="dagster_mountain_course",
    interval=timedelta(days=31),
    cron="15 3 16 * *",
    completeness_fields=("latitude", "longitude", "geometry_wkb"),
    fetch=fetch_courses,
    select=select_courses,
    subsets=COURSE_SUBSETS,
)

TRAIL_POINTS = SourceDataset(
    key="krmount_points",
    title="숲길 지점",
    provider="python-krmount-api",
    entity_type="trail_poi",
    kind="place",
    category="01000000",
    attribution="한국등산·트레킹지원센터 숲길 지점정보",
    source_url="https://komount.or.kr/html/index.do?html=public_data2",
    job_name="trail_point_collection_job",
    trigger="dagster_trail_point",
    interval=timedelta(days=31),
    cron="15 3 15 * *",
    completeness_fields=("latitude", "longitude"),
    fetch=fetch_points,
    select=select_points,
    subsets=POINT_SUBSETS,
    needs_service_key=True,
)

ARBORETUMS = SourceDataset(
    key="krforest_arboretums",
    title="수목원·휴양림 위치도",
    reference_date="2019-12-24",
    provider="python-krforest-api",
    entity_type="arboretum",
    kind="place",
    category="01030000",
    attribution="산림청 휴양림·수목원 위치도",
    source_url="https://www.forest.go.kr/kfsweb/kfi/kfs/trail/huyang.do?mn=NKFS_06_08_02",
    job_name="arboretum_collection_job",
    trigger="dagster_arboretum",
    interval=timedelta(days=31),
    cron="15 4 4 * *",
    completeness_fields=("latitude", "longitude", "region_name", "address", "phone_number"),
    fetch=fetch_arboretums,
    select=select_arboretums,
)

FOREST_WELFARE = SourceDataset(
    key="krforest_welfare",
    title="산림복지시설",
    provider="python-krforest-api",
    entity_type="forest_welfare",
    kind="place",
    category="01000000",
    attribution="한국산림복지진흥원 소속기관 현황",
    source_url="https://www.data.go.kr/data/15061976/fileData.do",
    job_name="forest_welfare_collection_job",
    trigger="dagster_forest_welfare",
    interval=timedelta(days=31),
    cron="15 3 10 * *",
    completeness_fields=("latitude", "longitude", "region_name", "address", "phone_number"),
    fetch=fetch_welfare,
    select=select_welfare,
)


def _national_park(
    name: str, title: str, category: str, minute: int, data_id: str, published: str,
    select: Callable[..., Selection],
) -> SourceDataset:
    """국립공원공단 시설 자료. 같은 날 5분 간격으로 받는다. `published`는 제공기관이 파일에 적은 기준일이다."""
    return SourceDataset(
        key=f"knps_{name}s",
        title=title,
        provider="python-knps-api",
        entity_type="knps_facility",
        kind="place",
        category=category,
        attribution=f"국립공원공단 {title}",
        reference_date=published,
        source_url=f"https://www.data.go.kr/data/{data_id}/fileData.do",
        job_name=f"{name}_collection_job",
        trigger=f"dagster_{name}",
        interval=timedelta(days=31),
        cron=f"{minute} 3 3 * *",
        completeness_fields=("latitude", "longitude", "address"),
        fetch=fetch_facilities,
        select=select,
    )


VISITOR_CENTERS = _national_park("visitor_center", "국립공원 탐방안내소", "01060101", 45, "15003445", "2014-12-19", select_facilities)
RESTROOMS = _national_park("restroom", "국립공원 화장실", "05060000", 50, "15003468", "2014-12-19", select_facilities)
CAMPGROUNDS = _national_park("campground", "국립공원 야영장", "03060100", 55, "15003469", "2014-12-19", select_facilities)
SHELTERS = _national_park("shelter", "국립공원 대피소", "03080100", 40, "2982556", "2023-09-28", select_shelters)

GEOSITES = SourceDataset(
    key="knps_geosites",
    title="국가지질공원 지질명소",
    provider="python-knps-api",
    entity_type="geosite",
    kind="place",
    category="01000000",
    attribution="국립공원공단 국가지질공원 지질명소",
    reference_date="2024-09-23",
    source_url="https://www.data.go.kr/data/15137890/fileData.do",
    job_name="geosite_collection_job",
    trigger="dagster_geosite",
    interval=timedelta(days=31),
    cron="15 3 11 * *",
    completeness_fields=("latitude", "longitude", "address"),
    fetch=fetch_geosites,
    select=select_geosites,
)

PARK_TRAILS = SourceDataset(
    key="knps_trails",
    title="국립공원 탐방로",
    provider="python-knps-api",
    entity_type="knps_trail_course",
    kind="route",
    category="01020103",
    attribution="국립공원공단 국립공원 탐방로",
    reference_date="2017-09-28",
    source_url="https://www.data.go.kr/data/15003467/fileData.do",
    job_name="park_trail_collection_job",
    trigger="dagster_park_trail",
    interval=timedelta(days=31),
    cron="5 4 3 * *",
    completeness_fields=("latitude", "longitude", "geometry_wkb"),
    fetch=fetch_trails,
    select=select_trails,
)

#: 국립공원 23곳과 여행에 쓰는 보호지역. 분류는 항목의 `attributes.category_code`가 앞선다.
PROTECTED_AREAS = SourceDataset(
    key="knps_protected_areas",
    title="국립공원과 보호지역 경계",
    provider="python-knps-api",
    entity_type="knps_facility",
    kind="area",
    category="01020000",
    attribution="국립공원공단 한국보호지역",
    reference_date="2016-12-31",
    source_url="https://www.data.go.kr/data/15127921/fileData.do",
    job_name="protected_area_collection_job",
    trigger="dagster_protected_area",
    interval=timedelta(days=31),
    cron="15 4 3 * *",
    completeness_fields=("latitude", "longitude", "geometry_wkb"),
    fetch=fetch_areas,
    select=select_areas,
)

#: 국립공원 탐방로와 숲길 코스보다 뒤에 받는다. 두 자료와 같은 길을 가려낸다.
MOUNTAIN_TRAILS = SourceDataset(
    key="krforest_mountain_trails",
    title="등산로",
    provider="python-krforest-api",
    entity_type="mountain_trail_course",
    kind="route",
    category="01080500",
    attribution="산림청 등산로정보",
    reference_date="2016-12-31",
    source_url="https://www.forest.go.kr/kfsweb/kfi/kfs/trail/trailInformation.do?pblicDataId=PBD0000041&tabs=3&mn=NKFS_06_08_02",
    job_name="mountain_trail_collection_job",
    trigger="dagster_mountain_trail",
    interval=timedelta(days=31),
    cron="15 3 17 * *",
    completeness_fields=("latitude", "longitude", "geometry_wkb", "region_name"),
    fetch=fetch_mountain_trails,
    select=select_mountain_trails,
)

DULLE_TRAILS = SourceDataset(
    key="krforest_dulle_trails",
    title="지리산 둘레길",
    provider="python-krforest-api",
    entity_type="dulle_trail_segment",
    kind="route",
    category="01080500",
    attribution="산림청 숲길정보",
    reference_date="2012-10-10",
    source_url="https://www.forest.go.kr/kfsweb/kfi/kfs/trail/treeRoad.do?pblicDataId=PBD0000031&tabs=3&mn=NKFS_06_08_02",
    job_name="dulle_trail_collection_job",
    trigger="dagster_dulle_trail",
    interval=timedelta(days=31),
    cron="15 4 17 * *",
    completeness_fields=("latitude", "longitude", "geometry_wkb"),
    fetch=fetch_dulle_trails,
    select=select_dulle_trails,
)

LANDSLIDE_FORECASTS = SourceDataset(
    key="krforest_landslide_forecast_issues",
    title="산사태 예보",
    provider="python-krforest-api",
    entity_type="landslide_forecast_issue",
    kind="notice",
    category="99000000",
    attribution="산림청 산사태 예보발령 정보",
    source_url="https://www.data.go.kr/data/15074798/openapi.do",
    job_name="landslide_forecast_collection_job",
    trigger="dagster_landslide_forecast",
    interval=timedelta(hours=4),
    busy_months=frozenset(range(5, 11)),
    busy_interval=timedelta(hours=1),
    # 산사태가 잦은 5~10월에는 매시간, 나머지 달에는 4시간마다 받는다(2026-12-23 소유자).
    cron=("20 * * 5-10 *", "20 1,5,9,13,17,21 * 1-4,11,12 *"),
    # 몇 건뿐이라 채움률이 한 건에 크게 흔들린다. 재지 않는다.
    completeness_fields=(),
    keeps_history=False,
    fetch=fetch_landslide_forecasts,
    select=select_landslide_forecasts,
    needs_service_key=True,
)


# 2027년에 더한 숲·산 보강 자료 ---------------------------------------------------------------------------------------

_MONTH = timedelta(days=31)
PARK_API = partial(SourceDataset, provider="python-knps-api", interval=_MONTH, completeness_fields=(), needs_service_key=True)
PARK_FILE = partial(SourceDataset, provider="python-knps-api", interval=_MONTH)
FOREST_API = partial(SourceDataset, provider="python-krforest-api", interval=_MONTH, completeness_fields=(), needs_service_key=True)
FOREST_FILE = partial(SourceDataset, provider="python-krforest-api", interval=_MONTH)


def _job(name: str, data_id: str, cron: str, *, page: str = "fileData") -> dict[str, Any]:
    """작업 이름과 출처 주소."""
    return {"job_name": f"{name}_collection_job", "trigger": f"dagster_{name}", "cron": cron,
            "source_url": f"https://www.data.go.kr/data/{data_id}/{page}.do"}


def _attached(rule: Supplement, entity_type: str, category: str) -> dict[str, Any]:
    """이미 있는 장소에 붙이는 자료."""
    return {"kind": "supplement", "supplement": rule, "entity_type": entity_type, "category": category}


#: 국립공원 자료는 탐방로와 경계를 받은 뒤인 5일, 산림 자료는 6일, 숲길 자료는 숲길 코스와 등산로를 받은 뒤인 18~20일에 받는다.
#: 숲길 편의·안내시설은 수백 번 나눠 받는다. 원천이 06:22쯤 자료를 새로 만들어 그 뒤에 시작하고, 한 번에 한 시간만 돈다. 공용 Dagster는 forest의
#: 실행을 하나씩만 돌리므로 그보다 길면 산사태 예보가 늦는다. 다 못 받은 쪽은 자동 재실행이 이어 받는다.
#: 탐방로 통제만 산불 기간과 날씨에 따라 바뀌어 날마다 받는다. 한 번 실패해도 다음 날 메운다.
#: 새 장소는 `listed=False`다. 이름을 대고 물으면 나온다.
ADDED_DATASETS = (
    PARK_API(
        key="knps_trail_controls", title="국립공원 탐방로 통제", attribution="국립공원공단 국립공원 탐방로 통제", fetch=park.fetch_trail_controls,
        select=park.select_trail_controls, **_attached(park.TRAIL_CONTROLS, "trail_control", "01020000"),
        **{**_job("trail_control", "15179686", "5 3 * * *", page="openapi"), "interval": timedelta(days=1)}),
    PARK_API(
        key="knps_visit_courses", title="국립공원 탐방코스", attribution="국립공원공단 국립공원 탐방코스", fetch=park.fetch_visit_courses,
        select=park.select_visit_courses, **_attached(park.VISIT_COURSES, "visit_course", "01020000"),
        **_job("visit_course", "15179682", "10 3 5 * *", page="openapi")),
    PARK_API(
        key="knps_trail_sections", title="국립공원 탐방로 구간", attribution="국립공원공단 국립공원 탐방로 구간", fetch=park.fetch_trail_sections,
        select=park.select_trail_sections, **_attached(park.TRAIL_SECTIONS, "trail_section", "01020000"),
        **_job("trail_section", "15179646", "15 3 5 * *", page="openapi")),
    PARK_API(
        key="knps_camp_shelters", title="국립공원 야영장·대피소 현황", attribution="국립공원공단 국립공원 야영장·대피소", fetch=park.fetch_camp_shelters,
        select=park.select_camp_shelters, **_attached(park.CAMP_SHELTERS, "camp_shelter", "01020000"),
        **_job("camp_shelter", "15179676", "20 3 5 * *", page="openapi")),
    PARK_API(
        key="knps_visitor_offices", title="국립공원 탐방안내소 현황", attribution="국립공원공단 국립공원 탐방안내소", fetch=park.fetch_visitor_offices,
        select=park.select_visitor_offices, **_attached(park.VISITOR_OFFICES, "visitor_office", "01020000"),
        **_job("visitor_office", "15179680", "25 3 5 * *", page="openapi")),
    PARK_API(
        key="knps_park_overviews", title="국립공원 개요", attribution="국립공원공단 국립공원 개요", fetch=park.fetch_park_overviews,
        select=park.select_park_overviews, **_attached(park.PARK_OVERVIEWS, "park_overview", "01020000"),
        **_job("park_overview", "15179630", "30 3 5 * *", page="openapi")),
    PARK_FILE(
        key="knps_reservation_units", title="국립공원 예약시설", attribution="국립공원공단 국립공원 예약시설상세정보", completeness_fields=(),
        fetch=park.fetch_reservation_units, select=park.select_reservation_units,
        **_attached(park.RESERVATION_UNITS, "reservation_unit", "01020000"), **_job("reservation_unit", "15165126", "35 3 5 * *")),
    PARK_FILE(
        key="knps_scenic_resources", title="국립공원 경관자원", attribution="국립공원공단 국립공원 경관자원 현황(공공누리 제1유형)",
        entity_type="scenic_resource", kind="place", category="01020000", listed=False,
        completeness_fields=("latitude", "longitude", "address"), fetch=added.fetch_scenic_resources, select=added.select_scenic_resources,
        **_job("scenic_resource", "15107949", "40 3 5 * *")),
    PARK_FILE(
        key="knps_viewpoints", title="국립공원 조망점", attribution="국립공원공단 국립공원 조망점", entity_type="viewpoint", kind="place",
        category="01020000", listed=False, completeness_fields=("latitude", "longitude"), fetch=added.fetch_viewpoints,
        select=added.select_viewpoints, **_job("viewpoint", "15003458", "45 3 5 * *")),
    FOREST_FILE(
        key="krforest_recreation_details", title="국립자연휴양림 시설과 예약 정책",
        attribution="산림청 국립자연휴양림관리소 국립자연휴양림 홍보·시설·예약 정책", completeness_fields=(), subsets=forest.RECREATION_SUBSETS,
        fetch=forest.fetch_recreation_details, select=forest.select_recreation_details,
        **_attached(forest.RECREATION_DETAILS, "recreation_forest_detail", "03030000"), **_job("recreation_detail", "15064419", "5 3 6 * *")),
    FOREST_FILE(
        key="krforest_arboretum_details", title="수목원 관람정보", attribution="한국수목원정원관리원 수목원 기본관람정보", completeness_fields=(),
        fetch=forest.fetch_arboretum_details, select=forest.select_arboretum_details,
        **_attached(forest.ARBORETUM_DETAILS, "arboretum_detail", "01030000"), **_job("arboretum_detail", "15109934", "10 3 6 * *")),
    FOREST_FILE(
        key="krforest_healing_forests", title="치유의숲", attribution="산림청 치유의숲 현황", completeness_fields=(),
        fetch=forest.fetch_healing_forests, select=forest.select_healing_forests,
        **_attached(forest.HEALING_FORESTS, "healing_forest", "01000000"), **_job("healing_forest", "15107928", "15 3 6 * *")),
    FOREST_FILE(
        key="krforest_barrier_free_trails", title="무장애나눔길", attribution="한국산림복지진흥원 전국 무장애나눔길 공간정보·조성정보",
        entity_type="barrier_free_trail", kind="route", category="01080500", listed=False,
        completeness_fields=("latitude", "longitude", "geometry_wkb"), fetch=added.fetch_barrier_free_trails,
        select=added.select_barrier_free_trails, **_job("barrier_free_trail", "15163314", "20 3 6 * *")),
    FOREST_FILE(
        key="krforest_gardens", title="정원", attribution="한국수목원정원관리원 정원누리 정원정보·정원 기본관람정보", entity_type="garden",
        kind="place", category="01030000", listed=False, completeness_fields=("address",), fetch=added.fetch_gardens,
        select=added.select_gardens, **_job("garden", "15162876", "25 3 6 * *")),
    FOREST_FILE(
        key="krforest_kid_forests", title="유아숲체험원", attribution="산림청 유아숲체험원 현황", entity_type="kid_forest", kind="place",
        category="01000000", listed=False, completeness_fields=("address", "phone_number"), fetch=added.fetch_kid_forests,
        select=added.select_kid_forests, **_job("kid_forest", "15081674", "30 3 6 * *")),
    FOREST_FILE(
        key="krforest_renowned_forests", title="국유림 명품숲", attribution="산림청 국유림 명품숲 선정 현황", entity_type="renowned_forest",
        kind="place", category="01000000", listed=False, completeness_fields=("address",), fetch=added.fetch_renowned_forests,
        select=added.select_renowned_forests, **_job("renowned_forest", "15038042", "35 3 6 * *")),
    FOREST_FILE(
        key="krforest_ecotour_places", title="생태관광지", attribution="기후에너지환경부 생태관광 지도 정보", entity_type="ecotour_place",
        kind="place", category="01000000", listed=False, completeness_fields=("latitude", "longitude"), fetch=added.fetch_ecotour_places,
        select=added.select_ecotour_places, **_job("ecotour_place", "15135097", "40 3 6 * *")),
    FOREST_FILE(
        key="krforest_top_mountains", title="100대 명산 소개", attribution="산림청 국립자연휴양림관리소 숲나들e 숲길 100대 명산 정보",
        completeness_fields=(), fetch=forest.fetch_top_mountains, select=forest.select_top_mountains,
        **_attached(forest.TOP_MOUNTAINS, "top_mountain", "01080500"), **_job("top_mountain", "15112801", "15 3 18 * *")),
    FOREST_FILE(
        key="krforest_trail_grades", title="국가숲길 이용등급", attribution="산림청 국가숲길 이용등급", completeness_fields=(),
        fetch=forest.fetch_trail_grades, select=forest.select_trail_grades,
        **_attached(forest.TRAIL_GRADES, "trail_grade", "01080500"), **_job("trail_grade", "15110618", "20 3 18 * *")),
    FOREST_API(
        key="krforest_mountain_infos", title="산 정보", attribution="산림청 산 정보", fetch=forest.fetch_mountain_infos,
        select=forest.select_mountain_infos, **_attached(forest.MOUNTAIN_INFOS, "mountain_info", "01080500"),
        **_job("mountain_info", "15158978", "25 3 18 * *", page="openapi")),
    FOREST_API(
        key="krforest_dulle_sections", title="둘레길 구간 소개", attribution="산림청 숲서비스 및 둘레길 정보", fetch=forest.fetch_dulle_sections,
        select=forest.select_dulle_sections, **_attached(forest.DULLE_SECTIONS, "dulle_section", "01080500"),
        **_job("dulle_section", "15158968", "45 3 18 * *", page="openapi")),
    SourceDataset(
        key="krmount_trail_facilities", title="숲길 편의·안내시설", provider="python-krmount-api", entity_type="trail_facility", kind="place",
        category="01000000", listed=False, attribution="한국등산·트레킹지원센터 숲길 편의시설·안내시설·국가숲길 POI", interval=_MONTH,
        completeness_fields=("latitude", "longitude"), fetch=fetch_added_points, select=select_added_points, subsets=FACILITY_SUBSETS,
        needs_service_key=True, run_limit=timedelta(hours=1), **_job("trail_facility", "15125108", "10 7 19 * *", page="openapi")),
    SourceDataset(
        key="krmount_peaks", title="100대 명산 봉우리", provider="python-krmount-api", entity_type="mountain_peak", kind="place",
        category="01000000", listed=False, attribution="한국등산·트레킹지원센터 100대명산 봉우리 POI", interval=_MONTH,
        completeness_fields=("latitude", "longitude"), fetch=fetch_added_points, select=select_added_points, subsets=PEAK_SUBSETS,
        needs_service_key=True, **_job("mountain_peak", "15097953", "15 3 20 * *", page="openapi")),
)

DATASETS: dict[str, SourceDataset] = {dataset.key: dataset for dataset in (
    RECREATION_FORESTS, ARBORETUMS, FOREST_WELFARE, MOUNTAIN_COURSES, TRAIL_POINTS,
    VISITOR_CENTERS, SHELTERS, CAMPGROUNDS, RESTROOMS, GEOSITES,
    PARK_TRAILS, PROTECTED_AREAS, MOUNTAIN_TRAILS, DULLE_TRAILS, LANDSLIDE_FORECASTS,
    *ADDED_DATASETS)}


def _values(record: SourceFeatureRecord) -> dict[str, Any]:
    """저장할 열과 `content_hash`. 도형은 해시만 넣어 비교한다."""
    values = {
        "source_entity_id": record.source_entity_id, "name": record.name, "latitude": record.latitude,
        "longitude": record.longitude, "region_name": record.region_name, "address": record.address,
        "phone_number": record.phone_number, "homepage_url": record.homepage_url,
        "operating_status": record.operating_status, "attributes_json": record.attributes,
    }
    compared = [values, sha256(record.geometry_wkb).hexdigest() if record.geometry_wkb else None,
                [record.raw, record.provider_row] if record.stable_raw is None else record.stable_raw]
    return {**values, "raw_item_json": record.raw, "raw_payload_hash": record.raw_payload_hash,
            "provider_item_json": record.provider_row, "geometry_wkb": record.geometry_wkb,
            "content_hash": make_payload_hash(compared)}


def _batches(rows: Sequence[Any]) -> Iterator[Sequence[Any]]:
    return (rows[start:start + WRITE_BATCH] for start in range(0, len(rows), WRITE_BATCH))


def _some(keys: Iterable[str]) -> str:
    """거절 문구에 적을 식별자. 세 개까지 적는다."""
    listed = list(keys)
    return ", ".join(listed[:3]) + (" 등" if len(listed) > 3 else "")


def _refuse_changed_places(label: str, stored: Mapping[str, Any], records: Sequence[SourceFeatureRecord]) -> None:
    """같은 식별자가 다른 장소를 가리키면 거절한다. 원천이 번호를 다시 매긴 것이다.

    그대로 저장하면 이미 알린 장소 번호가 다른 곳을 가리킨다. 은퇴한 항목도 번호가 남아 있어 함께 본다. 아래 둘 가운데 하나면 다른 장소다.

    - 이름이 다르고 `SAME_ID_DISTANCE_M`보다 멀리 옮겼다. 이름만 바뀌었거나 위치만 고친 것은 받는다.
    - `SAME_PLACE_M`보다 멀리 옮겨 다른 식별자가 있던 자리와 이름을 그대로 물려받았다. `간이화장실`처럼 이름이 같은 곳이 많은 자료는 이것으로만 드러난다.
    """
    def spot(item: Any) -> tuple[str, float, float]:
        return name_key(item.name), round(item.latitude, 6), round(item.longitude, 6)

    held: dict[tuple[str, float, float], set[str]] = defaultdict(set)
    for key, row in stored.items():
        if None not in (row.latitude, row.longitude):
            held[spot(row)].add(key)
    changed = []
    for record in records:
        key = record.source_entity_id
        row = stored.get(key)
        if row is None or None in (row.latitude, row.longitude, record.latitude, record.longitude):
            continue
        apart = haversine_meters((row.latitude, row.longitude), (record.latitude, record.longitude))
        renamed = name_key(row.name) != name_key(record.name)
        if (renamed and apart > SAME_ID_DISTANCE_M) or (apart > SAME_PLACE_M and held.get(spot(record), set()) - {key}):
            changed.append(key)
    if changed:
        raise ChangedSourceFeatureSetError(
            f"{label}: 원천 식별자 {len(changed)}개({_some(changed)})가 직전과 다른 장소를 가리킵니다. 직전 집합을 유지합니다")


def _refuse_lost_positions(
    label: str, dataset: SourceDataset, active: Sequence[Any], records: Sequence[SourceFeatureRecord], ratio: float,
) -> None:
    """위치나 도형이 모두 비었거나 있던 것이 크게 줄면 거절한다.

    채움률 검사의 차단 설정과 관계없이 본다. 일부가 빈 것은 축소 검사와 같은 비율을 쓰고, 모두 빈 것은 비율을 올려도 받지 않는다.
    """
    present = {record.source_entity_id: record for record in records}
    for name, title in POSITION_FIELDS.items():
        if name not in dataset.completeness_fields:
            continue
        if all(getattr(record, name) is None for record in records):
            raise ChangedSourceFeatureSetError(f"{label}: 받은 {len(records)}건의 {title} 값이 모두 비었습니다. 직전 집합을 유지합니다")
        had = [row.source_entity_id for row in active if row.source_entity_id in present
               and (row.has_geometry if name == "geometry_wkb" else getattr(row, name) is not None)]
        lost = sorted(key for key in had if getattr(present[key], name) is None)
        if len(lost) > allowed_losses(len(had), ratio):
            raise ChangedSourceFeatureSetError(
                f"{label}: {title} 값이 있던 {len(had)}건 중 {len(lost)}건이 비었습니다(상한 {ratio:.0%}, {_some(lost)}). 직전 집합을 유지합니다")


async def replace_source_features(
    session: AsyncSession, dataset: SourceDataset, selection: Selection, collected_at: datetime,
    *, max_absent_ratio: float, subset: str | None = None,
) -> dict[str, int]:
    """자료 하나의 전체 집합을 바꾼다. 호출한 쪽이 commit한다."""
    label = f"{dataset.key} {subset}" if subset else dataset.key
    if not selection.records and dataset.keeps_history:
        raise EmptySourceFeatureSetError(f"{label}: 받은 {selection.received}건 중 저장할 항목이 없습니다")
    if session.bind.dialect.name == "postgresql":
        # 같은 데이터셋의 두 실행이 겹치면 뒤 실행이 앞 실행의 결과를 보고 비교하게 한다.
        await session.execute(
            text("SELECT pg_advisory_xact_lock(hashtext('kor_travel_forest:source_features'), hashtext(:key))"),
            {"key": dataset.key})
    scope = (SourceFeature.source == dataset.key, SourceFeature.subset.is_not_distinct_from(subset))
    stored = {row.source_entity_id: row for row in (await session.execute(select(
        SourceFeature.id, SourceFeature.source_entity_id, SourceFeature.content_hash, SourceFeature.retired_at,
        SourceFeature.name, SourceFeature.latitude, SourceFeature.longitude,
        SourceFeature.geometry_wkb.is_not(None).label("has_geometry"),
        *([SourceFeature.attributes_json] if selection.unread else ()),
    ).where(SourceFeature.source == dataset.key, or_(SourceFeature.subset.is_not_distinct_from(subset), and_(
        # Map에서 이어받을 때 짝이 없어 남긴 행은 어느 자료의 것인지 모른다. 원천에 다시 나타나면 이 행을 되살린다.
        SourceFeature.subset.is_(None), SourceFeature.retired_at.is_not(None)))))).all()}
    active = {key for key, row in stored.items() if row.retired_at is None}
    present = {record.source_entity_id for record in selection.records}
    kept = {key for key, row in stored.items() if key not in present and selection.keeps_absent(key, row.attributes_json)} \
        if selection.unread else set()
    absent = active - present - kept
    unexplained = sorted(key for key in absent if not selection.explains_absent(key, present))
    explained = len(absent) - len(unexplained)
    if dataset.supplement and dataset.supplement.always_stored:
        drop = max(MAX_COUNT_DROP, max_absent_ratio)
        if len(selection.records) < len(active) * (1 - drop):
            raise ShrunkSourceFeatureSetError(
                f"{label}: 직전 {len(active)}건인데 {len(selection.records)}건만 왔습니다(줄어도 되는 상한 {drop:.0%}). 직전 집합을 유지합니다")
        if len(unexplained) > allowed_losses(len(active), max_absent_ratio):
            logger.warning("source_feature_items_lost source=%s before=%d stored=%d lost=%d",
                           dataset.key, len(active), len(selection.records), len(unexplained))
    elif len(unexplained) > allowed_losses(len(active), max_absent_ratio):
        raise ShrunkSourceFeatureSetError(
            f"{label}: 직전 {len(active)}건 중 {len(unexplained)}건이 이유 없이 사라졌습니다"
            f"(상한 {max_absent_ratio:.0%}, {_some(unexplained)}). 직전 집합을 유지합니다")
    _refuse_changed_places(label, stored, selection.records)
    _refuse_lost_positions(label, dataset, [row for row in stored.values() if row.retired_at is None], selection.records, max_absent_ratio)

    gone = absent
    if not dataset.keeps_history:
        gone, absent = stored.keys() - present - kept, set()
        for keys in _batches(sorted(gone)):
            ids = [stored[key].id for key in keys]
            await session.execute(delete(PlaceId).where(PlaceId.source_feature_id.in_(ids)).execution_options(synchronize_session=False))
            await session.execute(delete(SourceFeature).where(SourceFeature.id.in_(ids)).execution_options(synchronize_session=False))
    for keys in _batches(sorted(absent)):
        await session.execute(update(SourceFeature).where(SourceFeature.id.in_([stored[key].id for key in keys])).values(
            retired_at=collected_at, changed_at=collected_at, revision=SourceFeature.revision + 1,
        ).execution_options(synchronize_session=False))
    counts = {"added": 0, "changed": 0}
    table = SourceFeature.__table__
    connection = await session.connection()
    for records in _batches(selection.records):
        added, changed = [], []
        for record in records:
            values, row = _values(record), stored.get(record.source_entity_id)
            if row is not None and row.retired_at is None and record.source_entity_id in selection.guessed:
                continue
            if row is None:
                added.append({**values, "source": dataset.key, "subset": subset, "revision": 1,
                              "first_seen_at": collected_at, "last_seen_at": collected_at, "changed_at": collected_at})
            elif row.retired_at is not None or row.content_hash != values["content_hash"]:
                del values["source_entity_id"]
                changed.append({**values, "subset": subset, "row_id": row.id})
        if changed:
            # 항목마다 다른 열은 executemany 매개변수의 이름으로 SET에 들어간다.
            await connection.execute(update(table).where(table.c.id == bindparam("row_id")).values(
                retired_at=None, changed_at=collected_at, revision=table.c.revision + 1), changed)
        if added:
            await connection.execute(insert(table), added)
        counts["added"] += len(added)
        counts["changed"] += len(changed)
    # 그대로 둔 항목은 이번에 본 것이 아니다.
    unseen = [stored[key].id for key in kept]
    await session.execute(update(SourceFeature).where(
        *scope, SourceFeature.retired_at.is_(None), *([SourceFeature.id.not_in(unseen)] if unseen else ())).values(
        last_seen_at=collected_at).execution_options(synchronize_session=False))
    if dataset.supplement is None:
        await assign_place_ids(session, dataset.key, collected_at)
    return {"received": selection.received, "stored": len(selection.records), **counts,
            "retired": len(gone), "retired_explained": explained}


class SourceFeatureCollectionService:
    def __init__(self, settings: Settings, dataset: SourceDataset, *,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> None:
        self.settings, self.dataset, self._sleep = settings, dataset, sleep

    async def _retry(self, call: Callable[[], Awaitable[Any]]) -> Any:
        return await acall_with_retries(
            lambda _attempt: call(), policy=FETCH_RETRY_POLICY, should_retry=is_transient, sleep=self._sleep,
            on_retry=lambda attempt, wait, exc: logger.warning(
                "source_feature_fetch_retry source=%s attempt=%d wait_seconds=%.0f error=%s status=%s",
                self.dataset.key, attempt, wait, type(exc).__name__, getattr(exc, "status_code", None)))

    async def _load(self, session: AsyncSession, subset: str | None) -> tuple[Selection, Fetched]:
        """자료 하나를 끝까지 받고 고른다. 저장하지 않는다."""
        dataset = self.dataset
        fetched = await dataset.fetch(FetchContext(
            session=session, settings=self.settings, source=dataset.key, subset=subset, retry=self._retry, sleep=self._sleep))
        representatives = frozenset((await session.scalars(select(SourceFeature.source_entity_id).where(
            SourceFeature.source == dataset.key, SourceFeature.subset.is_not_distinct_from(subset),
            SourceFeature.retired_at.is_(None),
            SourceFeature.attributes_json["is_representative"].as_boolean().is_(True)))).all())
        await session.rollback()
        selection = await asyncio.to_thread(dataset.select, fetched.items, SelectContext(subset, representatives))
        # 받은 행은 버린다. 뒤에서 쓰는 것은 출처와 받은 시각뿐이다.
        return selection, replace(fetched, items=None)

    def _raise_if_incomplete(self, failures: dict[str | None, Exception]) -> None:
        """실패가 하나라도 있으면 올린다. 자료가 하나뿐이면 그 원인을 그대로 올린다."""
        if not failures:
            return
        if len(self.dataset.subsets) <= 1:
            raise next(iter(failures.values()))
        messages = {str(subset): run_error_message(exc, secrets=provider_secrets(self.settings))
                    for subset, exc in failures.items()}
        for subset, message in messages.items():
            logger.warning("source_feature_subset_failed source=%s subset=%s error=%s", self.dataset.key, subset, message)
        raise IncompleteSourceCollectionError(
            f"{self.dataset.key}: " + "; ".join(f"{subset} {message}" for subset, message in messages.items()),
            {str(subset): exc for subset, exc in failures.items()})

    async def _replace_all(
        self, session: AsyncSession, loaded: dict[str | None, tuple[Selection, Fetched]], collected_at: datetime,
    ) -> dict[str | None, dict[str, Any]]:
        """받은 자료를 모두 바꾼다. 하나라도 거절되면 올리고, 부른 쪽이 transaction을 되돌린다."""
        results: dict[str | None, dict[str, Any]] = {}
        refused: dict[str | None, Exception] = {}
        if linked_to(self.dataset.key, DATASETS):
            await lock_links(session)
        for subset, (selection, fetched) in loaded.items():
            try:
                counts = await replace_source_features(
                    session, self.dataset, selection, collected_at, subset=subset,
                    max_absent_ratio=self.settings.source_feature_max_absent_ratio)
            except (ShrunkSourceFeatureSetError, EmptySourceFeatureSetError, ChangedSourceFeatureSetError) as exc:
                refused[subset] = exc
                continue
            results[subset] = {**counts, "excluded": dict(selection.excluded), "cleared": dict(selection.cleared),
                               **fetched.provenance}
        self._raise_if_incomplete(refused)
        return results

    async def collect(self, session: AsyncSession) -> dict[str, Any]:
        dataset = self.dataset
        run = CollectionRun(started_at=now_utc(), status="running", trigger=dataset.trigger)
        session.add(run)
        state = await get_or_create_state(session, dataset.key)
        state.last_started_at = run.started_at
        state.updated_at = now_utc()
        await session.commit()
        run_id = run.id
        collected_at = now_utc()
        try:
            loaded: dict[str | None, tuple[Selection, Fetched]] = {}
            failures: dict[str | None, Exception] = {}
            for subset in dataset.subsets or (None,):
                try:
                    loaded[subset] = await self._load(session, subset)
                except Exception as exc:
                    await session.rollback()
                    failures[subset] = exc
            self._raise_if_incomplete(failures)
            # 뒤에서 이 집합을 거절해도 다음 실행은 새로 받는다.
            await forget_saved_pages(session, dataset.key)
            results = await self._replace_all(session, loaded, collected_at)
            links = await relink(
                session, dataset.key, collected_at, DATASETS, max_lost_ratio=self.settings.source_feature_max_absent_ratio)
            # 자료를 받은 시각보다 새것으로 적지 않는다. 항목의 시각은 이 실행이 원천과 맞춰 본 시각이다.
            received_at = min([collected_at, *(item.received_at for _selection, item in loaded.values() if item.received_at)])
            totals = {name: sum(result[name] for result in results.values())
                      for name in ("received", "stored", "added", "changed", "retired", "retired_explained")}
            completeness = await record_field_completeness(
                session, run_id=run_id, source=dataset.key, collected_at=collected_at, settings=self.settings,
                specs=(CompletenessSpec(SourceFeature, dataset.key, dataset.completeness_fields),),
            )
            details = {"subsets": results} if dataset.subsets else {
                key: value for key, value in results[None].items() if key not in totals}
            summary = {**totals, **details, **({"supplements": links} if links else {}), **completeness.summary()}
            session.add(RawApiResponse(
                collection_run_id=run_id, source=dataset.key, endpoint=dataset.source_url, request_params_json=None,
                status_code=200, body_text=json.dumps(summary, sort_keys=True, ensure_ascii=False), received_at=received_at,
                parse_status="success", parse_error=None,
            ))
            state = await get_or_create_state(session, dataset.key)
            unread = "; ".join(selection.unread for selection, _item in loaded.values() if selection.unread)
            state.last_partial_at = received_at if unread else None
            if not unread:
                state.last_success_at = received_at
                state.last_error = state.last_error_code = None
            state.updated_at = now_utc()
            finished = await session.get(CollectionRun, run_id)
            finished.status = "failed" if unread else "success"
            finished.finished_at = now_utc()
            await session.commit()
            if unread:
                raise PartlyUnreadError(f"{dataset.key}: {unread}")
            return {"status": "success", "run_id": run_id, **summary}
        except (Exception, asyncio.CancelledError) as exc:
            await session.rollback()
            message = run_error_message(exc, secrets=provider_secrets(self.settings))
            failed = await session.get(CollectionRun, run_id)
            if failed is not None:
                failed.status = "failed"
                failed.finished_at = now_utc()
                failed.error_message = message
            state = await get_or_create_state(session, dataset.key)
            state.last_error = message
            state.last_error_code = failure_code(exc)
            state.updated_at = now_utc()
            await session.commit()
            raise
