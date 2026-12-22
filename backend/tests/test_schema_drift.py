"""원천 형식 변경(schema drift)을 조용한 None·빈 결과로 넘기지 않는 회귀(2026-12-02 휴게소 필드 개명 사고)."""

from __future__ import annotations

from urllib.parse import quote

import pytest
from krex.codes import Direction, ServiceAreaClass
from sqlalchemy import select

from app.models import CollectionRun
from app.services.rest_area_collection import _DIRECTIONS, _FACILITY_CLASSES, _code_label
from app.services.schema_drift import (
    SOURCE_SCHEMA_DRIFT,
    SourceSchemaDriftError,
    check_schema_drift,
    classified_error_name,
    is_schema_drift_error,
    mentions_schema_drift,
    run_error_message,
)
from test_service_exports import export_client  # noqa: F401 — fixture 재사용

FIELDS = {"route_name": ("routeNm", "roadRouteNm"), "direction": ("directionContent",)}
SECRET = "k/ey+1=="  # URL 인코딩 형태가 원문과 달라지는 키


class KrexSchemaDriftError(Exception):  # 라이브러리 drift 예외의 대역(이름 관례)
    pass


def test_missing_key_in_every_row_is_drift_but_empty_value_and_sparse_key_are_not() -> None:
    check_schema_drift("src", "ep", [], FIELDS)  # 행이 없으면 볼 것이 없다.
    # 키는 있는데 값이 비었다 — 정상 None이다.
    check_schema_drift("src", "ep", [{"routeNm": "", "directionContent": None}], FIELDS)
    # 일부 행에만 없다 — 희소 필드다.
    check_schema_drift("src", "ep", [{"routeNm": "경부선"}, {"roadRouteNm": "x", "directionContent": "상행"}], FIELDS)
    with pytest.raises(SourceSchemaDriftError) as caught:
        check_schema_drift("krex", "restarea", [{"roadRouteNm": "경부선", "roadRouteDrc": "서울-비밀값"}], FIELDS,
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
    error = KrexSchemaDriftError(f"restarea missing routeNm raw={SECRET} enc={encoded} "
                                 f"url=https://x/api?serviceKey=other-key&a=1")
    assert is_schema_drift_error(error)
    text = run_error_message(error, secrets=(SECRET, None))
    assert text.startswith("KrexSchemaDriftError: restarea missing routeNm")
    assert SECRET not in text and encoded not in text and "other-key" not in text
    assert run_error_message(ValueError(f"https://x?serviceKey={SECRET}")) == "ValueError"
    assert len(run_error_message(SourceSchemaDriftError("s", "e" * 1000, {"a": ("a",)}, ()))) == 500
    # code만 있는 라이브러리 예외도 drift다(python-krex-api#23 `code`).
    coded = ValueError("rows lost conzoneId")
    coded.code = "SCHEMA_DRIFT"  # type: ignore[attr-defined]
    assert is_schema_drift_error(coded)
    assert run_error_message(coded).startswith("ValueError[SCHEMA_DRIFT]: ")
    assert mentions_schema_drift(run_error_message(coded)) and not mentions_schema_drift("ValueError: x")


def test_rest_area_code_mapping_keeps_codes_outside_its_table_as_flags() -> None:
    unmapped: dict[str, str] = {}
    assert _code_label(_DIRECTIONS, Direction.UP, "direction", unmapped) == "up"
    assert _code_label(_FACILITY_CLASSES, ServiceAreaClass.GAS_STATION, "facility_class", unmapped) == "gas_station"
    assert _code_label(_DIRECTIONS, None, "direction", unmapped) is None
    assert unmapped == {}
    # krex Direction은 다른 엔드포인트와 공유해 방위값도 가진다. 컬럼은 비우되 원천 코드를 흔적으로 남긴다.
    assert _code_label(_DIRECTIONS, Direction.EAST, "direction", unmapped) is None
    assert unmapped == {"direction": "E"}


# ---- 예외 분류 -------------------------------------------------------------------------------------------------

def test_provider_error_subclass_is_classified_by_isinstance_not_exact_name() -> None:
    from vworld import VworldAuthError, VworldRateLimitError

    class VworldKeyExpiredError(VworldAuthError):
        pass

    bases = (VworldAuthError, VworldRateLimitError)
    assert classified_error_name(VworldKeyExpiredError("x"), bases) == "VworldAuthError"
    assert classified_error_name(ValueError("x"), bases) is None


def test_krex_retry_classification_uses_code_and_keeps_one_envelope_retry() -> None:
    from krex import KrexParseError

    from app.services.forest_collection import ForestCollectionService

    transient = ForestCollectionService._transient_parse_error

    class KrexSchemaDriftError(KrexParseError):  # python-krex-api#23과 같은 계층·속성의 대역
        retryable = False

    # 행 형식 변경은 결정적이다(문장 앞머리와 무관).
    assert not transient(KrexParseError("traffic.flow list rows lost conzoneId", code="SCHEMA_DRIFT"))
    assert not transient(KrexSchemaDriftError("traffic.flow: 사라진 필드 conzone_id(conzoneId)", code="SCHEMA_DRIFT"))
    flagged = KrexParseError("whatever")
    flagged.retryable = False
    assert not transient(flagged)
    # 봉투 이상은 비정상 빈 페이지와 구분할 수 없어 한 번 다시 본다(drift 하위 클래스·retryable=False여도).
    assert transient(KrexParseError("traffic.flow envelope has no list", code="ENVELOPE_DRIFT"))
    assert transient(KrexSchemaDriftError("traffic.flow envelope has no count", code="ENVELOPE_DRIFT"))
    # 옛 문장 분류는 그대로.
    assert not transient(KrexParseError("failed to parse response record: 'conzoneId'"))
    assert transient(KrexParseError("JSON parse failure"))


def test_dagster_failure_metadata_marks_schema_drift() -> None:
    from app.dagster.definitions import _redacted_failure

    drift = _redacted_failure(KrexSchemaDriftError("traffic.flow conzoneId 없음"))
    assert drift.metadata["error_code"].value == SOURCE_SCHEMA_DRIFT
    # 사슬을 끊고 다시 던진 예외도 문장으로 알아본다.
    wrapped = _redacted_failure(RuntimeError("collection failed: KrexSchemaDriftError"))
    assert wrapped.metadata["error_code"].value == SOURCE_SCHEMA_DRIFT
    assert "error_code" not in _redacted_failure(RuntimeError("boom")).metadata


# ---- 실행 기록 가림(종단) ---------------------------------------------------------------------------------------

def test_rest_area_run_and_state_record_drift_with_keys_masked(export_client) -> None:
    from app.models import ForestCollectionState
    from app.services.rest_area_collection import REST_AREA_FOOD_SOURCE
    from test_rest_area_food import FakeKrex, _service
    from test_service_exports import _run

    class Drifted(FakeKrex):
        async def service_area_codes(self):
            raise KrexSchemaDriftError(f"0615 svarNm 없음 key={SECRET} enc={quote(SECRET, safe='')} "
                                       f"url=https://x?serviceKey={quote(SECRET, safe='')}")

    service = _service(export_client, Drifted([], []))
    service.settings.kex_ex_api_key = SECRET
    with pytest.raises(KrexSchemaDriftError):
        _run(export_client, service.collect_food)

    async def read(session):
        run_row = await session.scalar(select(CollectionRun).order_by(CollectionRun.id.desc()))
        state = await session.scalar(select(ForestCollectionState).where(
            ForestCollectionState.source == REST_AREA_FOOD_SOURCE))
        return run_row.error_message, state.last_error
    for text in _run(export_client, read):
        assert text.startswith("KrexSchemaDriftError: 0615 svarNm 없음")
        assert SECRET not in text and quote(SECRET, safe="") not in text
