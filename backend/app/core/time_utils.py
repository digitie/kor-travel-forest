from __future__ import annotations

from datetime import UTC, datetime


def now_utc() -> datetime:
    return datetime.now(tz=UTC)


def serialize_utc(value: datetime) -> datetime:
    """UTC로 바꾼다. 시간대가 없는 값(SQLite)은 UTC로 본다."""
    return (value if value.tzinfo is not None else value.replace(tzinfo=UTC)).astimezone(UTC)
