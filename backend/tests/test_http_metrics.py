"""HTTP 집계의 관리자 권한·격리와 기존 응답 계약."""

from functools import partial
from pathlib import Path

import pytest
from fastapi import APIRouter
from sqlalchemy import delete, insert
from starlette.testclient import TestClient

from app.core import ops_live
from app.core.config import Settings
from app.main import create_app

HEADERS = {"x-forest-admin-token": "test-secret-" * 4}
PATH = "/v1/ops/metrics"


def application(database_url="sqlite+aiosqlite:///:memory:", **kwargs):
    settings = Settings(_env_file=None, database_url=database_url,
                        forest_admin_write_token=HEADERS["x-forest-admin-token"], **kwargs)
    return create_app(settings)


def test_metrics_opt_in_preserves_openapi(monkeypatch):
    monkeypatch.delenv("PROMETHEUS_METRICS_ENABLED", raising=False)
    default = application()
    assert TestClient(default).get(PATH, headers=HEADERS).status_code == 404
    monkeypatch.setenv("PROMETHEUS_METRICS_ENABLED", "true")
    enabled = application()
    assert TestClient(enabled).get(PATH, headers=HEADERS).status_code == 200
    assert enabled.openapi() == default.openapi()
    assert PATH not in enabled.openapi()["paths"]


@pytest.mark.parametrize("scopes", [{"ops:read"}, {"ops:metrics"}])
def test_metrics_require_admin_token_and_both_scopes(monkeypatch, scopes):
    client = TestClient(application(prometheus_metrics_enabled=True))
    assert client.get("/metrics").status_code == 404
    assert client.get(PATH).status_code == 404
    assert client.get(PATH, headers={"x-forest-admin-token": "bad"}).status_code == 404
    monkeypatch.setattr(ops_live, "ADMIN_SCOPES", frozenset(scopes))
    denied = client.get(PATH, headers=HEADERS)
    assert denied.status_code == 403
    assert "forest_http" not in denied.text


def test_app_local_samples_normalize_routes_and_preserve_response():
    app = application(prometheus_metrics_enabled=True)
    router = APIRouter()

    @router.get("/item/{item_id}")
    async def item(item_id: str):
        return {"id": item_id}

    @router.get("/error")
    async def error():
        raise ValueError("secret-error")

    app.include_router(router, prefix="/sample")
    client = TestClient(app, raise_server_exceptions=False)
    for value in ("secret-first", "secret-second"):
        response = client.get(f"/sample/item/{value}?access_token=secret-param")
        assert response.json() == {"id": value}
        assert "server-timing" in response.headers
    assert client.request("CUSTOM", "/secret-path").status_code == 404
    assert client.get("/sample/error").status_code == 500
    scrape = client.get(PATH, headers=HEADERS)
    assert scrape.status_code == 200
    assert scrape.headers["content-type"].startswith("text/plain; version=0.0.4")
    assert scrape.headers["cache-control"] == "no-store"
    text = scrape.text
    labels = '{method="GET",route="/sample/item/{item_id}",status="200"}'
    assert f"forest_http_requests_total{labels} 2" in text
    assert f"forest_http_request_duration_seconds_count{labels} 2" in text
    assert f"forest_http_request_duration_seconds_sum{labels} " in text
    assert '{method="other",route="__unmatched__",status="404"} 1' in text
    assert '{method="GET",route="/sample/error",status="500"} 1' in text
    assert "secret-" not in text and "CUSTOM" not in text
    # 수명 주기 없이 만든 앱은 DB 읽기 오류만 늘고 자기 경로의 HTTP 표본은 늘지 않는다.
    again = client.get(PATH, headers=HEADERS).text
    assert again.split("# TYPE forest_metrics_errors_total")[0] == text.split("# TYPE forest_metrics_errors_total")[0]
    other = TestClient(application(prometheus_metrics_enabled=True))
    assert "/sample" not in other.get(PATH, headers=HEADERS).text


SCRAPE_TOKEN = "only-for-prometheus-" * 2
BEARER = {"Authorization": f"Bearer {SCRAPE_TOKEN}"}


def test_scrape_bearer_only_exact_get_preserves_admin_roles(monkeypatch):
    monkeypatch.setenv("FOREST_METRICS_TOKEN", SCRAPE_TOKEN)
    assert TestClient(application()).get(PATH, headers=BEARER).status_code == 404
    client = TestClient(application(prometheus_metrics_enabled=True, forest_admin_roles_required=True))
    assert client.get(PATH, headers=BEARER).status_code == 200
    assert client.get(PATH, headers=HEADERS).status_code == 403
    viewer = {**HEADERS, "x-forest-admin-roles": "viewer"}
    assert client.get(PATH, headers=viewer).status_code == 200
    assert client.get(PATH, headers={**viewer, **BEARER}).status_code == 404
    assert client.get(PATH, headers=list(BEARER.items()) * 2).status_code == 404
    for target in (PATH + "/", "/v1/ops/capabilities", "/v1/admin/settings"):
        assert client.get(target, headers=BEARER, follow_redirects=False).status_code == 404
    assert client.post(PATH, headers=BEARER).status_code == 404
    bad = client.get(PATH, headers={"Authorization": "Bearer wrong"})
    assert bad.status_code == 401 and bad.headers["www-authenticate"] == "Bearer"
    assert SCRAPE_TOKEN not in bad.text


@pytest.mark.parametrize("token", [None, "a" * 31, "a " * 32, "한" * 32, *HEADERS.values()])
def test_unusable_scrape_token_fails_closed(token):
    client = TestClient(application(prometheus_metrics_enabled=True, forest_metrics_token=token))
    value = token if token and token.isascii() else SCRAPE_TOKEN
    assert client.get(PATH, headers={"Authorization": f"Bearer {value}"}).status_code == 404
    assert client.get(PATH, headers=HEADERS).status_code == 200


def test_scrape_token_is_redacted():
    from app.core.ops_console import configured_secrets

    settings = Settings(_env_file=None, forest_metrics_token=SCRAPE_TOKEN)
    assert SCRAPE_TOKEN not in repr(settings)
    assert "forest_metrics_token" not in settings.model_dump()
    assert SCRAPE_TOKEN in configured_secrets(settings)


SOURCE = "krforest_recreation_forests"
EXPORT_TOKEN = "only-for-exports-" * 3
EXPORT_ROUTE = "/v1/service/exports/source-features/{dataset}"
EXPORTS = {"forest_service_export_token": EXPORT_TOKEN, "trusted_hosts_csv": "testserver"}


def export(client, dataset):
    return client.get(EXPORT_ROUTE.format(dataset=dataset), headers={"x-kor-travel-forest-service-token": EXPORT_TOKEN})


def test_scrape_source_and_secret_state(monkeypatch, tmp_path):
    from datetime import timedelta

    from kortravelcommon.testing.prometheus import (
        assert_counter_preinitialized,
        assert_rules_metrics_exposed,
    )

    from app.core import http_metrics
    from app.core.time_utils import now_utc
    from app.models import ForestCollectionState, SourceFeature, SourceFeatureSupplement, runtime_settings
    from app.service_exports import reference_stale_after

    app = application(f"sqlite+aiosqlite:///{tmp_path / 'metrics.sqlite3'}", prometheus_metrics_enabled=True,
                      forest_metrics_token=SCRAPE_TOKEN, **EXPORTS)
    now = now_utc()
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        initial = client.get(PATH, headers=BEARER).text
        assert "forest_source_states 0" in initial
        assert "forest_source_last_success_age_seconds{" not in initial
        assert_counter_preinitialized(initial, "forest_metrics_errors_total",
                                      {"operation": ["source_freshness", "source_links"]})
        for code in ("SECRET_KEY_MISSING", "SECRET_DECRYPT_FAILED", "PROVIDER_KEYS_NOT_LOADED"):
            assert f'forest_secret_unreadable{{code="{code}"}} 0' in initial

        async def seed():
            async with app.state.session_factory.begin() as session:
                session.add(ForestCollectionState(
                    source=SOURCE, last_success_at=now - timedelta(hours=17),
                    last_started_at=now - timedelta(hours=1), last_error="private-error", updated_at=now,
                ))
                # 한 번도 성공하지 않은 원천과 등록하지 않은 원천은 나이가 없다.
                session.add_all([ForestCollectionState(source="krmount_courses", updated_at=now),
                                 ForestCollectionState(source="unknown", last_success_at=now, updated_at=now)])
                session.add_all([SourceFeature(
                    id=number, source=source, source_entity_id=str(number), name="이름", attributes_json={}, raw_item_json={}, raw_payload_hash="x",
                    content_hash="x", revision=1, first_seen_at=now, last_seen_at=now, changed_at=now) for number, source in (
                        (1, "knps_trails"), (2, "knps_trail_controls"), (3, "knps_trail_controls"))])
                await session.flush()
                session.add_all([SourceFeatureSupplement(supplement_id=number, target_id=1, match=match, created_at=now)
                                 for number, match in ((2, "name"), (3, "trail_unknown"))])
                await session.execute(insert(runtime_settings).values(
                    key="data_go_kr_service_key", ciphertext="gAAAAAprivatedata", hint="HINT",
                    updated_by="private-actor", updated_at=now))
            await app.state.provider_keys.refresh(force=True)

        client.portal.call(seed)
        client.get("/health")
        # 경보가 고르는 `code` 레이블은 아직 받지 않은 보강 자료를 부른 뒤에 생긴다.
        assert export(client, "krforest_gardens").status_code == 503
        monkeypatch.setattr(http_metrics, "now_utc", lambda: now)
        text = client.get(PATH, headers=BEARER).text
        root = Path(__file__).resolve().parents[2]
        if not (Path(__file__).resolve().parents[1] / "compose-contract").is_dir():  # backend 전용 이미지에는 저장소 루트가 없다.
            assert 'route="/health"' in text
            assert_rules_metrics_exposed(root / "deploy/prometheus/alerts.yml", text)
        assert "forest_source_states 1" in text
        assert 'forest_source_links{source="knps_trail_controls",match="name"} 1' in text
        assert 'forest_source_links{source="knps_trail_controls",match="trail_unknown"} 1' in text
        assert f'forest_source_last_success_age_seconds{{source="{SOURCE}"}} 61200' in text
        assert f'forest_source_last_attempt_failed{{source="{SOURCE}"}} 1' in text
        limit = int(reference_stale_after(SOURCE).total_seconds())
        assert f'forest_source_stale_threshold_seconds{{source="{SOURCE}"}} {limit}' in text
        assert 'forest_secret_unreadable{code="SECRET_KEY_MISSING"} 1' in text
        assert not any(v in text for v in ("private", "HINT", "data_go_kr_service_key", SCRAPE_TOKEN))
        monkeypatch.setattr(http_metrics, "now_utc", lambda: now + timedelta(seconds=60))
        assert f'forest_source_last_success_age_seconds{{source="{SOURCE}"}} 61260' in client.get(PATH, headers=BEARER).text


def test_only_added_datasets_not_collected_yet_are_told_apart(tmp_path):
    """켜기 전의 보강 자료를 부른 503만 `code`가 붙는다. 원래 있던 자료가 비었으면 빈 DB일 수 있어 서버 오류로 남는다."""
    from app.core.time_utils import now_utc
    from app.models import ForestCollectionState

    app = application(f"sqlite+aiosqlite:///{tmp_path / 'metrics.sqlite3'}", prometheus_metrics_enabled=True,
                      forest_metrics_token=SCRAPE_TOKEN, **EXPORTS)

    def count(text, status, extra=""):
        found = [line.rsplit(" ", 1)[1] for line in text.splitlines()
                 if line.startswith(f'forest_http_requests_total{{method="GET",route="{EXPORT_ROUTE}",status="{status}"{extra}}} ')]
        return int(found[0]) if found else 0

    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        added, known = export(client, "knps_trail_controls"), export(client, SOURCE)
        assert added.status_code == known.status_code == 503
        assert added.json()["code"] == known.json()["code"] == "EXPORT_NO_HISTORY"
        text = client.get(PATH, headers=BEARER).text
        assert count(text, 503, ',code="EXPORT_NO_HISTORY"') == 1 and count(text, 503) == 1

        async def old_success():
            async with app.state.session_factory.begin() as session:
                session.add(ForestCollectionState(source="knps_trail_controls", last_success_at=now_utc().replace(year=2020), updated_at=now_utc()))

        # 한 번 받은 뒤 낡은 것은 고장이므로 보강 자료라도 서버 오류로 센다.
        client.portal.call(old_success)
        assert export(client, "knps_trail_controls").json()["code"] == "EXPORT_SOURCE_NOT_CURRENT"
        text = client.get(PATH, headers=BEARER).text
        assert count(text, 503, ',code="EXPORT_NO_HISTORY"') == 1 and count(text, 503) == 2


def test_independent_scrape_errors_and_recovery(monkeypatch):
    import asyncio

    from app.core import http_metrics

    async def timeout(*args):
        await asyncio.sleep(5)

    async def broken(*args):
        raise RuntimeError("private-error")

    app = application(prometheus_metrics_enabled=True, forest_metrics_token=SCRAPE_TOKEN)
    with TestClient(app) as client:
        with monkeypatch.context() as m:
            m.setattr(http_metrics, "_READ_TIMEOUT_SECONDS", 1.0)
            m.setitem(http_metrics._READS, "source_freshness", timeout)
            assert client.get(PATH, headers={"Authorization": "Bearer wrong"}).status_code == 401
            text = client.get(PATH, headers=BEARER).text
            assert 'forest_metrics_errors_total{operation="source_freshness"} 1' in text
            assert "forest_source_states" not in text
            assert 'forest_secret_unreadable{code="SECRET_DECRYPT_FAILED"} 0' in text
        monkeypatch.setattr(app.state.provider_keys, "_read", broken)
        client.portal.call(partial(app.state.provider_keys.refresh, force=True))
        text = client.get(PATH, headers=BEARER).text
        # 한 번 읽은 뒤의 실패는 마지막 값을 쓰므로 고장으로 세지 않는다.
        assert "forest_source_states 0" in text
        assert 'forest_secret_unreadable{code="PROVIDER_KEYS_NOT_LOADED"} 0' in text and "private-error" not in text


def test_decrypt_failure_and_recovery(tmp_path):
    from cryptography.fernet import Fernet

    from app.core.time_utils import now_utc
    from app.models import runtime_settings

    # 메모리 SQLite는 연결 하나를 나눠 써서, 뒤에서 도는 키 읽기가 끝날 때 여기서 쓰던 행까지 되돌린다.
    app = application(f"sqlite+aiosqlite:///{tmp_path / 'metrics.sqlite3'}", prometheus_metrics_enabled=True,
                      forest_metrics_token=SCRAPE_TOKEN, forest_credential_encryption_key=Fernet.generate_key().decode())

    async def update(broken):
        async with app.state.session_factory.begin() as session:
            if broken:
                await session.execute(insert(runtime_settings).values(
                    key="data_go_kr_service_key", ciphertext="gAAAAAprivatedata", hint="HINT",
                    updated_by="private-actor", updated_at=now_utc()))
            else:
                await session.execute(delete(runtime_settings))
        await app.state.provider_keys.refresh(force=True)

    with TestClient(app) as client:
        for broken in (True, False):
            client.portal.call(update, broken)
            text = client.get(PATH, headers=BEARER).text
            assert f'forest_secret_unreadable{{code="SECRET_DECRYPT_FAILED"}} {int(broken)}' in text
            assert 'forest_secret_unreadable{code="SECRET_KEY_MISSING"} 0' in text
            assert not any(v in text for v in ("private", "HINT", "data_go_kr_service_key"))


def test_metrics_refuses_the_export_token():
    app = application(prometheus_metrics_enabled=True, forest_metrics_token=SCRAPE_TOKEN,
                      forest_service_export_token=SCRAPE_TOKEN)
    assert TestClient(app).get(PATH, headers=BEARER).status_code == 404


def test_metrics_compose_only_backend_opt_in():
    import yaml

    backend = Path(__file__).resolve().parents[1]
    root = backend / "compose-contract"
    if not root.is_dir():
        root = backend.parent
    base = ("docker-compose.yml", "docker-compose.shared.yml")
    for filename in (*base, "docker-compose.forest-admin.yml"):
        text = (root / filename).read_text()
        services = yaml.load(text, Loader=yaml.BaseLoader)["services"]
        for name, default in (("PROMETHEUS_METRICS_ENABLED", "false"), ("FOREST_METRICS_TOKEN", "")):
            if filename in base:
                assert services["backend"]["environment"][name] == "${" + name + ":-" + default + "}"
                assert text.count(name) == 2
            else:
                assert name not in text


def test_scrape_needs_explicit_destination_host_even_with_bearer():
    host = "192.0.2.42"
    headers = {**BEARER, "Host": f"{host}:12402"}
    opts = {"prometheus_metrics_enabled": True, "forest_metrics_token": SCRAPE_TOKEN}
    denied = TestClient(application(**opts))
    assert denied.get(PATH, headers=headers).status_code == 400
    allowed = TestClient(application(trusted_hosts_csv=f"localhost,{host}", **opts))
    assert allowed.get(PATH, headers=headers).status_code == 200
    assert allowed.get(PATH, headers={"Host": host}).status_code == 404
    assert allowed.get(PATH, headers={**BEARER, "Host": "other.invalid"}).status_code == 400


def test_metric_route_is_escaped_once_for_counter_and_summary():
    from app.core.http_metrics import HttpMetrics

    metrics = HttpMetrics()
    metrics._samples[("GET", '/quote"/slash\\line\nother', 200, "")] = (1, 0.25)
    body = metrics.render()
    assert body.count(r'route="/quote\"/slash\\line\nother"') == 3
    assert "\nother" not in body
