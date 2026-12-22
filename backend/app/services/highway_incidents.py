"""돌발 사건 읽기 — 사건 행(`highway_incidents`)에 최신 상태 행을 붙인다(ADR-020).

수집은 사건이 다시 보이면 사건 행의 `last_seen_at`만 올리고, 상태가 바뀔 때만 상태 행(`highway_incident_snapshots`)을
새로 넣는다. 그래서 "지금(또는 어느 시각까지) 보이는 사건"은 사건 행의 `last_seen_at`으로 고르고, 응답의 `collected_at`
(마지막 확인 시각)도 사건 행에서 읽는다 — 최신 상태 행의 `collected_at`은 그 상태를 처음 본 시각에 머물러 있다.
"""
from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Select, select

from app.models import HighwayIncident, HighwayIncidentSnapshot

#: 지도·장소 목록이 돌발을 보여 주는 창 — 마지막 확인이 이보다 오래된 사건은 끝난 것으로 본다.
MAP_INCIDENT_WINDOW = timedelta(days=1)


def incident_column(name: str) -> Any:
    """상태 행 열 이름 → 읽을 식. `collected_at`만 사건 행의 마지막 확인 시각이다."""
    if name == "collected_at":
        return HighwayIncident.last_seen_at.label("collected_at")
    return getattr(HighwayIncidentSnapshot, name)


def current_incidents(columns: Sequence[Any], *, since: datetime, until: datetime | None = None) -> Select:
    """마지막 확인이 `since` 이후(그리고 `until` 이하)인 사건마다 최신 상태 행 하나.

    `columns`의 문자열은 `incident_column`으로 바꾸고, 식은 그대로 쓴다.
    """
    statement = (
        select(*(incident_column(column) if isinstance(column, str) else column for column in columns))
        .select_from(HighwayIncidentSnapshot)
        .join(HighwayIncident, HighwayIncident.latest_snapshot_id == HighwayIncidentSnapshot.id)
        .where(HighwayIncident.last_seen_at >= since)
    )
    if until is not None:
        statement = statement.where(HighwayIncident.last_seen_at <= until)
    return statement


def incident_history(*, since: datetime, route_no: str | None, limit: int) -> Select:
    """상태 이력 한 페이지에만 사건의 마지막 확인 시각을 붙인다(ADR-020)."""
    s = HighwayIncidentSnapshot
    history = select(
        s.id, s.source, s.identity_key, s.observed_at, s.collected_at, s.occurred_date,
        s.occurred_time, s.incident_type, s.incident_type_code, s.direction, s.message,
        s.point_name, s.route_no, s.route_name, s.process_status, s.process_status_code,
        s.latitude, s.longitude, s.congestion_length, s.series_no,
    ).where(s.observed_at >= since)
    if route_no is not None:
        history = history.where(s.route_no == route_no)
    page = history.order_by(s.observed_at.desc(), s.id.desc()).limit(limit).subquery()
    # 사건 PK로 한 건만 찾는다. 이전 상태나 사건 행이 없는 이력은 자체 collected_at을 쓴다.
    last_seen = select(HighwayIncident.last_seen_at).where(
        HighwayIncident.source == page.c.source,
        HighwayIncident.identity_key == page.c.identity_key,
        HighwayIncident.latest_snapshot_id == page.c.id,
    ).scalar_subquery()
    return select(page, last_seen.label("last_seen_at")).order_by(page.c.observed_at.desc(), page.c.id.desc())
