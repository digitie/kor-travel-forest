"""`/v1/service/exports/*`의 실패 경계: 일시 DB 불가 503과 T2/T3/T4 handler 전체 상한(ADR-013 개정 2026-11-24).

구현은 `kortravelcommon.web`(transient_db·deadline)이 정본이고, 이 모듈은 forest의 경로·code·문장만 정한다.

- `ExportTransientDbMiddleware`: export 경로에서만, 응답 시작 전에 올라온 일시 DB 오류(`is_transient_db_error`)를
  503 `TRANSIENT_DB` problem으로 바꾼다. 다른 경로는 이 미들웨어를 그냥 통과한다 — 앱 전체 exception handler를
  DB 예외 클래스에 등록하면 Starlette가 이미 시작된 stream(예: `/` 아래 MCP)에서 원래 예외 대신
  `RuntimeError("Caught handled exception, but response already started.")`를 올리므로 등록하지 않는다.
- `ExportDeadlineRoute`: T2(교통 current)·T3(기준정보)·T4(가격 이력) handler를 25초 안에 끝낸다. Map read
  timeout(30초)보다 먼저 code 있는 503을 돌려주려는 것이다. pool checkout의 pre-ping·멈춘 PG 문장처럼 connect·
  pool 상한이 덮지 못하는 대기도 여기서 끊는다. T1 handler의 상한은 T1 export 작업(#279)이 따로 둔다.
- 일시 DB 불가는 처음 한 번과 그 뒤 60초마다 ERROR로, 그 사이는 WARNING으로 남긴다(원인 종류·errno·SQLSTATE만).
"""

from __future__ import annotations

import logging

from fastapi import Request
from kortravelcommon.web.deadline import deadline_route, mark_phase
from kortravelcommon.web.transient_db import OutageLog, TransientDbMiddleware
from starlette.types import ASGIApp

from app.core.problems import (
    RETRY_AFTER_SECONDS,
    SERVICE_EXPORT_PATH_PREFIX,
    TRANSIENT_DB_DETAIL,
    ProblemCode,
    is_transient_db_error,
    unavailable,
)

logger = logging.getLogger(__name__)

#: T2/T3/T4 export handler 전체 상한(초). Map read timeout(30초)보다 작아야 Map이 timeout 대신 code 있는 503을 본다.
#: 본문 구성 예산(15초) + admission lock_timeout(2초) + 페이지 읽기를 넉넉히 덮는다.
EXPORT_HANDLER_DEADLINE_SECONDS = 25.0
DEADLINE_DETAIL = "export 응답 준비 시간 상한을 초과했습니다. 잠시 후 다시 요청하세요."
#: 일시 DB 불가 ERROR 로그 사이 간격(초). 그 사이 같은 사건은 WARNING이다.
OUTAGE_LOG_WINDOW_SECONDS = 60.0
#: 본문(snapshot·artifact) 구성 단계 이름. 상한 초과의 code를 가른다.
BUILDING_PHASE = "building"

#: 일시 DB 불가 503과 handler 상한 초과가 함께 쓰는 사건 로그 창(logger 이름은 `app.core.export_guard`).
outage_log = OutageLog(window_seconds=OUTAGE_LOG_WINDOW_SECONDS, log=logger)


def mark_building() -> None:
    """요청이 지금 본문(snapshot·artifact)을 구성하는 중임을 표시한다. 상한 초과의 code를 가른다."""
    mark_phase(BUILDING_PHASE)


class ExportTransientDbMiddleware(TransientDbMiddleware):
    """export 경로에서만 응답 시작 전 일시 DB 오류를 503 `TRANSIENT_DB`로 바꾼다. 가장 안쪽 미들웨어로 둔다."""

    def __init__(self, app: ASGIApp) -> None:
        super().__init__(
            app,
            path_prefixes=(SERVICE_EXPORT_PATH_PREFIX,),
            classify=is_transient_db_error,
            code=ProblemCode.TRANSIENT_DB,
            retry_after=RETRY_AFTER_SECONDS[ProblemCode.TRANSIENT_DB],
            detail=TRANSIENT_DB_DETAIL,
            outage_log=outage_log,
        )


def _deadline_exceeded(request: Request, phase: str | None) -> Exception:
    """본문 구성 중이면 `EXPORT_PREPARE_TIMEOUT`, 그 밖(pool·접속·멈춘 문장)이면 `TRANSIENT_DB`다."""
    code = ProblemCode.EXPORT_PREPARE_TIMEOUT if phase == BUILDING_PHASE else ProblemCode.TRANSIENT_DB
    outage_log.record("export handler deadline exceeded code=%s seconds=%s path=%s",
                      code.value, EXPORT_HANDLER_DEADLINE_SECONDS, request.url.path)
    return unavailable(code, DEADLINE_DETAIL)


#: handler(의존성 해석 포함)를 `EXPORT_HANDLER_DEADLINE_SECONDS` 안에 끝내고, 넘으면 code 있는 503을 낸다.
ExportDeadlineRoute = deadline_route(EXPORT_HANDLER_DEADLINE_SECONDS, on_timeout=_deadline_exceeded)
