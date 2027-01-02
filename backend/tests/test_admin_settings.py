"""관리자 설정(외부 API 키, 로그인 기록)의 회귀 시험.

키를 저장하고 읽는 규칙은 공용 계약 시험이 본다. 여기서는 forest의 표와 감사 기록으로 그 시험을 돌리고, 관리 API의 문,
수집에 키를 넘기는 길, 로그인 기록을 본다.
"""

from __future__ import annotations

import asyncio
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from kortravelcommon.provider_keys import AsyncProviderKeys, ProviderKey, ProviderKeys
from kortravelcommon.secrets import SecretCipher
from kortravelcommon.testing.provider_keys import PROVIDER_KEY_CASES, run_provider_key_case
from sqlalchemy import func, select

from app.core.config import Settings
from app.dagster import definitions
from app.db.session import create_engine_and_session_factory, create_sync_engine, init_database
from app.main import create_app
from app.models import RuntimeSettingAudit, runtime_settings
from app.services import provider_keys
from app.services.provider_keys import DATA_GO_KR
from app.services.source_features import DATASETS

TOKEN = "a" * 40
HEADERS = {"x-forest-admin-token": TOKEN, "x-forest-admin-actor": "ops-admin"}
ENV_KEY = "env-public-key-0001"
SAVED_KEY = "db-public-key-9876"
#: 시험용 암호화 키(프로세스마다 새로).
CIPHER_KEY = SecretCipher.generate_key()


def _settings(tmp_path: Path, **overrides) -> Settings:
    values = {
        "database_url": f"sqlite+aiosqlite:///{tmp_path / 'settings.sqlite3'}",
        "enable_scheduler": False,
        "data_go_kr_service_key": ENV_KEY,
        "forest_admin_write_token": TOKEN,
        "ops_telemetry_enabled": False,
        "forest_credential_encryption_key": CIPHER_KEY,
    }
    values.update(overrides)
    return Settings(**values)


def _save(client: TestClient, value: str | None):
    return client.patch("/v1/admin/settings", headers=HEADERS, json={"provider_keys": {DATA_GO_KR: value}})


def _audits(client: TestClient) -> list[tuple[str | None, str, dict]]:
    async def read():
        async with client.app.state.session_factory() as session:
            rows = await session.scalars(select(RuntimeSettingAudit).order_by(RuntimeSettingAudit.id))
            return [(row.actor, row.action, row.payload) for row in rows]

    return client.portal.call(read)


@pytest.mark.parametrize("case", PROVIDER_KEY_CASES, ids=lambda case: case.__name__)
@pytest.mark.parametrize("store", [AsyncProviderKeys, ProviderKeys], ids=["api", "worker"])
def test_shared_key_contract(test_settings: Settings, store: type, case) -> None:
    """API(비동기)와 Dagster(동기)가 쓰는 저장소를 forest의 표, 접속, 감사 기록으로 돌린다."""
    names = (DATA_GO_KR, "second_test_key")
    url = test_settings.database_url
    if url.startswith("sqlite"):
        if case.__name__ == "concurrent_writers_never_mix_values":
            pytest.skip("PostgreSQL 전용: SQLite에는 행 잠금이 없다")
        if case.__name__ == "values_never_leak" and store is AsyncProviderKeys:
            pytest.skip("PostgreSQL 전용: aiosqlite가 DEBUG 기록에 바인드 값을 적는다")

    def make(encryption_key, environment):
        api = store is AsyncProviderKeys
        return store(
            create_engine_and_session_factory(url)[0] if api else create_sync_engine(url), runtime_settings,
            [ProviderKey(name, "시험용", name.upper()) for name in names], environment=environment.get,
            audit=provider_keys._record if api else provider_keys._record_sync,
            cipher=SecretCipher.from_value(encryption_key, required=False))

    async def prepare() -> None:
        engine, _factory = create_engine_and_session_factory(url)
        await init_database(engine)
        await engine.dispose()

    def audit_count() -> int:
        engine = create_sync_engine(url)
        with closing(engine.connect()) as connection:
            return connection.scalar(select(func.count()).select_from(RuntimeSettingAudit))

    asyncio.run(prepare())
    run_provider_key_case(case, make, names=names, audit_count=audit_count)


def test_saved_key_applies_to_the_api_and_is_audited_without_the_value(tmp_path: Path) -> None:
    with TestClient(create_app(_settings(tmp_path))) as client:
        [before, _vworld] = client.get("/v1/admin/settings", headers=HEADERS).json()["provider_keys"]
        assert (before["key"], before["source"], before["env_var"]) == (DATA_GO_KR, "env", "DATA_GO_KR_SERVICE_KEY")
        saved = _save(client, SAVED_KEY)
        assert saved.status_code == 200 and SAVED_KEY not in saved.text
        [item, _vworld] = saved.json()["provider_keys"]
        assert (item["source"], item["status"]["hint"], item["updated_by"]) == ("db", "9876", "ops-admin")
        assert client.app.state.provider_keys.peek(DATA_GO_KR) == SAVED_KEY
        [cleared, _vworld] = _save(client, None).json()["provider_keys"]
        assert cleared["source"] == "env"
        assert _audits(client) == [
            ("ops-admin", "provider_key.set", {"key": DATA_GO_KR}),
            ("ops-admin", "provider_key.clear", {"key": DATA_GO_KR}),
        ]


def test_rejected_requests_have_a_code_and_never_echo_the_value(tmp_path: Path) -> None:
    with TestClient(create_app(_settings(tmp_path, forest_credential_encryption_key=None))) as client:
        assert client.get("/v1/admin/settings", headers=HEADERS).json()["writable"] is False
        closed = _save(client, SAVED_KEY)
        assert (closed.status_code, closed.json()["code"]) == (503, "SECRET_KEY_MISSING")
        assert "FOREST_CREDENTIAL_ENCRYPTION_KEY" in closed.json()["detail"]
        # 이름을 잘못 적거나 형식이 틀려도 보낸 값이 응답에 실리지 않는다.
        for body in ({"provider_keys": {"forest_admin_write_token": SAVED_KEY}}, {"provider_key": {DATA_GO_KR: SAVED_KEY}}):
            wrong = client.patch("/v1/admin/settings", headers=HEADERS, json=body)
            assert wrong.status_code == 422 and SAVED_KEY not in wrong.text, body
        assert SAVED_KEY not in closed.text and _audits(client) == []


def test_unreadable_key_stops_only_the_collections_that_need_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """저장한 키를 풀지 못하면 환경 설정으로 대신하지 않는다. 키를 쓰지 않는 수집은 키 저장소를 보지 않는다."""
    with TestClient(create_app(_settings(tmp_path))) as client:
        assert _save(client, SAVED_KEY).status_code == 200
    needs = next(item for item in DATASETS.values() if item.needs_service_key)
    free = next(item for item in DATASETS.values() if not item.needs_service_key)

    worker = _settings(tmp_path)
    monkeypatch.setattr(definitions, "get_settings", lambda: worker)
    assert definitions._settings(needs).data_go_kr_service_key == SAVED_KEY
    assert {ENV_KEY, SAVED_KEY} <= set(definitions._secret_forms())

    worker = _settings(tmp_path, forest_credential_encryption_key=SecretCipher.generate_key())
    assert definitions._settings(needs).data_go_kr_service_key is None
    monkeypatch.setattr(definitions, "worker_keys", lambda _settings: pytest.fail("키를 읽지 않아야 합니다"))
    assert definitions._settings(free) is worker


@pytest.mark.parametrize("token, headers", [
    (None, HEADERS),
    ("short", {**HEADERS, "x-forest-admin-token": "short"}),
    (TOKEN, {}),
    (TOKEN, {**HEADERS, "x-forest-admin-token": "b" * 40}),
])
def test_settings_routes_fail_closed(tmp_path: Path, token: str | None, headers: dict[str, str]) -> None:
    with TestClient(create_app(_settings(tmp_path, forest_admin_write_token=token))) as client:
        for method, path, body in (
            ("GET", "/v1/admin/settings", None),
            ("PATCH", "/v1/admin/settings", {"provider_keys": {DATA_GO_KR: SAVED_KEY}}),
            ("GET", "/v1/admin/auth-events", None),
            ("POST", "/v1/admin/auth-events", {"type": "login", "outcome": "success"}),
        ):
            response = client.request(method, path, headers=headers, json=body)
            assert response.status_code == 404, (method, path, response.text)
        assert client.app.state.provider_keys.peek(DATA_GO_KR) == ENV_KEY


def test_auth_events_record_and_page_newest_first(tmp_path: Path) -> None:
    with TestClient(create_app(_settings(tmp_path))) as client:
        bodies = [
            {"type": "login", "outcome": "failure", "username": "admin", "reason": "invalid_credentials",
             "client": "203.0.113.7"},
            {"type": "login", "outcome": "success", "username": "admin", "client": "203.0.113.7"},
            {"type": "logout", "outcome": "success", "username": "admin"},
        ]
        for body in bodies:
            created = client.post("/v1/admin/auth-events", headers=HEADERS, json=body)
            assert created.status_code == 201, created.text
            assert created.json()["at"].endswith("Z")
            assert isinstance(created.json()["id"], str)

        first = client.get("/v1/admin/auth-events", headers=HEADERS, params={"limit": 2})
        assert first.status_code == 200
        page = first.json()
        assert [(item["type"], item["outcome"]) for item in page["items"]] == [("logout", "success"),
                                                                                ("login", "success")]
        assert page["items"][0]["reason"] is None and page["items"][0]["client"] is None
        second = client.get("/v1/admin/auth-events", headers=HEADERS,
                            params={"limit": 2, "before_id": page["next_before_id"]}).json()
        assert [item["reason"] for item in second["items"]] == ["invalid_credentials"]
        assert second["items"][0]["client"] == "203.0.113.7"
        assert second["next_before_id"] is None

        for invalid in (
            {"type": "signup", "outcome": "success"},
            {"type": "login", "outcome": "maybe"},
            {"type": "login", "outcome": "failure", "reason": "Bad Reason!"},
            {"type": "login", "outcome": "failure", "username": "a\nb"},
            {"type": "login", "outcome": "success", "at": "2026-01-01T00:00:00Z"},
        ):
            assert client.post("/v1/admin/auth-events", headers=HEADERS, json=invalid).status_code == 422, invalid


def test_auth_event_retention_prunes_old_rows(tmp_path: Path) -> None:
    from datetime import timedelta

    from app.core.time_utils import now_utc
    from app.models import AdminAuthEvent

    with TestClient(create_app(_settings(tmp_path, admin_auth_event_retention_days=30))) as client:
        async def seed_old() -> None:
            async with client.app.state.session_factory() as session:
                session.add(AdminAuthEvent(at=now_utc() - timedelta(days=31), event_type="login", outcome="success"))
                session.add(AdminAuthEvent(at=now_utc() - timedelta(days=29), event_type="logout", outcome="success"))
                await session.commit()

        client.portal.call(seed_old)
        assert client.post("/v1/admin/auth-events", headers=HEADERS,
                           json={"type": "login", "outcome": "failure", "reason": "invalid_credentials"}).status_code == 201
        items = client.get("/v1/admin/auth-events", headers=HEADERS).json()["items"]
        assert [(item["type"], item["outcome"]) for item in items] == [("login", "failure"), ("logout", "success")]


def test_invalid_cipher_key_fails_startup_without_leaking() -> None:
    """틀린 key 목록은 "key 없음"으로 넘기지 않고 설정 검증에서 막는다(AC-16). 오류에 key 원문이 없다."""
    from pydantic import ValidationError

    with pytest.raises(ValidationError) as caught:
        Settings(database_url="sqlite+aiosqlite://", forest_credential_encryption_key=f"{CIPHER_KEY},not-a-fernet-key")
    message = str(caught.value)
    assert "FOREST_CREDENTIAL_ENCRYPTION_KEY" in message
    assert CIPHER_KEY not in message and "not-a-fernet-key" not in message
    # 빈 값·공백은 key 없음이다(쓰기만 503).
    assert Settings(database_url="sqlite+aiosqlite://", forest_credential_encryption_key="  ").forest_credential_encryption_key is None
