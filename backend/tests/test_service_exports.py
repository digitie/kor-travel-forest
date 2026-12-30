"""내부 서비스 export `/v1/service/exports/*` (ADR-013)."""

from __future__ import annotations

import asyncio
import re
from datetime import timedelta
from pathlib import Path

import pytest
from app.core.config import Settings
from app.core.time_utils import now_utc
from app.main import create_app
from app.models import ForestCollectionState, SourceFeature
from app.service_exports import reference_stale_after
from app.services.source_feature_identity import make_payload_hash
from app.services.source_features import DATASETS, RECREATION_FORESTS
from fastapi.testclient import TestClient
from sqlalchemy import select

TOKEN = "forest-test-token-Zq7Lw2Xc9Rb4Tn6Vm1"
HEADERS = {"X-Kor-Travel-Forest-Service-Token": TOKEN}
REPO_ROOT = Path(__file__).resolve().parents[2]
_BACKEND_ROOT = Path(__file__).resolve().parents[1]
# Docker 회귀 이미지(`/app/tests`)는 gateway template을 `compose-contract/deploy/`에만 싣는다.
_GATEWAY_ROOT = _BACKEND_ROOT / "compose-contract" if (_BACKEND_ROOT / "compose-contract" / "deploy").is_dir() else REPO_ROOT


SOURCE = RECREATION_FORESTS.key
EXPORT_PATH = f"/v1/service/exports/source-features/{SOURCE}"
LOOPBACK_CLIENT = ("127.0.0.1", 50123)


@pytest.fixture
def export_client(test_settings: Settings):
    test_settings.forest_service_export_token = TOKEN
    test_settings.trusted_hosts_csv = "testserver,pr-api.example.test,127.0.0.1"
    with TestClient(create_app(test_settings), client=LOOPBACK_CLIENT) as client:
        yield client


def _run(client: TestClient, action):
    async def wrapper():
        async with client.app.state.session_factory() as session:
            result = await action(session)
            await session.commit()
            return result
    return asyncio.run(wrapper())


async def _set_state(session, source: str, **values) -> None:
    state = await session.scalar(select(ForestCollectionState).where(ForestCollectionState.source == source))
    if state is None:
        state = ForestCollectionState(source=source, updated_at=now_utc())
        session.add(state)
    for key, value in values.items():
        setattr(state, key, value)


@pytest.mark.parametrize("path", [
    *(f"/v1/service/exports/source-features/{dataset}" for dataset in DATASETS),
    "/v1/service/exports/places?bbox=127,37,128,38", "/v1/service/exports/places/search?q=산림",
    "/v1/service/exports/places/batch?id=6f0c3d0e-5b0f-5c53-9f55-1a7f2a1d7c11",
    "/v1/service/exports/places/containing?latitude=37.6&longitude=127",
])
def test_exports_hide_without_token_or_from_a_remote_peer(test_settings: Settings, path: str) -> None:
    test_settings.forest_service_export_token = TOKEN
    test_settings.trusted_hosts_csv = "testserver,127.0.0.1,localhost"
    app = create_app(test_settings)
    with TestClient(app, client=LOOPBACK_CLIENT) as local:
        assert local.get(path).status_code == 404
        assert local.get(path, headers={"X-Kor-Travel-Forest-Service-Token": "x" * 40}).status_code == 404
        # 같은 토큰이라도 loopback 밖 peer는 닫힌다 — Host 헤더를 loopback으로 꾸며도 마찬가지다
        # (`curl -H 'Host: 127.0.0.1' http://<서버>:12402/...`).
        assert local.get(path, headers=HEADERS).status_code in {200, 503}
    with TestClient(app, client=("192.168.1.50", 40000)) as remote:
        assert remote.get(path, headers=HEADERS).status_code == 404
        assert remote.get(path, headers={**HEADERS, "Host": "127.0.0.1"}).status_code == 404
        assert remote.get(path, headers={**HEADERS, "Host": "localhost"}).status_code == 404
    with TestClient(app, client=("::ffff:192.168.1.50", 40000)) as mapped:
        assert mapped.get(path, headers={**HEADERS, "Host": "127.0.0.1"}).status_code == 404
    with TestClient(app, client=("::ffff:127.0.0.1", 40000)) as mapped_loopback:
        assert mapped_loopback.get(path, headers=HEADERS).status_code in {200, 503}
    # Starlette TestClient 기본 peer("testclient")처럼 IP가 아닌 값도 닫힌다.
    with TestClient(app) as unknown:
        assert unknown.get(path, headers=HEADERS).status_code == 404


def test_allowed_clients_widen_only_by_cidr(test_settings: Settings) -> None:
    """standalone 개발(Map이 docker bridge에서 host.docker.internal로 접속)은 대역을 명시해 연다."""
    test_settings.forest_service_export_token = TOKEN
    test_settings.service_export_allowed_clients_csv = "127.0.0.1/32,172.16.0.0/12"
    app = create_app(test_settings)
    with TestClient(app, client=("172.18.0.5", 40000)) as bridge:
        assert bridge.get(EXPORT_PATH, headers=HEADERS).status_code == 503
    with TestClient(app, client=("192.168.1.50", 40000)) as lan:
        assert lan.get(EXPORT_PATH, headers=HEADERS).status_code == 404
    with pytest.raises(ValueError, match="SERVICE_EXPORT_ALLOWED_CLIENTS_CSV"):
        Settings(service_export_allowed_clients_csv="127.0.0.1,not-a-network")


def test_exports_stay_closed_without_a_token_and_unusable_tokens_stop_the_app(test_settings: Settings) -> None:
    with TestClient(create_app(test_settings), client=LOOPBACK_CLIENT) as client:
        assert client.get(EXPORT_PATH, headers={**HEADERS}).status_code == 404
        assert client.get(EXPORT_PATH, headers={"X-Kor-Travel-Forest-Service-Token": ""}).status_code == 404
    for name in ("forest_service_export_token", "forest_service_export_token_next"):
        with pytest.raises(ValueError, match="too_short") as caught:
            create_app(test_settings.model_copy(update={name: "short-value"}))
        assert "short-value" not in str(caught.value)


def test_current_and_next_tokens_both_open_every_export_while_changing(test_settings: Settings) -> None:
    """토큰을 바꾸는 동안 부르는 쪽이 옛 토큰을 쓰든 새 토큰을 쓰든 끊기지 않는다."""
    new = TOKEN[::-1]
    test_settings.forest_service_export_token, test_settings.forest_service_export_token_next = TOKEN, new
    name = "X-Kor-Travel-Forest-Service-Token"
    with TestClient(create_app(test_settings), client=LOOPBACK_CLIENT) as client:
        for path in (EXPORT_PATH, "/v1/service/exports/places/search?q=산림", "/v1/service/exports/places/lists/6f0c3d0e-5b0f-5c53-9f55-1a7f2a1d7c11"):
            for token in (TOKEN, new):
                answer = client.get(path, headers={name: token})
                assert answer.status_code in {200, 404, 503} and answer.json().get("detail") != "Not Found", (path, answer.text)
            # 앞단과 앱이 서로 다른 값을 볼 수 있어, 헤더가 둘이면 맞는 값이 있어도 막는다.
            assert client.get(path, headers=[(name, TOKEN), (name, new)]).json()["detail"] == "Not Found"
        used = client.app.state.service_token_usage.exposition().decode()
    assert 'forest_service_token_requests_total{key="exports",slot="next"} 3' in used


def test_gateway_requires_consumer_allowlist_for_service_exports() -> None:
    gateway = (_GATEWAY_ROOT / "deploy/forest-admin/api-gateway.conf.template").read_text(encoding="utf-8")
    # 운영 소비자 전용 경로만 예외다. @forest_export_busy는 export limit_conn 거절 전용 named location(외부 URI로 선택되지 않는다).
    assert re.findall(r"^    location (.+?) \{", gateway, re.MULTILINE) == [
        "= /health", "= /readyz", "~ ^/v1/public/(map|search|sources|places/[0-9a-fA-F-]+|trails/[^/]+)$", "^~ /v1/service/exports/", "@forest_export_busy", "@forest_forbidden", "@forest_not_found", "@forest_method_not_allowed", "= /v1/ops/live", "/",
    ]
    export = gateway.split("    location ^~ /v1/service/exports/ {", 1)[1].split("\n    }", 1)[0]
    assert "include /etc/nginx/forest-export-allow.conf;" in export
    assert "limit_except GET { deny all; }" in export
    assert 'proxy_set_header X-Forwarded-For "";' in export
    assert "allow all;" not in export
    assert "location / { return 404; }" in gateway


def make_feature(entity_id: str, *, seen_at, source: str = SOURCE, **values) -> SourceFeature:
    """저장된 원천 항목 한 행. 수집을 거치지 않고 export의 입력만 만든다."""
    raw = values.pop("raw_item_json", {"RCRFRST_NM": entity_id})
    return SourceFeature(**{
        "source": source, "source_entity_id": entity_id, "name": entity_id.split("::")[0], "latitude": 37.5,
        "longitude": 127.0, "attributes_json": {}, "raw_item_json": raw, "raw_payload_hash": make_payload_hash(raw),
        "content_hash": "c" * 32, "revision": 1, "first_seen_at": seen_at, "last_seen_at": seen_at, "changed_at": seen_at,
        **values})


def test_export_pages_follow_the_cursor_to_the_end(export_client: TestClient) -> None:
    async def seed(session) -> None:
        now = now_utc()
        session.add_all([make_feature(name, seen_at=now) for name in ("가::경기도", "나::경기도")])
        session.add(make_feature("은퇴::경기도", seen_at=now, retired_at=now))
        await _set_state(session, SOURCE, last_success_at=now)

    _run(export_client, seed)
    first = export_client.get(EXPORT_PATH, params={"limit": 1}, headers=HEADERS).json()
    assert first["has_more"] is True and first["collection"]["stale"] is False
    assert [item["source_entity_id"] for item in first["items"]] == ["가::경기도"]
    assert first["items"][0]["raw"] == {"RCRFRST_NM": "가::경기도"}
    second = export_client.get(EXPORT_PATH, params={"limit": 1, "cursor": first["next_cursor"]}, headers=HEADERS).json()
    # 사라진 항목은 현재 집합이 아니다.
    assert [item["source_entity_id"] for item in second["items"]] == ["나::경기도"]
    assert second["has_more"] is False and second["next_cursor"] is None
    assert export_client.get(EXPORT_PATH, params={"cursor": "abc"}, headers=HEADERS).status_code == 422


@pytest.mark.parametrize(("when", "hours"), [
    ("2027-04-30T23:59:00+09:00", 12),
    ("2027-05-01T03:59:00+09:00", 12),
    ("2027-05-01T04:00:00+09:00", 3),
    ("2027-10-31T23:59:00+09:00", 3),
    ("2027-11-01T00:00:00+09:00", 12),
])
def test_landslide_export_freshness_at_the_season_boundary(export_client, monkeypatch, when, hours):
    """Map에 내보낼 때 겨울 4시간 주기를 여름 1시간 주기로 오판하지 않는다."""
    from datetime import UTC, datetime

    source = "krforest_landslide_forecast_issues"
    url = f"/v1/service/exports/source-features/{source}"
    now = datetime.fromisoformat(when).astimezone(UTC)
    monkeypatch.setattr("app.service_exports.now_utc", lambda: now)
    for extra in (0, 1):
        applied = now - timedelta(hours=hours, seconds=extra)
        _run(export_client, lambda session, applied=applied: _set_state(
            session, source, last_success_at=applied,
        ))
        response = export_client.get(url, headers=HEADERS)
        if extra:
            assert response.status_code == 503
            assert response.json()["code"] == "EXPORT_SOURCE_NOT_CURRENT"
        else:
            assert response.status_code == 200
            assert response.json()["collection"]["stale"] is False


def test_stale_limit_is_three_collection_intervals() -> None:
    from app.services.source_features import DATASETS

    assert all(reference_stale_after(key) == 3 * dataset.interval_at(now_utc()) for key, dataset in DATASETS.items())


@pytest.mark.parametrize(("state", "code"), [
    (None, "EXPORT_NO_HISTORY"),
    ({"last_success_at": None}, "EXPORT_NO_HISTORY"),
    ({"last_success_at": None, "last_error": "collection_failed"}, "EXPORT_NO_HISTORY"),
    ({"over_limit": True}, "EXPORT_SOURCE_NOT_CURRENT"),
    ({"over_limit": True, "last_error": "collection_failed"}, "EXPORT_SOURCE_NOT_CURRENT"),
])
def test_export_refuses_without_a_current_collection(export_client: TestClient, state, code) -> None:
    """이력 없음과 기준 초과는 503이다. 빈 집합이나 낡은 집합을 현재로 주지 않는다(ADR-013).
    사유는 가산 `code`와 `Retry-After`로 가른다."""
    async def seed(session) -> None:
        if state is None:
            return
        values = dict(state)
        if values.pop("over_limit", False):
            values["last_success_at"] = now_utc() - reference_stale_after(SOURCE) - timedelta(minutes=1)
        await _set_state(session, SOURCE, **values)

    _run(export_client, seed)
    response = export_client.get(EXPORT_PATH, headers=HEADERS)
    assert response.status_code == 503
    body = response.json()
    assert body["code"] == code
    assert body["detail"] == f"{SOURCE} 수집이 최근에 성공하지 않았습니다."
    # 다음 예정을 모르는 상태라 기본값이다(이력 없음 3600초, stale 1800초).
    assert response.headers["retry-after"] == ("3600" if code == "EXPORT_NO_HISTORY" else "1800")


@pytest.mark.parametrize("remaining", [timedelta(days=60), timedelta(minutes=10)])
def test_export_keeps_serving_the_last_success_after_a_failed_attempt(
    export_client: TestClient, remaining: timedelta,
) -> None:
    """마지막 성공이 기준 안이면 그 뒤 시도가 실패해도 마지막 성공 수집의 집합을 200으로 낸다.
    실패 사실은 `last_attempt_failed`로 알리고, `failed`와 `stale`은 false다."""
    success_at = now_utc() - reference_stale_after(SOURCE) + remaining

    async def seed(session) -> None:
        session.add(make_feature("가::경기도", seen_at=success_at))
        await _set_state(session, SOURCE, last_success_at=success_at, last_error="TimeoutError: private detail")

    _run(export_client, seed)
    response = export_client.get(EXPORT_PATH, headers=HEADERS)
    assert response.status_code == 200
    body = response.json()
    assert [item["source_entity_id"] for item in body["items"]] == ["가::경기도"]
    assert body["collection"] == {
        "source": SOURCE, "last_success_at": body["collection"]["last_success_at"], "last_applied_at": body["collection"]["last_success_at"],
        "failed": False, "stale": False, "last_attempt_failed": True, "partially_unread": False,
    }
    assert body["collection"]["last_success_at"] is not None
    # 오류 문구는 내보내지 않는다.
    assert "TimeoutError" not in response.text

    # 성공하면 실패 표시는 걷힌다.
    _run(export_client, lambda session: _set_state(session, SOURCE, last_error=None))
    assert export_client.get(EXPORT_PATH, headers=HEADERS).json()["collection"]["last_attempt_failed"] is False


def test_export_is_not_polluted_by_a_store_that_failed_after_writing(
    export_client: TestClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """저장이 행을 쓴 뒤 실패해도 export는 마지막 성공 집합 그대로다(저장 transaction을 되돌린다)."""
    from dataclasses import replace

    from app.services import source_features
    from app.services.source_feature_types import Fetched
    from test_recreation_forests import ROWS

    def service(rows):
        async def fetch(_context):
            return Fetched(rows)
        return source_features.SourceFeatureCollectionService(
            export_client.app.state.settings, replace(RECREATION_FORESTS, fetch=fetch))

    _run(export_client, lambda session: service(ROWS[:-1]).collect(session))
    before = export_client.get(EXPORT_PATH, headers=HEADERS).json()
    original = source_features.replace_source_features

    async def store_then_fail(session, *args, **kwargs):
        counts = await original(session, *args, **kwargs)  # 행을 실제로 쓴 뒤
        await session.flush()
        assert counts["stored"]
        raise ValueError("deterministic store failure after upsert")

    monkeypatch.setattr(source_features, "replace_source_features", store_then_fail)
    with pytest.raises(ValueError, match="deterministic"):
        _run(export_client, lambda session: service(ROWS[1:]).collect(session))
    after = export_client.get(EXPORT_PATH, headers=HEADERS).json()
    assert after["items"] == before["items"]
    assert after["collection"] == {**before["collection"], "last_attempt_failed": True}
