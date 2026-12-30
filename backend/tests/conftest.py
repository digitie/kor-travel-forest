from __future__ import annotations

import asyncio
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.config import Settings
from app.db.session import create_engine_and_session_factory
from app.main import create_app


ADMIN_TOKEN = "a" * 40
MAP_TOKEN = "forest-map-only-" + "ab42" * 8
MAP_HEADERS = {"X-Kor-Travel-Forest-Map-Token": MAP_TOKEN}
ADMIN_HEADERS = {"x-forest-admin-token": ADMIN_TOKEN}


def plain_problem(response) -> dict:
    """모든 오류에 붙는 요청 번호와 빈 `errors`를 확인하고 나머지 칸만 준다."""
    body = response.json()
    assert body.pop("request_id") == response.headers["x-request-id"] and body.pop("errors") == []
    return body


@pytest.fixture
def test_settings(tmp_path: Path) -> Settings:
    force_temp_sqlite = os.getenv("KOR_TRAVEL_FOREST_TEST_SQLITE_TEMP") == "1"
    # 테스트는 운영 DATABASE_URL을 절대 상속하지 않는다. PostgreSQL 통합 검증은
    # TEST_DATABASE_URL과 명시적인 안전 표지를 함께 준 경우에만 허용한다.
    database_url = None if force_temp_sqlite else os.getenv("TEST_DATABASE_URL")
    if not database_url:
        database_url = f"sqlite+aiosqlite:///{tmp_path / 'test.sqlite3'}"
    if database_url.startswith(("postgres://", "postgresql://", "postgresql+asyncpg://")):
        if os.getenv("KOR_TRAVEL_FOREST_TEST_DATABASE") != "1":
            raise RuntimeError("PostgreSQL 테스트에는 KOR_TRAVEL_FOREST_TEST_DATABASE=1이 필요합니다.")
        engine, _session_factory = create_engine_and_session_factory(database_url)

        async def reset_postgres() -> None:
            async with engine.begin() as connection:
                await connection.execute(
                    text(
                        "TRUNCATE TABLE place_lists, place_ids, source_features, source_fetch_pages, forest_collection_states, raw_api_responses, "
                        "collection_runs, runtime_settings, runtime_setting_audits, admin_auth_events, public_api_keys "
                        "RESTART IDENTITY CASCADE"
                    )
                )
            await engine.dispose()

        asyncio.run(reset_postgres())
    return Settings(
        database_url=database_url,
        enable_scheduler=False,
        forest_admin_write_token=ADMIN_TOKEN,
        forest_map_read_credential=MAP_TOKEN,
        data_go_kr_service_key=None,
        cors_origins_csv="http://localhost:3000",
        # 운영 콘솔 관측 기록은 tests/test_ops_console.py가 직접 켠다(다른 시험이 root logger·httpx 훅을 공유하지 않게).
        ops_telemetry_enabled=False,
    )


@pytest.fixture
def client(test_settings: Settings) -> TestClient:
    app = create_app(test_settings)
    with TestClient(app) as test_client:
        yield test_client
