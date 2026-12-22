"""Project Dagster collection metadata into bounded, browser-safe diagnostic facts."""

from __future__ import annotations

import json
import re
from typing import Any

_COUNTS = frozenset("""
    collection_run_id completed_grids completed_sources deferred_grids error_count expected_rows
    failed_dataset_count failed_grids failed_requests failed_sources fee_rule_count fetch_ms
    fuel_price_count fuel_station_count fuel_statistics_pruned_rows grid_failure_DB_LOCK_CONTENTION
    grid_failure_PROVIDER_NETWORK grid_failure_PROVIDER_NO_DATA grid_failure_PROVIDER_PARSE
    grid_failure_PROVIDER_SERVER grids_fetched highway_fetch_seconds http_status
    incident_snapshot_count invalid_rows invalid_values isolated_rows kakao_provider_calls
    kakao_provider_failed missing_values normalize_ms page_size parking_sources_failed
    parking_sources_total parsed_rows planned_grids provider_calls provider_failed publish_ms
    published_values raw_response_count received_rows requested_page requests_fetched returned_page
    returned_rows run_id snapshot_count successful_dataset_count total_count traffic_changed_rows
    traffic_commit_seconds traffic_current_upsert_seconds traffic_history_seconds
    traffic_inserted_rows traffic_out_of_window_buckets traffic_raw_response_seconds
    traffic_snapshot_count traffic_statistics_deleted_rows traffic_statistics_drift_rows
    traffic_statistics_inserted_rows traffic_statistics_repair_busy_skips
    traffic_statistics_repair_chunks traffic_statistics_repair_deleted_rows
    traffic_statistics_repair_drift_rows traffic_statistics_repair_inserted_rows
    traffic_statistics_repair_seconds traffic_statistics_repair_unchanged_rows
    traffic_statistics_repair_updated_rows traffic_statistics_seconds
    traffic_statistics_unchanged_rows traffic_statistics_updated_rows traffic_touched_buckets
    traffic_touched_statistics_rows traffic_touched_statistics_seconds traffic_unchanged_rows
    values_attempted values_loaded values_skipped vworld_provider_calls vworld_provider_failed
""".split())
_CODES = frozenset("""
    KMA_ALL_GRIDS_FAILED COLLECTION_DEFERRED FIELD_COMPLETENESS_BLOCKED FIELD_COMPLETENESS_DEGRADED
    DERIVED_CACHE_DEFERRED REFERENCE_EXPORT_DEFERRED REFERENCE_EXPORT_PARTIAL REFERENCE_EXPORT_FAILED
    REFERENCE_EXPORT_BUSY ALERT_PAGE_METADATA ALERT_PAGE_ROWS ALERT_PAGE_TOTAL_CHANGED
    ALERT_PAGE_DUPLICATE ALERT_FIRST_PAGE_CHANGED ALERT_TOO_MANY_ROWS ALERT_RESPONSE_TOO_LARGE
    ALERT_RUN_OWNERSHIP_LOST ALERT_PROVIDER_AUTH ALERT_PROVIDER_RATE_LIMIT ALERT_PROVIDER_UNAVAILABLE
    ALERT_TIMEOUT ALERT_COLLECTION_CANCELLED ALERT_COLLECTION_FAILED TRAFFIC_FLOW_INVALID_RECORDS
    INVALID_ROWS_ISOLATED TRAFFIC_FLOW_COUNT PROVIDER_AUTH PROVIDER_RATE_LIMIT REQUEST_TIMEOUT
    DATABASE_RETRYABLE ALL_SOURCES_FAILED PARTIAL_SOURCE_FAILURE OPINET_BROWSER_TIMEOUT
    OPINET_BROWSER_RESOURCE_POLICY COLLECTION_TIMEOUT COLLECTION_FAILED VADAHUB_SCHEMA_CHANGED
    VADAHUB_SOURCE_FAILED RUN_WORKER_LOST UNKNOWN_FAILURE
""".split())
_STAGES = frozenset("""
    run_start page_request page_validation publication fetch normalize publish storage provider_parse
    provider_fetch collection validation
""".split())
_TRAFFIC_REASONS = frozenset("""
    statement_timeout lock_timeout deadlock serialization unique_violation connection client_timeout
    cancelled busy database other
""".split())
_TRAFFIC_STEPS = frozenset("""
    raw_response history current_upsert touched_statistics commit statistics
""".split())
_OUTCOMES = frozenset("success partial partial_success deferred failed failure disabled skipped not_ready no_data collected collected_with_warnings cache_refresh_failed source_unavailable".split())
_BOOLEANS = frozenset("""
    retryable successful_data_preserved previous_data_preserved auto_retry traffic_statistics_refreshed
    traffic_source_committed fuel_statistics_published cache_refresh_failed skipped
    traffic_statistics_repair_sweep_complete traffic_statistics_repair_budget_exhausted
""".split())
_CHOICES = {
    "error_code": _CODES,
    "source_error_code": _CODES,
    "stage": _STAGES,
    "status": _OUTCOMES,
    "collection_outcome": _OUTCOMES,
    "traffic_failed_step": _TRAFFIC_STEPS,
    "field_completeness_status": {"degraded"},
    "fuel_statistics_cleanup": {"failed", "budget_exhausted"},
    "deferred_reason": {"collector_busy", "cooldown_or_disabled"},
    "traffic_statistics_repair_status": {"repaired", "busy", "deferred", "failed"},
    "rate_limit_scope": {"daily", "per_second"},
    "dataset": {"passenger_routes", "ferry_routes", "ferry_facilities", "official_terminals"},
    "scope": {"highway", "fuel"},
    "recovery_hint": {"CHECK_RUN_DETAIL", "CHECK_RESPONSE_CONTRACT", "RETRY_AFTER_BACKOFF", "WAIT_QUOTA_RESET"},
    "metadata_field": {"totalCount", "pageNo", "numOfRows"},
    "metadata_type": {"null", "boolean", "integer", "number", "string", "object", "array"},
    "error_type": {"Failure", "AlertCollectionError", "KrexParseError", "TimeoutError", "RuntimeError", "ValueError",
                   "KeyError", "TypeError", "OperationalError", "IntegrityError", "DagsterExecutionStepExecutionError",
                   "SchemaError", "ValidationError"},
}
_REFERENCE_KINDS = {"rail-stations-v1", "ferry-ports-v1", "bus-terminals-v1", "parking-current-v1"}
_GRID_CODES = {"PROVIDER_NETWORK", "PROVIDER_SERVER", "PROVIDER_PARSE", "PROVIDER_NO_DATA", "DB_LOCK_CONTENTION"}
_TRAFFIC_REASON_KEYS = {"traffic_statistics_deferred_reason", "traffic_store_failure_reason", "traffic_statistics_repair_reason"}
_REPAIR_DEFER_REASONS = {"run_budget", "window_deferred", "failure_backoff"}
_RANGE_KEYS = {"traffic_statistics_repair_range_start", "traffic_statistics_repair_range_end"}
_REFERENCE_KEYS = {"failed_kinds", "deferred_kinds", "busy_kinds"}
Scalar = str | int | float | bool


def _allowed_text(label: str, value: str) -> bool:
    if label in _TRAFFIC_REASON_KEYS:
        return value in _TRAFFIC_REASONS or bool(re.fullmatch(r"sqlstate_[0-9A-Z]{2}", value)) or (
            label == "traffic_statistics_repair_reason" and value in _REPAIR_DEFER_REASONS
        )
    if label in _RANGE_KEYS:
        return bool(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", value))
    if label in _REFERENCE_KEYS:
        values = value.split(",")
        return len(values) <= 8 and all(item in _REFERENCE_KINDS for item in values)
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
