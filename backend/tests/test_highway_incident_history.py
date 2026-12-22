"""고속도로 돌발 상태 이력의 페이지와 마지막 확인 시각."""

from datetime import datetime, timedelta

from app.core.time_utils import now_utc
from app.models import HighwayIncidentSnapshot
from incident_fixtures import seed_incident_history


def test_history_limits_after_filter_and_preserves_previous_states(client):
    now = now_utc()
    first, changed = now - timedelta(hours=2), now - timedelta(hours=1)

    async def seed():
        async with client.app.state.session_factory() as db:
            def row(key, at, route="01"):
                return dict(source="test", identity_key=key, observed_at=at, collected_at=at, route_no=route)

            await seed_incident_history(db, [
                row("expired", now - timedelta(days=2)), row("event", first),
                {**row("event", changed), "collected_at": now}, row("other", now, "02"),
            ])
            db.add(HighwayIncidentSnapshot(**row("orphan", changed)))
            await db.commit()

    client.portal.call(seed)
    url = "/v1/forest/highways/incidents"
    response = client.get(url, params={"route_no": " 01 ", "limit": 2})
    assert response.status_code == 200
    assert response.json()["route_no"] == "01"
    items = response.json()["items"]
    assert [item["identity_key"] for item in items] == ["orphan", "event"]
    assert [datetime.fromisoformat(item["collected_at"]) for item in items] == [changed, now]
    all_rows = client.get(url).json()["items"]
    assert [item["identity_key"] for item in all_rows] == ["other", "orphan", "event", "event"]
    assert datetime.fromisoformat(all_rows[-1]["collected_at"]) == first


def test_baseline_uses_latest_accepted_receipts_by_time_then_id(client):
    from app.models import RawApiResponse
    from app.services.forest_collection import INCIDENT_ENDPOINT, INCIDENT_SOURCE

    async def check():
        service = client.app.state.forest_collection_service
        async with client.app.state.session_factory() as db:
            now = now_utc()

            def receipt(size, at=now, *, endpoint=INCIDENT_ENDPOINT, status="received"):
                return RawApiResponse(
                    source=INCIDENT_SOURCE, endpoint=endpoint, received_at=at, parse_status=status,
                    status_code=200, body_text="{}", request_params_json={"incident_guard": {"item_count": size}},
                )

            db.add_all([
                *(receipt(size) for size in (1, 310, 320, 330, 340, 350)),
                receipt(2, now - timedelta(minutes=2)), receipt(3, endpoint="other"), receipt(4, status="held"),
            ])
            await db.flush()
            assert await service._highway_success_count(db, INCIDENT_SOURCE) == 330

    client.portal.call(check)
