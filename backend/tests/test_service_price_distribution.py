"""T4 가격 분포 export: 자연키로 공개 가격 분포 계산을 그대로 내고, 인증·404·표본 부족·세대 없음을 가른다."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.models import FuelPriceSnapshot, FuelStation
from app.services import export_price_distribution
from app.services.export_price_distribution import EXPORT_PRODUCT_CODES, _fallback_product
from app.services.fuel_price_distribution import MINIMUM_SAMPLE
from app.services.fuel_statistics import _PRODUCT_ORDER, OPINET, publish_fuel_statistics
from app.services.forest_collection import upsert_latest_fuel_prices
from app.core.time_utils import now_utc
from app.services.forest_collection import OPINET_SOURCE
from test_service_exports import HEADERS, LOOPBACK_CLIENT, TOKEN, _run, _set_state

PATH = "/v1/service/exports/fuel-stations/{key}/price-distribution"
PUBLIC = "/v1/forest/fuel/price-distribution"

# (id, 시도, 시도명, 시군구, 시군구명, {유종: 가격}). 자연키는 f"U{id}"다.
STATIONS = [
    (101, "01", "서울", "0101", "종로구", {"B027": 1600, "D047": 1500}),
    (102, "01", "서울", "0101", "종로구", {"B027": 1650}),
    (103, "01", "서울", "0101", "종로구", {"B027": 1700}),
    (104, "01", "서울", "0101", "종로구", {"B027": 1700, "D047": 1550}),
    (105, "01", "서울", "0101", "종로구", {"B027": 1800, "D047": 1600}),
    (106, "01", "서울", "0102", "중구", {"B027": 1900}),
    (107, "01", "서울", "0102", "중구", {"B027": 2000}),
    # 휘발유를 팔지 않는 주유소(경유만).
    (108, "01", "서울", "0101", "종로구", {"D047": 1450}),
    (109, "15", "충북", "1501", "옥천군", {"B027": 1500}),
    # 현재 공개 세대에 가격이 없는 주유소(폐업·미수집).
    (110, "01", "서울", "0101", "종로구", {}),
]


async def _seed(session, stamp, *, publish: bool) -> None:
    for station_id, sido, sido_name, sigungu, sigungu_name, prices in STATIONS:
        session.add(FuelStation(
            id=station_id, source=OPINET, identity_key=f"station:U{station_id}", source_station_id=f"U{station_id}",
            name=f"주유소{station_id}", address=f"{sido_name} {sigungu_name}", query_level="sigungu", source_kinds=[],
            sido_value=sido, sido_name=sido_name, sigungu_value=sigungu, sigungu_name=sigungu_name,
            longitude=127.0 + station_id / 1000, latitude=37.5, first_seen_at=stamp, last_seen_at=stamp,
            **({"brand_code": "SKE", "brand_name": "SK에너지", "is_electronic": True, "is_kpetro": False}
               if station_id == 104 else {})))
    await session.flush()
    await _seed_generation(session, stamp, publish=publish)


async def _seed_generation(session, stamp, *, publish: bool = True, overrides: dict | None = None) -> None:
    """모든 주유소의 한 수집 세대 가격(overrides로 (id, 유종) 가격을 바꾼다)과 그 공개."""
    for station_id, *_, prices in STATIONS:
        for product, price in prices.items():
            session.add(FuelPriceSnapshot(fuel_station_id=station_id, source=OPINET, product_code=product,
                                          price=(overrides or {}).get((station_id, product), price),
                                          observed_at=stamp, collected_at=stamp))
    await session.flush()
    await upsert_latest_fuel_prices(session, collected_at=stamp)
    if publish:
        await publish_fuel_statistics(session, OPINET, stamp)


def _seeded_client(test_settings, *, publish: bool):
    test_settings.forest_service_export_token = TOKEN
    test_settings.trusted_hosts_csv = "testserver,127.0.0.1"
    with TestClient(create_app(test_settings), client=LOOPBACK_CLIENT) as client:
        _run(client, lambda session: _seed(session, datetime.now(timezone.utc), publish=publish))
        yield client


@pytest.fixture
def published(test_settings):
    yield from _seeded_client(test_settings, publish=True)


@pytest.fixture
def unpublished(test_settings):
    yield from _seeded_client(test_settings, publish=False)


def test_export_matches_public_distribution_for_the_same_station(published):
    response = published.get(PATH.format(key="U104"), headers=HEADERS)
    assert response.status_code == 200
    body = response.json()
    assert body["station_key"] == "U104"
    # 시트 머리 요약: 같은 주유소 행. false(확인된 아님)와 null(미확인)을 구분한다.
    assert body["station"] == {"name": "주유소104", "brand_code": "SKE", "brand_name": "SK에너지",
                               "is_electronic": True, "is_kpetro": False}
    unknown = published.get(PATH.format(key="U101"), headers=HEADERS).json()["station"]
    assert unknown == {"name": "주유소101", "brand_code": None, "brand_name": None,
                       "is_electronic": None, "is_kpetro": None}
    distribution = body["distribution"]
    # 같은 계산·같은 schema다(공개 경로는 내부 정수 id, export는 자연키로 찾는다).
    public = published.get(PUBLIC, params={"station_id": 104, "product_code": "B027"}).json()
    assert distribution == public
    assert distribution["product_code"] == "B027"
    station = distribution["station"]
    assert station["price"] == 1700 and station["sells_product"] is True
    assert [row["scope"] for row in station["comparisons"]] == ["sigungu", "sido", "nationwide"]
    # 파는 모든 유종의 시군구 등급(고른 유종이 먼저).
    assert [row["product_code"] for row in station["product_grades"]] == ["B027", "D047"]
    assert all(row["grade"] and row["grade_label"] for row in station["product_grades"])
    assert distribution["sigungu"]["sufficient"] is True and distribution["sigungu"]["histogram"]
    meta = body["meta"]
    assert meta["item_count"] == 2 and meta["source_status"] == "ok"
    # meta의 근거 시각은 계산에 쓴 공개 세대다.
    assert datetime.fromisoformat(meta["source_collected_at"]) == datetime.fromisoformat(distribution["generated_at"])


def test_export_product_choice_and_default_fallback(published):
    diesel = published.get(PATH.format(key="U104"), headers=HEADERS, params={"product_code": "D047"}).json()
    assert diesel["distribution"]["product_code"] == "D047"
    assert [row["product_code"] for row in diesel["distribution"]["station"]["product_grades"]] == ["D047", "B027"]
    # 휘발유를 팔지 않는 주유소는 생략 시 처음 파는 유종(경유)으로 계산한다.
    diesel_only = published.get(PATH.format(key="U108"), headers=HEADERS).json()["distribution"]
    assert diesel_only["product_code"] == "D047" and diesel_only["station"]["sells_product"] is True
    assert diesel_only["station"]["comparisons"]
    # 명시한 유종은 바꾸지 않는다 — 팔지 않으면 sells_product=false, comparisons=[]이고 등급은 그대로 준다.
    explicit = published.get(PATH.format(key="U108"), headers=HEADERS, params={"product_code": "B027"}).json()
    station = explicit["distribution"]["station"]
    assert explicit["distribution"]["product_code"] == "B027"
    assert station["sells_product"] is False and station["price"] is None and station["comparisons"] == []
    assert [row["product_code"] for row in station["product_grades"]] == ["D047"]
    assert _fallback_product(["K015", "C004", "B034"]) == "B034"
    assert _fallback_product([]) is None


def test_export_insufficient_sample_is_200_without_grade(published):
    response = published.get(PATH.format(key="U106"), headers=HEADERS)
    assert response.status_code == 200
    distribution = response.json()["distribution"]
    assert distribution["minimum_sample"] == MINIMUM_SAMPLE
    assert distribution["sigungu"]["station_count"] == 2 and distribution["sigungu"]["sufficient"] is False
    local = distribution["station"]["comparisons"][0]
    assert local["scope"] == "sigungu" and local["sufficient"] is False and local["grade"] is None
    assert local["grade_label"] is None
    # 시도(8곳)·전국은 표본이 충분해 등급이 있다.
    assert all(row["grade"] for row in distribution["station"]["comparisons"][1:])
    assert distribution["station"]["product_grades"][0]["grade"] is None


def test_export_etag_revalidates_and_gzip(published):
    first = published.get(PATH.format(key="U104"), headers=HEADERS)
    assert first.headers["cache-control"] == "private, no-cache"
    assert first.headers["etag"].startswith('W/"')
    cached = published.get(PATH.format(key="U104"), headers={**HEADERS, "If-None-Match": first.headers["etag"]})
    assert cached.status_code == 304 and not cached.content
    other = published.get(PATH.format(key="U104"), headers={**HEADERS, "If-None-Match": first.headers["etag"]},
                          params={"product_code": "D047"})
    assert other.status_code == 200
    zipped = published.get(PATH.format(key="U104"), headers={**HEADERS, "Accept-Encoding": "gzip"})
    assert zipped.headers["content-encoding"] == "gzip"
    assert zipped.json()["distribution"] == first.json()["distribution"]


def _not_found(response, code):
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.headers["cache-control"] == "private, no-cache"
    assert response.json()["code"] == code
    return response.json()


def test_export_unknown_station_key_is_coded_404(published):
    body = _not_found(published.get(PATH.format(key="NO-SUCH"), headers=HEADERS), "STATION_NOT_FOUND")
    assert body["detail"] == "주유소 자연키를 찾을 수 없습니다."


def test_export_station_without_region_is_a_distinct_404(published):
    from sqlalchemy import update

    async def clear(session):
        await session.execute(update(FuelStation).where(FuelStation.id == 104).values(sigungu_value=""))
    _run(published, clear)
    _not_found(published.get(PATH.format(key="U104"), headers=HEADERS), "STATION_REGION_UNKNOWN")


@pytest.mark.parametrize("params", [{}, {"product_code": "B027"}])
def test_export_station_without_current_prices_is_404_not_an_empty_grade(published, params):
    """폐업·이번 세대 미수집 주유소는 캐시될 200 "등급 없음" 대신 404 STATION_NOT_PRICED다."""
    _not_found(published.get(PATH.format(key="U110"), headers=HEADERS, params=params), "STATION_NOT_PRICED")


@pytest.mark.parametrize("value", ["", "   ", "b027", "B099", "x" * 21, " B027"])
def test_export_rejects_unknown_blank_and_lowercase_products(published, value):
    """다섯 유종 밖(빈 값·공백·소문자 포함)은 422다. 빈 값을 생략으로 보지 않는다 — 기본 유종은 매개변수를 빼서 받는다."""
    response = published.get(PATH.format(key="U104"), headers=HEADERS, params={"product_code": value})
    assert response.status_code == 422
    assert response.headers["content-type"].startswith("application/problem+json")


def test_export_product_codes_match_screen_order():
    assert set(EXPORT_PRODUCT_CODES) == set(_PRODUCT_ORDER)


def test_export_default_fuel_is_chosen_before_a_single_computation(published, monkeypatch):
    calls = []
    original = export_price_distribution.price_distribution

    async def counted(session, **kwargs):
        calls.append(kwargs["product_code"])
        return await original(session, **kwargs)
    monkeypatch.setattr(export_price_distribution, "price_distribution", counted)
    assert published.get(PATH.format(key="U108"), headers=HEADERS).status_code == 200
    assert published.get(PATH.format(key="U104"), headers=HEADERS).status_code == 200
    assert calls == ["D047", "B027"]


def test_export_etag_changes_with_a_new_published_generation(published):
    first = published.get(PATH.format(key="U104"), headers=HEADERS)
    later = datetime.fromisoformat(first.json()["distribution"]["generated_at"]) + timedelta(minutes=5)
    _run(published, lambda session: _seed_generation(session, later, overrides={(104, "B027"): 1650}))
    renewed = published.get(PATH.format(key="U104"), headers={**HEADERS, "If-None-Match": first.headers["etag"]})
    assert renewed.status_code == 200 and renewed.headers["etag"] != first.headers["etag"]
    body = renewed.json()
    assert datetime.fromisoformat(body["distribution"]["generated_at"]) == later
    assert body["distribution"]["station"]["price"] == 1650
    assert published.get(PATH.format(key="U104"), headers={
        **HEADERS, "If-None-Match": renewed.headers["etag"]}).status_code == 304


def test_export_marks_an_old_generation_stale(published, monkeypatch):
    fresh = published.get(PATH.format(key="U104"), headers=HEADERS)
    assert fresh.json()["meta"]["source_status"] == "ok"
    monkeypatch.setattr(export_price_distribution, "now_utc", lambda: datetime.now(timezone.utc) + timedelta(hours=25))
    stale = published.get(PATH.format(key="U104"), headers={**HEADERS, "If-None-Match": fresh.headers["etag"]})
    # 상태 변화는 304로 숨기지 않는다.
    assert stale.status_code == 200 and stale.json()["meta"]["source_status"] == "stale"
    assert stale.json()["distribution"] == fresh.json()["distribution"]


def test_export_without_a_published_generation_is_coded_503(unpublished):
    response = unpublished.get(PATH.format(key="U104"), headers=HEADERS)
    assert response.status_code == 503
    body = response.json()
    assert body["code"] == "EXPORT_NO_PUBLISHED_STATISTICS" and body["detail"] == "공개된 유가 통계 세대가 없습니다."
    assert "meta" not in body and response.headers["retry-after"] == "3600"
    assert int(response.headers["retry-after"]) >= 1
    assert "etag" not in response.headers


def test_export_requires_service_token_and_allowed_peer(published):
    path = PATH.format(key="U104")
    assert published.get(path).status_code == 404
    assert published.get(path, headers={"X-Kor-Travel-Forest-Service-Token": "x" * 40}).status_code == 404
    # 같은 토큰이라도 허용 대역 밖 peer는 경로 자체가 없다(lifespan은 이미 위 client가 열었다).
    remote = TestClient(published.app, client=("192.168.1.50", 40000))
    assert remote.get(path, headers=HEADERS).status_code == 404


def test_sheet_flow_uses_the_same_uni_id_for_price_history(published):
    """상세 시트 = 가격 분포 1회 + 가격 이력 1회. 둘 다 같은 오피넷 uni_id를 경로에 그대로 쓴다."""
    # 가격 이력은 성공한 유가 수집 상태가 있어야 200이다(없으면 503 EXPORT_NO_HISTORY + meta).
    _run(published, lambda session: _set_state(session, OPINET_SOURCE, last_success_at=now_utc()))
    history = published.get("/v1/service/exports/fuel-stations/U104/price-history", headers=HEADERS)
    assert history.status_code == 200
    body = history.json()
    assert body["station_key"] == "U104" and {row["product_code"] for row in body["items"]} == {"B027", "D047"}
    assert body["items"] == sorted(body["items"], key=lambda row: row["observed_at"], reverse=True)
    gasoline = published.get("/v1/service/exports/fuel-stations/U104/price-history", headers=HEADERS,
                             params={"product": "B027"}).json()
    assert [row["price"] for row in gasoline["items"]] == [1700]
