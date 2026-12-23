"""공용 PostgreSQL에 여는 접속의 최대치. 값을 바꾸면 docs/runbooks/deployment.md와 Manager의 접속 예산 문서를 함께 고친다."""

from __future__ import annotations

from app.core import ops_console, ops_live
from app.db.session import create_engine_and_session_factory

URL = "postgresql+asyncpg://user:pw@db.invalid/forest"
#: 운영 콘솔 leader가 pool 밖에서 여는 세션 하나.
LEADER = 1
#: 공용 Dagster가 forest 실행을 한 번에 하나만 돌린다(Manager 설정).
CONCURRENT_RUNS = 1
#: 코드 서버가 수집 부하를 적을 때 여는 접속(pool 없음).
LOAD_SAMPLER = 1


async def test_the_most_connections_forest_can_open(monkeypatch) -> None:
    monkeypatch.delenv("KOR_TRAVEL_FOREST_TEST_DATABASE", raising=False)
    engines = {
        "api": create_engine_and_session_factory(URL)[0],
        "collector": create_engine_and_session_factory(URL, collector=True)[0],
        "ops": ops_console.ops_engine(URL, application_name="test", pool_size=ops_live.OPS_POOL_SIZE,
                                      max_overflow=ops_live.OPS_MAX_OVERFLOW),
        "telemetry": ops_console.telemetry_engine(URL),
    }
    limit = {name: engine.pool.size() + engine.pool._max_overflow for name, engine in engines.items()}
    for engine in engines.values():
        await engine.dispose()
    assert limit == {"api": 5, "collector": 2, "ops": 4, "telemetry": 1}
    backend = limit["api"] + limit["ops"] + LEADER
    run = limit["collector"] + limit["telemetry"]
    recovery_sensor = limit["collector"]
    assert backend + CONCURRENT_RUNS * run + recovery_sensor + LOAD_SAMPLER == 16
