import asyncio
from contextvars import ContextVar
from datetime import date

import pytest
from app.core.conditional import matches_export_etag
from app.core.config import Settings
from app.core.read_timing import _current
from app.services.flight_status import FlightStatusService
from kortravelcommon.web.timing_context import RequestTiming, current_timing


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, False),
        ("*", True),
        ("W/*", False),
        (' "other", W/* ', False),
        ('W/*, "abc"', True),
        ('W/"abc"', True),
        ('"def", "abc"', True),
        ('W/"ABC"', False),
    ],
)
def test_weak_etag_comparison(value, expected) -> None:
    assert matches_export_etag(value, 'W/"abc"') is expected


@pytest.mark.parametrize("cancel", [True, False])
def test_shared_load_has_its_own_context(monkeypatch, cancel) -> None:
    async def scenario() -> None:
        service = FlightStatusService(Settings(data_go_kr_service_key=None))
        started = asyncio.Event()
        release = asyncio.Event()
        caller = ContextVar("caller", default=None)
        owner = RequestTiming()
        follower = RequestTiming()
        calls = []

        async def refresh(code, day):
            calls.append((caller.get(), current_timing()))
            started.set()
            await release.wait()
            return {"status": "ok"}

        monkeypatch.setattr(service, "_refresh", refresh)

        async def read(timing):
            _current.set(timing)
            caller.set("private")
            return await service.get_status("PUS", date(2026, 5, 17))

        one = asyncio.create_task(read(owner))
        await asyncio.wait_for(started.wait(), 2)
        two = asyncio.create_task(read(follower))
        await asyncio.sleep(0)
        if cancel:
            one.cancel()
            with pytest.raises(asyncio.CancelledError):
                await one
        release.set()
        assert await two == {"status": "ok"}
        if not cancel:
            assert await one == {"status": "ok"}
        assert len(calls) == 1
        assert calls[0][0] is None
        assert calls[0][1] is not None and calls[0][1] is not owner
        assert (owner.cache_loads, owner.cache_waits) == (1, 0)
        assert (follower.cache_loads, follower.cache_waits) == (0, 1)
        assert not service._inflight

    asyncio.run(scenario())


def test_common_headers_preserve_public_policy(client) -> None:
    for scheme in ("http", "https"):
        response = client.get("/absent", headers={"x-forwarded-proto": scheme})
        assert response.status_code == 404
        assert response.headers["permissions-policy"] == "camera=(), microphone=(), geolocation=()"
        assert response.headers["x-content-type-options"] == "nosniff"
        assert "content-security-policy" not in response.headers
        assert ("strict-transport-security" in response.headers) == (scheme == "https")
