"""Dagster 수집 결과·실패 metadata에서 화면에 보여도 되는 고정 값만 고른다."""

from __future__ import annotations

from typing import Any

from app.services.collection_failures import FAILURE_CODES

_COUNTS = frozenset({"collection_run_id", "received", "stored", "added", "changed", "retired"})
_CHOICES = {
    "error_code": FAILURE_CODES | {"FIELD_COMPLETENESS_DEGRADED"},
    "stage": {"provider_parse"},
    "status": {"success"},
    "field_completeness_status": {"degraded"},
    "recovery_hint": {"CHECK_RESPONSE_CONTRACT"},
}
Scalar = str | int | float | bool


def event_diagnostics(row: dict[str, Any]) -> list[dict[str, Scalar]]:
    failure = row.get("failureMetadata")
    entries = failure.get("metadataEntries") if isinstance(failure, dict) else row.get("metadataEntries")
    result: list[dict[str, Scalar]] = []
    if not isinstance(entries, list):
        return result
    for entry in entries[:64]:
        if not isinstance(entry, dict) or not isinstance(label := entry.get("label"), str):
            continue
        if label in _COUNTS:
            for field in ("intValue", "floatValue"):
                value = entry.get(field)
                if type(value) in (int, float) and 0 <= value <= 1_000_000_000:
                    result.append({"label": label, field: value})
                    break
        elif isinstance(value := entry.get("text"), str) and value in _CHOICES.get(label, ()):
            result.append({"label": label, "text": value})
    return result
