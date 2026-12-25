"""`/health`는 프로세스가 살아 있는지만 답한다."""
import asyncio

import httpx

from app.core.config import Settings
from app.main import create_app


def _health_app(tmp_path):
    return create_app(Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'health-only.sqlite3'}",
        enable_scheduler=False, release_sha="health-test",
    ))


def test_health_does_not_touch_the_database(tmp_path):
    """DB가 멈춰도 프로세스가 살아 있으면 200이다. DB는 `/readyz`가 본다."""
    app = _health_app(tmp_path)

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
            response = await client.get("/health")  # 앱을 띄우지 않아 DB 세션을 만들 수 없다.
        assert (response.status_code, response.json()) == (200, {"status": "ok", "release_sha": "health-test"})
    asyncio.run(scenario())


def test_request_validation_problem_hides_raw_input(tmp_path):
    app = _health_app(tmp_path)

    @app.get("/validation-check")
    async def check(count: int):
        return count

    async def scenario():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            response = await client.get("/validation-check?count=private-marker")
        assert response.status_code == 422
        assert response.headers["content-type"].startswith("application/problem+json")
        error = response.json()["detail"][0]
        assert error["loc"] == ["query", "count"]
        assert set(error) == {"loc", "type", "msg"}
        assert "private-marker" not in response.text

    asyncio.run(scenario())
