#!/usr/bin/env bash
# 배포 직후 best-effort warm. 배포 성패를 바꾸지 않는다 — 인수 오류(exit 2)를 빼면
# 항상 exit 0이고, 문제는 stderr의 `WARN` 줄로만 남긴다.
#
# 언제 부르나: 배포 lock과 Forest 배포 lease가 풀린 뒤.
#   - 운영 정본인 Manager v2(`ktdctl service-release apply-core-candidate forest ... --confirm`)가 게시에 성공하면
#     승인된 `--source-sha`의 이 스크립트를 자동으로 부른다(kor-travel-docker-manager#651, 상한 600초, 결과는 JSON
#     `post_deploy_warm`). 빼려면 `--skip-post-deploy-warm`을 넘긴다.
#   - legacy `deploy-prod*.sh`(배포 스크립트 안, lock·일정 STOPPED 동안)는 부르지 않는다.
#   - 두 번 불러도 해롭지 않다.
#   - 확인 절차·결과 해석은 docs/runbooks/deployment.md "배포 직후 best-effort warm".
#
# 하는 일:
#   서빙 중인 backend 컨테이너 안에서 loopback으로 서비스 내보내기를 한 번씩(limit=1) 부른다. 토큰은 컨테이너
#   env에서만 읽고(argv·출력 없음) 경로·상태·problem code·지연만 출력한다.
#
# 사용: scripts/post-deploy-warm.sh [--project kor-travel-forest] [--api-port 12402] [--request-timeout 20]
set -uo pipefail

usage() {
  echo "Usage: $0 [--project NAME] [--api-port PORT] [--request-timeout 1-120]" >&2
  exit 2
}

project="kor-travel-forest"
api_port="12402"
request_timeout="20"
while [[ "$#" -gt 0 ]]; do
  [[ "$#" -ge 2 ]] || usage
  case "$1" in
    --project) project="$2" ;;
    --api-port) api_port="$2" ;;
    --request-timeout) request_timeout="$2" ;;
    *) usage ;;
  esac
  shift 2
done
# 컨테이너 안 모듈과 같은 범위로 검사한다(export_smoke 1~120초).
if [[ ! "${project}" =~ ^[a-z0-9][a-z0-9_-]*$ || ! "${api_port}" =~ ^[0-9]{1,5}$
      || ! "${request_timeout}" =~ ^[0-9]{1,3}$ ]] \
   || (( 10#${api_port} < 1 || 10#${api_port} > 65535
         || 10#${request_timeout} < 1 || 10#${request_timeout} > 120 )); then
  echo "post-deploy-warm: invalid arguments" >&2
  usage
fi

backend="${project}-backend-1"
log() { printf 'post-deploy-warm: %s\n' "$*"; }
warn() { printf 'post-deploy-warm: WARN %s\n' "$*" >&2; }
running() { [[ "$(docker inspect -f '{{.State.Running}}' "$1" 2>/dev/null || true)" == "true" ]]; }

# loopback 확인 + warm. 서빙 프로세스의 커넥션·컴파일 캐시를 데운다.
if running "${backend}"; then
  timeout --kill-after=10 "$((request_timeout * 8 + 60))" \
    docker exec "${backend}" python -I -B -m app.deploy.export_smoke \
      --port "${api_port}" --timeout-seconds "${request_timeout}"
  smoke_status=$?
  case "${smoke_status}" in
    0) log "export smoke passed" ;;
    3) warn "export smoke: configuration mismatch (404 with a configured token, or a token shorter than 32 characters) — check FOREST_SERVICE_EXPORT_TOKEN, SERVICE_EXPORT_ALLOWED_CLIENTS_CSV and router settings" ;;
    4) warn "export smoke skipped: no service export token in the backend container (exports are intentionally closed)" ;;
    5) warn "export smoke: some exports are not available (see the problem code per route). EXPORT_NO_HISTORY on a route listed here means the backend sees no data that should already exist: check that it is connected to the right database (DATABASE_URL, volume). Other codes (source not current or disabled) are not a deploy failure" ;;
    1) warn "export smoke: a route timed out or was unreachable; check the port and the backend container" ;;
    *) warn "export smoke did not complete (exit ${smoke_status})" ;;
  esac
else
  warn "${backend} is not running; export smoke skipped"
fi
exit 0
