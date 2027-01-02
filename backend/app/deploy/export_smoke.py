"""배포 직후 서빙 중인 backend 프로세스에 loopback으로 Map export를 한 번씩 불러 데우고 설정을 확인한다.

backend 컨테이너 안에서만 실행한다.

    docker exec <backend> python -I -B -m app.deploy.export_smoke --port 12402

- 포트: 운영 compose의 backend는 host network로 `PUBLIC_API_PORT`(기본 12402)에서 듣는다. 그래서 컨테이너 안의
  127.0.0.1:<그 포트>가 서빙 프로세스다(허용 peer 기본값도 loopback). bridge network로 띄운 compose(기본 이미지
  포트 8000)라면 `--port 8000`을 넘긴다.
- 토큰은 컨테이너 env(`FOREST_SERVICE_EXPORT_TOKEN`)에서만 읽는다. argv·출력·로그에 넣지 않는다.
- 출력은 경로·상태·(503이면) problem `code`·지연뿐이다(본문·헤더 값 없음).
- 표준 라이브러리만 쓴다. 512MiB backend cgroup 안에서 앱 전체를 import하지 않는다.
- 서빙 프로세스의 커넥션·컴파일 캐시를 데운다.

종료 코드(우선순위 순):
3 = 설정 불일치 — 토큰이 설정됐는데 404, 또는 토큰이 32자보다 짧아 export가 닫혀 있다(토큰·허용 peer·라우터 확인).
1 = 어느 경로든 시간 초과·연결 실패다(포트·기동 상태 확인).
5 = 일부 경로가 2xx가 아니다 — 대개 원천이 최신이 아니다(problem `code`로 구분), 배포 문제가 아니다.
4 = 토큰이 없어 건너뜀 — export가 의도적으로 닫혀 있다(이 확인은 하지 않았다).
0 = 모두 2xx이거나, 나머지가 한 번도 받지 않은 보강 자료(`ADDED_ROUTES`)다. 켜기 전까지 이 상태가 정상이라 `not_collected`로 따로 센다.
    원래 있던 자료가 `EXPORT_NO_HISTORY`이면 5다. 빈 DB에 잘못 붙은 것일 수 있다.
"""
from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import sys
from time import monotonic

TOKEN_ENV = "FOREST_SERVICE_EXPORT_TOKEN"
#: `app.service_exports.SERVICE_TOKEN_HEADER`·`MIN_SERVICE_TOKEN_LENGTH`와 같아야 한다(시험이 대조한다).
TOKEN_HEADER = "x-kor-travel-forest-service-token"
MIN_TOKEN_LENGTH = 32
PREFIX = "/v1/service/exports"
#: 현재 집합 경로(limit=1).
_BASE_ROUTES = (
    "/source-features/krforest_recreation_forests?limit=1",
    "/source-features/krforest_arboretums?limit=1",
    "/source-features/krforest_welfare?limit=1",
    "/source-features/krmount_courses?limit=1",
    "/source-features/krmount_points?limit=1",
    "/source-features/knps_visitor_centers?limit=1",
    "/source-features/knps_shelters?limit=1",
    "/source-features/knps_campgrounds?limit=1",
    "/source-features/knps_restrooms?limit=1",
    "/source-features/knps_geosites?limit=1",
    "/source-features/knps_trails?limit=1",
    "/source-features/knps_protected_areas?limit=1",
    "/source-features/krforest_mountain_trails?limit=1",
    "/source-features/krforest_dulle_trails?limit=1",
    "/source-features/krforest_landslide_forecast_issues?limit=1",
)
#: 2027년에 더한 보강 자료. 켜기 전까지 받은 적이 없는 것이 정상이다(`ADDED_DATASETS`, 시험이 대조한다).
ADDED_ROUTES = (
    "/source-features/knps_trail_controls?limit=1",
    "/source-features/knps_visit_courses?limit=1",
    "/source-features/knps_trail_sections?limit=1",
    "/source-features/knps_camp_shelters?limit=1",
    "/source-features/knps_visitor_offices?limit=1",
    "/source-features/knps_park_overviews?limit=1",
    "/source-features/knps_reservation_units?limit=1",
    "/source-features/knps_scenic_resources?limit=1",
    "/source-features/knps_viewpoints?limit=1",
    "/source-features/krforest_recreation_details?limit=1",
    "/source-features/krforest_arboretum_details?limit=1",
    "/source-features/krforest_healing_forests?limit=1",
    "/source-features/krforest_barrier_free_trails?limit=1",
    "/source-features/krforest_gardens?limit=1",
    "/source-features/krforest_kid_forests?limit=1",
    "/source-features/krforest_renowned_forests?limit=1",
    "/source-features/krforest_ecotour_places?limit=1",
    "/source-features/krforest_top_mountains?limit=1",
    "/source-features/krforest_trail_grades?limit=1",
    "/source-features/krforest_mountain_infos?limit=1",
    "/source-features/krforest_dulle_sections?limit=1",
    "/source-features/krmount_trail_facilities?limit=1",
    "/source-features/krmount_peaks?limit=1",
)
ROUTES = _BASE_ROUTES + ADDED_ROUTES
EXIT_OK, EXIT_UNREACHABLE, EXIT_CONFIG, EXIT_SKIPPED, EXIT_UNAVAILABLE = 0, 1, 3, 4, 5
#: 한 번도 받지 않은 자료의 problem code(`app.core.problems.ProblemCode.EXPORT_NO_HISTORY`).
NO_HISTORY = "EXPORT_NO_HISTORY"
_PROBLEM_CODE = re.compile(r"^[A-Z][A-Z0-9_]{1,63}$")
_MAX_ERROR_BODY = 4096


def _problem_code(body: bytes) -> str | None:
    """problem+json 본문의 고정 `code`만 읽는다(형식이 다르면 없음). detail 등 다른 값은 출력하지 않는다."""
    try:
        code = json.loads(body[:_MAX_ERROR_BODY]).get("code")
    except (ValueError, AttributeError):
        return None
    return code if isinstance(code, str) and _PROBLEM_CODE.fullmatch(code) else None


def _call(host: str, port: int, path: str, token: str, timeout: float) -> tuple[str, str | None, int]:
    started = monotonic()
    connection = http.client.HTTPConnection(host, port, timeout=timeout)
    code = None
    try:
        connection.request("GET", PREFIX + path, headers={TOKEN_HEADER: token, "Accept-Encoding": "gzip"})
        response = connection.getresponse()
        if 200 <= response.status < 300:
            response.read()  # 본문 직렬화·전송까지 끝까지 데운다. 내용은 버린다.
        else:
            code = _problem_code(response.read(_MAX_ERROR_BODY))
        status = str(response.status)
    except TimeoutError:
        status = "timeout"
    except (OSError, http.client.HTTPException) as exc:
        status = type(exc).__name__
    finally:
        connection.close()
    return status, code, round((monotonic() - started) * 1000)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="배포 직후 loopback export 확인·warm(best-effort)")
    parser.add_argument("--host", default="127.0.0.1", choices=("127.0.0.1", "::1"))
    parser.add_argument("--port", type=int, default=12402)
    parser.add_argument("--timeout-seconds", type=float, default=20.0)
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535 or not 1 <= args.timeout_seconds <= 120:
        parser.error("--port는 1~65535, --timeout-seconds는 1~120이어야 합니다")
    token = os.environ.get(TOKEN_ENV) or ""
    if not token:
        print("export smoke skipped: service export token is not configured (exports are intentionally closed)",
              flush=True)
        return EXIT_SKIPPED
    if len(token) < MIN_TOKEN_LENGTH:
        print(f"export smoke: service export token is set but shorter than {MIN_TOKEN_LENGTH} characters; "
              "exports stay closed (404)", flush=True)
        return EXIT_CONFIG
    counts = {"ok": 0, "not_found": 0, "unreachable": 0, "unavailable": 0, "not_collected": 0}
    for path in ROUTES:
        status, code, latency_ms = _call(args.host, args.port, path, token, args.timeout_seconds)
        suffix = f" {code}" if code else ""
        print(f"GET {PREFIX}{path.split('?', 1)[0]} {status}{suffix} {latency_ms}ms", flush=True)
        if status.isdigit() and 200 <= int(status) < 300:
            counts["ok"] += 1
        elif status == "404":
            counts["not_found"] += 1
        elif not status.isdigit():
            counts["unreachable"] += 1
        elif code == NO_HISTORY and path in ADDED_ROUTES:
            counts["not_collected"] += 1
        else:
            counts["unavailable"] += 1
    del token
    print("export smoke summary: " + " ".join(f"{key}={value}" for key, value in counts.items()), flush=True)
    if counts["not_found"]:
        return EXIT_CONFIG
    if counts["unreachable"]:
        return EXIT_UNREACHABLE
    if counts["unavailable"]:
        return EXIT_UNAVAILABLE
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
