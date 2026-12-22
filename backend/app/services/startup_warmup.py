"""API 기동 직후(lifespan yield 뒤)의 best-effort warmup.

배포·재시작 직후에는 커넥션 풀, 입력 지문 memo, 주차 이력 캐시가 모두 비어 있다. 이력 캐시 첫 구성(수십 초 CPU)이
먼저 돌면 같은 프로세스의 첫 export 요청이 함께 느려진다(G3-10). 그래서 순서를 둔다:

1. 풀 채우기 — 공용 `kortravelcommon.web.warmup.prefill_pool`: pool_size개를 동시에 checkout해 `SELECT 1`(모두 쥔
   뒤 함께 반환, 3초 상한, 실패 무시). 쉬는 연결도 함께 쥐어 pool_size까지 채운다. 이미 요청이 연결을 쓰고 있으면 건너뛴다.
2. 입력 지문 memo — Map이 읽는 종류(철도역 → 여객선 터미널)를 하나씩(종류별 10초 상한).
3. 위 둘이 끝나거나(보통 수 초, 최대 약 23초 = 풀 3초 + 지문 10초×2) 안전 상한 30초가 지나면 주차 이력 캐시
   구성을 시작한다. 그 전의 `/parking/history`는 캐시 없이 직접 SQL(무거운 대체 경로)로 응답한다.

어느 단계도 readiness나 요청을 막지 않는다. 끝나면 결과를 한 줄 로그로 남긴다(G2-09).
"""
from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from time import monotonic

from kortravelcommon.web.warmup import prefill_pool

logger = logging.getLogger(__name__)

POOL_PREFILL_TIMEOUT_SECONDS = 3
__all__ = ["HISTORY_CACHE_START_DEADLINE_SECONDS", "POOL_PREFILL_TIMEOUT_SECONDS", "prefill_pool", "run_startup_warmup"]
#: 이력 캐시 구성은 warmup이 끝나거나 이 시간이 지나면 시작한다(warmup은 이 시간에 끊는다).
HISTORY_CACHE_START_DEADLINE_SECONDS = 30


async def run_startup_warmup(
    engine,
    *,
    warm_references: Callable[[], Awaitable[list[dict]]] | None,
    start_history_cache: Callable[[], None] | None,
    deadline_seconds: float = HISTORY_CACHE_START_DEADLINE_SECONDS,
) -> dict:
    started = monotonic()
    summary: dict = {"event": "startup_warmup"}
    try:
        async with asyncio.timeout(deadline_seconds):
            summary["pool_prefilled"] = await prefill_pool(engine, timeout_seconds=POOL_PREFILL_TIMEOUT_SECONDS)
            if warm_references is not None:
                summary["kinds"] = await warm_references()
        summary["status"] = "finished"
    except TimeoutError:
        summary["status"] = "deadline"
    except Exception as exc:  # noqa: BLE001 - warmup 실패가 이력 캐시 시작과 서빙을 막지 않는다.
        summary.update(status="failed", error_type=type(exc).__name__)
    summary["duration_ms"] = round((monotonic() - started) * 1000)
    if start_history_cache is not None:
        start_history_cache()
        summary["history_cache_started"] = True
    # 성공도 WARNING이다: API는 app logger에 handler·level을 두지 않아(uvicorn은 자기 logger만 설정) Python 기본
    # lastResort가 WARNING 이상만 낸다. INFO로 두면 운영 로그에 남지 않아 'warm 전 도착'과 'warm 실패'를 못 가른다(G2-09).
    logger.warning(json.dumps(summary, ensure_ascii=False))
    return summary
