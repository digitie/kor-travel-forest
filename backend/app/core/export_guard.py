"""`/v1/service/exports/*`의 실패 경계: 일시 DB 불가 503(ADR-013 개정 2026-11-24).

구현은 `kortravelcommon.web`(transient_db·deadline)이 정본이고, 이 모듈은 forest의 경로·code·문장만 정한다.

- `ExportTransientDbMiddleware`: export 경로에서만, 응답 시작 전에 올라온 일시 DB 오류(`is_transient_db_error`)를
  503 `TRANSIENT_DB` problem으로 바꾼다. 다른 경로는 이 미들웨어를 그냥 통과한다 — 앱 전체 exception handler를
  DB 예외 클래스에 등록하면 Starlette가 이미 시작된 stream에서 원래 예외 대신
  `RuntimeError("Caught handled exception, but response already started.")`를 올리므로 등록하지 않는다.
- 일시 DB 불가는 처음 한 번과 그 뒤 60초마다 ERROR로, 그 사이는 WARNING으로 남긴다(원인 종류·errno·SQLSTATE만).
"""

from __future__ import annotations

import logging

from kortravelcommon.web.transient_db import OutageLog, TransientDbMiddleware
from kortravelcommon.web.problems import PROBLEM_MEDIA_TYPE
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp

from app.core.problems import (
    RETRY_AFTER_SECONDS,
    SERVICE_EXPORT_PATH_PREFIX,
    TRANSIENT_DB_DETAIL,
    ProblemCode,
    forest_problem,
    is_transient_db_error,
)

logger = logging.getLogger(__name__)

#: 일시 DB 불가 ERROR 로그 사이 간격(초). 그 사이 같은 사건은 WARNING이다.
OUTAGE_LOG_WINDOW_SECONDS = 60.0

#: 일시 DB 불가 503의 사건 로그 창(logger 이름은 `app.core.export_guard`).
outage_log = OutageLog(window_seconds=OUTAGE_LOG_WINDOW_SECONDS, log=logger)


def _render(path: str, _exc: BaseException) -> Response:
    return JSONResponse(
        forest_problem(status=503, detail=TRANSIENT_DB_DETAIL, instance=path, code=ProblemCode.TRANSIENT_DB),
        status_code=503, media_type=PROBLEM_MEDIA_TYPE,
        headers={"Retry-After": str(RETRY_AFTER_SECONDS[ProblemCode.TRANSIENT_DB])})


class ExportTransientDbMiddleware(TransientDbMiddleware):
    """export 경로에서만 응답 시작 전 일시 DB 오류를 503 `TRANSIENT_DB`로 바꾼다. 가장 안쪽 미들웨어로 둔다."""

    def __init__(self, app: ASGIApp) -> None:
        super().__init__(
            app,
            path_prefixes=(SERVICE_EXPORT_PATH_PREFIX,),
            classify=is_transient_db_error,
            render=_render,
            outage_log=outage_log,
        )
