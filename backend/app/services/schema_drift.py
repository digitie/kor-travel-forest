"""원천 형식 변경(schema drift) 감지와 기록.

provider 라이브러리가 파싱하는 원천은 라이브러리가 같은 검사를 한다(`<Lib>SchemaDriftError`). 이 모듈은
(1) forest가 원천 응답 dict를 직접 읽는 경로(VWorld 장소 검색·주소 좌표 변환 원문)의 키 검사와
(2) 라이브러리 drift 예외를 수집 실행 기록·실패 분류에 남기는 공용 도구를 둔다.

규칙(2026-12-02 휴게소 필드 개명 사고의 재발 방지): 행이 1개 이상인 응답에서, 선언한 필드의 alias가 **모든 행에서
하나도 없으면**(키 부재) 형식 변경이다. 키는 있는데 값이 빈 것은 정상이고, 일부 행에만 없는 것도 정상(희소 필드)이다.
처음 보는 키만으로는 실패시키지 않고 예외 메시지에 같이 싣는다. 메시지에는 키 이름만 담고 값은 담지 않는다.

판정·기록 도구는 `kortravelcommon.schema_drift`가 정본이다. 이 모듈은 forest 자체 예외 목록·제공기관 키·
`serviceKey=<redacted>` 가림 규칙만 정해 위임한다.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from kortravelcommon import schema_drift as _common
from kortravelcommon.schema_drift import (
    DRIFT_CODES,
    RUN_ERROR_MESSAGE_LIMIT,
    SOURCE_SCHEMA_DRIFT,
    SOURCE_WIDE_DRIFT_PREFIX,
    UNEXPECTED_KEY_LIMIT,
    SourceSchemaDriftError,
    check_schema_drift,
    classified_error_name,
    drift_label,
    is_schema_drift_error,
    is_source_wide_drift_record,
    mentions_schema_drift,
)

__all__ = [
    "DRIFT_CODES", "OWN_MESSAGE_ERRORS", "RUN_ERROR_MESSAGE_LIMIT", "SOURCE_SCHEMA_DRIFT", "SOURCE_WIDE_DRIFT_PREFIX",
    "UNEXPECTED_KEY_LIMIT", "SourceSchemaDriftError", "check_schema_drift", "classified_error_name", "drift_label",
    "is_schema_drift_error", "is_source_wide_drift_record", "mentions_schema_drift", "provider_secrets",
    "run_error_message",
]

#: drift가 아니어도 문장을 남기는 forest 자체 예외. 문장은 forest가 필드 이름·비율만으로 만든다(원천 응답·URL 없음).
#: 채움률 게이트 차단(`FieldCompletenessDegradedError`, PR #326)은 실패 실행 기록에 degraded 필드 목록이 남아야 한다.
#: 모듈 순환을 피하려고 이름으로 본다.
#: 휴게소 축소·자연키 붕괴 가드는 건수·필드·확인 키를 실행 기록(`last_error`·`error_message`)에 남긴다(값·비밀 없음).
#: 숲·산 원천의 축소·0건 가드도 데이터셋 이름과 건수만 남긴다.
#: 축소 가드는 이 문장 앞머리(오류 이름)로 "처음 거부한 실행"을 찾는다.
OWN_MESSAGE_ERRORS = frozenset({
    "FieldCompletenessDegradedError", "ShrunkRestAreaReferenceCollectionError", "ShrunkRestAreaFoodCollectionError",
    "CollapsedRestAreaIdentityError", "ShrunkSourceFeatureSetError", "EmptySourceFeatureSetError",
    "IncompleteSourceCollectionError", "TrailPointPageError",
})


def provider_secrets(settings: Any) -> tuple[str | None, ...]:
    """drift 메시지에서 가릴 제공기관 키들."""
    return tuple(getattr(settings, name, None) for name in (
        "data_go_kr_service_key", "kric_service_key", "kex_ex_api_key",
        "vworld_api_key", "kakao_rest_api_key"))


def _sanitize(text: str) -> str:
    from app.services.upstream_errors import sanitize_upstream_error

    return sanitize_upstream_error(text, None)


def run_error_message(exc: BaseException, *, secrets: Iterable[str | None] = ()) -> str:
    """수집 실행 실패에 남길 메시지. 형식 변경은 사라진 필드를 알 수 있게 메시지까지, 그 밖은 지금처럼 예외 이름만.

    다른 예외는 URL·서비스키가 섞일 수 있어 이름만 남긴다(기존 규칙). drift 메시지는 키 이름뿐이지만 혹시 섞인
    URL의 `serviceKey=` 값(`sanitize_upstream_error`)과 설정된 키의 모든 인코딩 형태를 가리고 길이를 자른다.
    """
    return _common.run_error_message(exc, secrets=secrets, own_message_errors=OWN_MESSAGE_ERRORS, sanitize=_sanitize)
