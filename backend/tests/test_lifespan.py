from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.db.session import ALEMBIC_HEAD
from app.main import create_app


def build_settings(tmp_path: Path, **overrides) -> Settings:
    return Settings(
        **{
            "database_url": f"sqlite+aiosqlite:///{tmp_path / 'test.sqlite3'}",
            "enable_scheduler": False,
            "data_go_kr_service_key": None,
            "use_sample_client_when_no_key": True,
            "cors_origins_csv": "http://localhost:3000",
            **overrides,
        }
    )


def test_database_startup_creates_query_indexes(tmp_path: Path) -> None:
    database_path = tmp_path / "test.sqlite3"
    settings = build_settings(tmp_path, database_url=f"sqlite+aiosqlite:///{database_path}")

    with TestClient(create_app(settings)):
        pass

    with sqlite3.connect(database_path) as connection:
        index_names = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index'"
            )
        }

    assert {
        "ix_raw_api_responses_collection_run_id",
        "ix_raw_api_responses_source_endpoint_received",
        "ix_raw_api_responses_source_received",
        "ix_highway_traffic_statistics_observed",
        "ix_highway_traffic_statistics_route_observed",
        "ix_highway_incidents_statistics_observed",
        "ix_fuel_stations_region",
        "ix_fuel_prices_station_observed",
        "ix_fuel_prices_statistics_priced",
        "ix_forest_collection_states_next_due",
    } <= index_names


def test_postgresql_schema_guard_tracks_alembic_head() -> None:
    """새 migration이 runtime schema guard와 분리되지 않게 한다."""
    backend_root = Path(__file__).resolve().parents[1]
    config = Config(str(backend_root / "alembic.ini"))
    config.set_main_option("script_location", str(backend_root / "alembic"))

    assert ScriptDirectory.from_config(config).get_current_head() == ALEMBIC_HEAD


def test_committed_openapi_schema_includes_bus_routes_and_runtime_errors() -> None:
    schema_path = Path(__file__).resolve().parents[2] / "docs" / "openapi.json"
    if not schema_path.is_file():
        schema_path = Path(__file__).resolve().parents[1] / "compose-contract" / "openapi.json"
    paths = json.loads(schema_path.read_text(encoding="utf-8"))["paths"]

    assert "/v1/forest/bus/terminals" in paths
    assert "/v1/forest/admin/place-locations" in paths
    assert "/v1/forest/admin/place-locations/capability" in paths
    assert "/v1/forest/bus/timetable" in paths
    assert "/v1/forest/rail/timetables" in paths
    assert paths["/v1/forest/rail/timetables"]["get"]["responses"]["200"]["content"]["application/json"]["schema"] == {"$ref": "#/components/schemas/RailTimetableResponse"}
    assert paths["/v1/forest/rail/timetables"]["get"]["responses"]["404"]["content"]["application/problem+json"]["schema"] == {"$ref": "#/components/schemas/ProblemDetails"}
    responses = paths["/v1/forest/bus/timetable"]["get"]["responses"]
    for code in ("404", "429", "502", "503"):
        assert responses[code]["content"]["application/problem+json"]["schema"] == {
            "$ref": "#/components/schemas/ProblemDetails"
        }


def test_committed_openapi_schema_matches_runtime() -> None:
    schema_path = Path(__file__).resolve().parents[2] / "docs" / "openapi.json"
    if not schema_path.is_file():
        schema_path = Path(__file__).resolve().parents[1] / "compose-contract" / "openapi.json"
    committed = json.loads(schema_path.read_text(encoding="utf-8"))
    runtime = create_app(Settings(
        database_url="sqlite+aiosqlite:///:memory:",
        data_go_kr_service_key=None,
        use_sample_client_when_no_key=True,
        enable_api_docs=True,
    )).openapi()
    assert committed == runtime
