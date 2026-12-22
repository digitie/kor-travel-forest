"""Project Dagster collection metadata into bounded, browser-safe diagnostic facts."""

from __future__ import annotations

import json
from typing import Any

_COUNTS = frozenset("""
    collection_run_id completed_grids completed_sources deferred_grids error_count expected_rows
    failed_dataset_count failed_grids failed_requests failed_sources fetch_ms fuel_price_count
    fuel_station_count fuel_statistics_pruned_rows grid_failure_DB_LOCK_CONTENTION
    grid_failure_PROVIDER_NETWORK grid_failure_PROVIDER_NO_DATA grid_failure_PROVIDER_PARSE
    grid_failure_PROVIDER_SERVER grids_fetched http_status invalid_rows invalid_values
    kakao_provider_calls kakao_provider_failed missing_values normalize_ms page_size parsed_rows
    planned_grids provider_calls provider_failed publish_ms published_values raw_response_count
    received_rows requested_page requests_fetched returned_page returned_rows run_id snapshot_count
    successful_dataset_count total_count values_attempted values_loaded values_skipped
    vworld_provider_calls vworld_provider_failed
""".split())
_CODES = frozenset("""
    KMA_ALL_GRIDS_FAILED COLLECTION_DEFERRED FIELD_COMPLETENESS_BLOCKED FIELD_COMPLETENESS_DEGRADED
    DERIVED_CACHE_DEFERRED ALERT_PAGE_METADATA ALERT_PAGE_ROWS ALERT_PAGE_TOTAL_CHANGED
    ALERT_PAGE_DUPLICATE ALERT_FIRST_PAGE_CHANGED ALERT_TOO_MANY_ROWS ALERT_RESPONSE_TOO_LARGE
    ALERT_RUN_OWNERSHIP_LOST ALERT_PROVIDER_AUTH ALERT_PROVIDER_RATE_LIMIT ALERT_PROVIDER_UNAVAILABLE
    ALERT_TIMEOUT ALERT_COLLECTION_CANCELLED ALERT_COLLECTION_FAILED PROVIDER_AUTH PROVIDER_RATE_LIMIT
    REQUEST_TIMEOUT DATABASE_RETRYABLE ALL_SOURCES_FAILED PARTIAL_SOURCE_FAILURE OPINET_BROWSER_TIMEOUT
    OPINET_BROWSER_RESOURCE_POLICY COLLECTION_TIMEOUT COLLECTION_FAILED RUN_WORKER_LOST UNKNOWN_FAILURE
""".split())
_STAGES = frozenset("""
    run_start page_request page_validation publication fetch normalize publish storage provider_parse
    provider_fetch collection validation
""".split())
_OUTCOMES = frozenset("success partial partial_success deferred failed failure disabled skipped not_ready no_data collected collected_with_warnings cache_refresh_failed source_unavailable".split())
_BOOLEANS = frozenset("""
    retryable successful_data_preserved previous_data_preserved auto_retry fuel_statistics_published
    cache_refresh_failed skipped
""".split())
_CHOICES = {
    "error_code": _CODES,
    "source_error_code": _CODES,
    "stage": _STAGES,
    "status": _OUTCOMES,
    "collection_outcome": _OUTCOMES,
    "field_completeness_status": {"degraded"},
    "fuel_statistics_cleanup": {"failed", "budget_exhausted"},
    "deferred_reason": {"collector_busy", "cooldown_or_disabled"},
    "rate_limit_scope": {"daily", "per_second"},
    "scope": {"reference", "fuel"},
    "recovery_hint": {"CHECK_RUN_DETAIL", "CHECK_RESPONSE_CONTRACT", "RETRY_AFTER_BACKOFF", "WAIT_QUOTA_RESET"},
    "metadata_field": {"totalCount", "pageNo", "numOfRows"},
    "metadata_type": {"null", "boolean", "integer", "number", "string", "object", "array"},
    "error_type": {"Failure", "AlertCollectionError", "TimeoutError", "RuntimeError", "ValueError",
                   "KeyError", "TypeError", "OperationalError", "IntegrityError", "DagsterExecutionStepExecutionError",
                   "SchemaError", "ValidationError"},
}
_GRID_CODES = {"PROVIDER_NETWORK", "PROVIDER_SERVER", "PROVIDER_PARSE", "PROVIDER_NO_DATA", "DB_LOCK_CONTENTION"}
Scalar = str | int | float | bool


def _allowed_text(label: str, value: str) -> bool:
    return value in _CHOICES.get(label, ())


def _grid_counts(value: Any) -> str | None:
    if not isinstance(value, str) or len(value.encode()) > 4096:
        return None
    try:
        raw = json.loads(value)
    except (ValueError, RecursionError):
        return None
    if isinstance(raw, dict):
        return json.dumps({key: count for key, count in raw.items()
                           if key in _GRID_CODES and type(count) is int and 0 <= count <= 1_000_000_000})
    return None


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
        elif label in _BOOLEANS and type(value := entry.get("boolValue")) is bool:
            result.append({"label": label, "boolValue": value})
        elif label == "grid_failure_counts" and (counts := _grid_counts(entry.get("jsonString"))) is not None:
            result.append({"label": label, "jsonString": counts})
        elif isinstance(value := entry.get("text"), str) and len(value) <= 400 and _allowed_text(label, value):
            result.append({"label": label, "text": value})
    return result
