"""원천 형식 변경(schema drift)을 조용한 None·빈 결과로 넘기지 않는 회귀(2026-12-02 공공 표준데이터 필드 개명 사고)."""

from __future__ import annotations

from urllib.parse import quote

import pytest

from app.services.schema_drift import (
    SOURCE_SCHEMA_DRIFT,
    SourceSchemaDriftError,
    check_schema_drift,
    classified_error_name,
    is_schema_drift_error,
    mentions_schema_drift,
    run_error_message,
)

FIELDS = {"route_name": ("routeNm", "roadRouteNm"), "direction": ("directionContent",)}
SECRET = "k/ey+1=="  # URL 인코딩 형태가 원문과 달라지는 키


class ProviderSchemaDriftError(Exception):  # 라이브러리 drift 예외의 대역(이름 관례)
    pass


def test_missing_key_in_every_row_is_drift_but_empty_value_and_sparse_key_are_not() -> None:
    check_schema_drift("src", "ep", [], FIELDS)  # 행이 없으면 볼 것이 없다.
    # 키는 있는데 값이 비었다 — 정상 None이다.
    check_schema_drift("src", "ep", [{"routeNm": "", "directionContent": None}], FIELDS)
    # 일부 행에만 없다 — 희소 필드다.
    check_schema_drift("src", "ep", [{"routeNm": "경부선"}, {"roadRouteNm": "x", "directionContent": "상행"}], FIELDS)
    with pytest.raises(SourceSchemaDriftError) as caught:
        check_schema_drift("source", "restarea", [{"roadRouteNm": "경부선", "roadRouteDrc": "서울-비밀값"}], FIELDS,
                           known=("svarCd",))
    error = caught.value
    assert error.missing == {"direction": ("directionContent",)}
    assert error.unexpected == ("roadRouteDrc",)
    message = str(error)
    assert "direction(directionContent)" in message and "roadRouteDrc" in message and "restarea" in message
    assert "비밀값" not in message and "경부선" not in message  # 값은 싣지 않는다.


def test_unexpected_key_list_is_bounded() -> None:
    row = {f"k{index:02d}": 1 for index in range(30)}
    with pytest.raises(SourceSchemaDriftError) as caught:
        check_schema_drift("src", "ep", [row], {"name": ("name",)})
    assert len(caught.value.unexpected) == 10


def test_run_error_message_keeps_drift_detail_only_and_masks_every_key_form() -> None:
    encoded = quote(SECRET, safe="")
    error = ProviderSchemaDriftError(f"restarea missing routeNm raw={SECRET} enc={encoded} "
                                 f"url=https://x/api?serviceKey=other-key&a=1")
    assert is_schema_drift_error(error)
    text = run_error_message(error, secrets=(SECRET, None))
    assert text.startswith("ProviderSchemaDriftError: restarea missing routeNm")
    assert SECRET not in text and encoded not in text and "other-key" not in text
    assert run_error_message(ValueError(f"https://x?serviceKey={SECRET}")) == "ValueError"
    assert len(run_error_message(SourceSchemaDriftError("s", "e" * 1000, {"a": ("a",)}, ()))) == 500
    # code만 있는 라이브러리 예외도 drift다.
    coded = ValueError("rows lost conzoneId")
    coded.code = "SCHEMA_DRIFT"  # type: ignore[attr-defined]
    assert is_schema_drift_error(coded)
    assert run_error_message(coded).startswith("ValueError[SCHEMA_DRIFT]: ")
    assert mentions_schema_drift(run_error_message(coded)) and not mentions_schema_drift("ValueError: x")


# ---- 예외 분류 -------------------------------------------------------------------------------------------------

def test_provider_error_subclass_is_classified_by_isinstance_not_exact_name() -> None:
    from vworld import VworldAuthError, VworldRateLimitError

    class VworldKeyExpiredError(VworldAuthError):
        pass

    bases = (VworldAuthError, VworldRateLimitError)
    assert classified_error_name(VworldKeyExpiredError("x"), bases) == "VworldAuthError"
    assert classified_error_name(ValueError("x"), bases) is None


def test_dagster_failure_metadata_marks_schema_drift() -> None:
    from app.dagster.definitions import _redacted_failure

    drift = _redacted_failure(ProviderSchemaDriftError("traffic.flow conzoneId 없음"))
    assert drift.metadata["error_code"].value == SOURCE_SCHEMA_DRIFT
    # 사슬을 끊고 다시 던진 예외도 문장으로 알아본다.
    wrapped = _redacted_failure(RuntimeError("collection failed: ProviderSchemaDriftError"))
    assert wrapped.metadata["error_code"].value == SOURCE_SCHEMA_DRIFT
    assert "error_code" not in _redacted_failure(RuntimeError("boom")).metadata

