#!/usr/bin/env bash
set -euo pipefail

# 현재 단일 Compose project에서 admin/gateway 두 서비스만 갱신한다.
# backend/Dagster는 이 스크립트의 Docker 변경 대상이 아니다.
if [[ "$#" != 2 || "$1" != "--host" || -z "$2" ]]; then
  echo "Usage: $0 --host <IPv4 address>" >&2
  exit 2
fi
REMOTE_HOST="$2"
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
python3 "${SCRIPT_DIR}/validate-deploy-host.py" --host "${REMOTE_HOST}" --parse-only
REMOTE_USER="${REMOTE_USER:-digitie}"
REMOTE_APP_DIR="${REMOTE_APP_DIR:-/home/digitie/apps/kor-travel-forest}"
REMOTE_ENV_FILE="${REMOTE_ENV_FILE:-.env.prod}"
COMPOSE_PROJECT_NAME="${COMPOSE_PROJECT_NAME:-kor-travel-forest}"
CANDIDATE_SHA="$(git rev-parse HEAD)"
ALLOW_RELEASE_POINTER_DRIFT="${ALLOW_RELEASE_POINTER_DRIFT:-}"
if [[ -n "${ALLOW_RELEASE_POINTER_DRIFT}" && "${ALLOW_RELEASE_POINTER_DRIFT}" != "forward-fix" ]]; then
  echo "Refusing deployment: ALLOW_RELEASE_POINTER_DRIFT must be empty or forward-fix." >&2
  exit 2
fi
DEPLOY_MODE="${DEPLOY_MODE:-deploy}"
PREBUILT_ADMIN_WEB_IMAGE_ID="${PREBUILT_ADMIN_WEB_IMAGE_ID:-}"
PREBUILT_GATEWAY_IMAGE_ID="${PREBUILT_GATEWAY_IMAGE_ID:-}"
[[ "${DEPLOY_MODE}" == deploy || "${DEPLOY_MODE}" == deploy-prebuilt ]] || { echo "잘못된 관리자 배포 mode입니다." >&2; exit 2; }
if [[ "${DEPLOY_MODE}" == deploy-prebuilt ]]; then
  [[ "${PREBUILT_ADMIN_WEB_IMAGE_ID}" =~ ^sha256:[0-9a-f]{64}$ && "${PREBUILT_GATEWAY_IMAGE_ID}" =~ ^sha256:[0-9a-f]{64}$ ]] || { echo "관리자 사전 빌드 image ID 두 개가 필요합니다." >&2; exit 2; }
else
  PREBUILT_ADMIN_WEB_IMAGE_ID=""
  PREBUILT_GATEWAY_IMAGE_ID=""
fi

[[ "${REMOTE_APP_DIR}" == "/home/digitie/apps/kor-travel-forest" ]] || { echo "승인된 forest checkout만 허용합니다." >&2; exit 2; }
[[ "${REMOTE_ENV_FILE}" == ".env.prod" ]] || { echo "승인된 운영 환경 파일만 허용합니다." >&2; exit 2; }
[[ "${COMPOSE_PROJECT_NAME}" == "kor-travel-forest" ]] || { echo "승인된 Compose project만 허용합니다." >&2; exit 2; }

# 주소 정본은 Manager registry다. 복사/생성 전에 실제 효과를 확인한다.
ssh "${REMOTE_USER}@${REMOTE_HOST}" "python3 - --host '${REMOTE_HOST}' --env-file '${REMOTE_APP_DIR}/${REMOTE_ENV_FILE}'" < "${SCRIPT_DIR}/validate-deploy-host.py"

# 새 release를 복사하기 전에 환경과 port를 먼저 확인한다. listener 충돌 때문에
# 실패한 배포가 공유 checkout의 비추적 파일을 삭제·교체하지 않도록 한다.
ssh "${REMOTE_USER}@${REMOTE_HOST}" \
  "REMOTE_APP_DIR='${REMOTE_APP_DIR}' REMOTE_ENV_FILE='${REMOTE_ENV_FILE}' bash -s" <<'PREFLIGHT'
set -euo pipefail
[[ -f "${REMOTE_APP_DIR}/${REMOTE_ENV_FILE}" && -r "${REMOTE_APP_DIR}/${REMOTE_ENV_FILE}" ]] || { echo "운영 환경 파일이 없습니다." >&2; exit 2; }
for key in FOREST_UI_SESSION_SECRET FOREST_ADMIN_WRITE_TOKEN FOREST_UI_PUBLIC_ORIGIN NEXT_PUBLIC_VWORLD_API_KEY; do
  grep -Eq "^${key}=.+" "${REMOTE_APP_DIR}/${REMOTE_ENV_FILE}" || { echo "${key}가 설정되지 않았습니다." >&2; exit 2; }
done
# 로그인은 해시로만 한다. 작은따옴표가 없으면 compose가 `$` 뒤를 변수로 읽어 해시를 깨뜨린다. 값은 출력하지 않는다.
grep -Eq "^FOREST_UI_PASSWORD='pbkdf2_sha256\\\$[0-9]+\\\$[A-Za-z0-9_-]+\\\$[A-Za-z0-9_-]{43}'\$" "${REMOTE_APP_DIR}/${REMOTE_ENV_FILE}" || {
  echo "FOREST_UI_PASSWORD는 작은따옴표로 감싼 PBKDF2 해시여야 합니다(docs/admin-password-rotation.md)." >&2; exit 2;
}
# Dagster는 공용 제어 평면이다 — 운영 UI는 공용 webserver(loopback 11002)만 부른다. 옛 값(전용 webserver 14004)이
# 남아 있으면 지워진 webserver를 부르게 되므로 배포하지 않는다. 비우면 compose 기본값(11002)이다.
dagster_url="$({ grep -E '^FOREST_DAGSTER_INTERNAL_URL=' "${REMOTE_APP_DIR}/${REMOTE_ENV_FILE}" || true; } | tail -n 1 | cut -d= -f2- | tr -d "\"'")"
if [[ -n "${dagster_url}" && "${dagster_url}" != "http://127.0.0.1:11002" ]]; then
  echo "FOREST_DAGSTER_INTERNAL_URL은 비우거나 http://127.0.0.1:11002(공용 Dagster webserver)여야 합니다: ${dagster_url}" >&2
  exit 2
fi
unset dagster_url
write_token="$(grep -E '^FOREST_ADMIN_WRITE_TOKEN=' "${REMOTE_APP_DIR}/${REMOTE_ENV_FILE}" | tail -n 1 | cut -d= -f2-)"
[[ ${#write_token} -ge 32 ]] || { echo "FOREST_ADMIN_WRITE_TOKEN은 32자 이상이어야 합니다." >&2; exit 2; }
admin_check="$(curl --fail --silent --show-error --max-time 5 -H @- http://127.0.0.1:12402/v1/admin/me <<<"X-Forest-Admin-Token: ${write_token}
X-Forest-Admin-Roles: viewer")" || {
  echo "관리자 토큰이 맞는 backend를 먼저 배포해야 합니다." >&2; exit 2;
}
unset write_token
grep -Fq '"roles":' <<<"${admin_check}" || {
  echo "backend 관리자 API 응답 계약이 일치하지 않습니다." >&2; exit 2;
}
unset admin_check
port_from_env() {
  local key="$1" fallback="$2" line value
  line="$(grep -E "^${key}=" "${REMOTE_APP_DIR}/${REMOTE_ENV_FILE}" || true)"
  value="$(printf '%s\n' "${line}" | tail -n 1 | cut -d= -f2-)"
  printf '%s' "${value:-${fallback}}"
}
running="$(docker compose --project-name kor-travel-forest --env-file "${REMOTE_APP_DIR}/${REMOTE_ENV_FILE}" -f "${REMOTE_APP_DIR}/docker-compose.forest-admin.yml" ps --services --status running || true)"
for pair in "forest-api-gateway:$(port_from_env FOREST_PUBLIC_API_PORT 12401)" "forest-admin-web:$(port_from_env FOREST_PUBLIC_WEB_PORT 12405)"; do
  service="${pair%%:*}"; port="${pair##*:}"
  if ! grep -qx "${service}" <<<"${running}" && ss -lnt "( sport = :${port} )" | grep -q ":${port}"; then
    echo "${port}가 이미 사용 중입니다. 기존 listener를 중단하지 않았습니다." >&2
    exit 2
  fi
done
PREFLIGHT

archive="$(mktemp -p /tmp kor-travel-forest-admin.XXXXXX.tgz)"
remote_stage=""
cleanup_local() {
  rm -f -- "${archive}"
  if [[ "${remote_stage}" =~ ^/home/digitie/apps/\.kor-travel-forest-build/forest-deploy\.[A-Za-z0-9_]+$ ]]; then
    ssh "${REMOTE_USER}@${REMOTE_HOST}" "rm -f -- '${remote_stage}/archive.tgz'; rmdir -- '${remote_stage}' 2>/dev/null || true" || true
  fi
}
trap cleanup_local EXIT

remote_stage="$(ssh "${REMOTE_USER}@${REMOTE_HOST}" "python3 - --app-dir '${REMOTE_APP_DIR}'" < "${SCRIPT_DIR}/prepare-deploy-storage.py")"
[[ "${remote_stage}" =~ ^/home/digitie/apps/\.kor-travel-forest-build/forest-deploy\.[A-Za-z0-9_]+$ ]] || { echo "잘못된 staging 경로입니다." >&2; exit 2; }
remote_archive="${remote_stage}/archive.tgz"
git archive --format=tar.gz --output="${archive}" HEAD
ssh "${REMOTE_USER}@${REMOTE_HOST}" "mkdir -p '${REMOTE_APP_DIR}'"
scp "${archive}" "${REMOTE_USER}@${REMOTE_HOST}:${remote_archive}"

ssh "${REMOTE_USER}@${REMOTE_HOST}" \
  "REMOTE_APP_DIR='${REMOTE_APP_DIR}' REMOTE_ENV_FILE='${REMOTE_ENV_FILE}' REMOTE_ARCHIVE='${remote_archive}' REMOTE_STAGE='${remote_stage}' CANDIDATE_SHA='${CANDIDATE_SHA}' DEPLOY_MODE='${DEPLOY_MODE}' PREBUILT_ADMIN_WEB_IMAGE_ID='${PREBUILT_ADMIN_WEB_IMAGE_ID}' PREBUILT_GATEWAY_IMAGE_ID='${PREBUILT_GATEWAY_IMAGE_ID}' ALLOW_RELEASE_POINTER_DRIFT='${ALLOW_RELEASE_POINTER_DRIFT}' bash -s" <<'REMOTE'
set -euo pipefail
admin_deploy_mode="${DEPLOY_MODE:-deploy}"
prebuilt_admin_id="${PREBUILT_ADMIN_WEB_IMAGE_ID:-}"
prebuilt_gateway_id="${PREBUILT_GATEWAY_IMAGE_ID:-}"
readonly admin_deploy_mode prebuilt_admin_id prebuilt_gateway_id
[[ "${admin_deploy_mode}" == deploy || "${admin_deploy_mode}" == deploy-prebuilt ]] || { echo "잘못된 관리자 배포 mode입니다." >&2; exit 2; }
[[ -f "${REMOTE_APP_DIR}/${REMOTE_ENV_FILE}" && -r "${REMOTE_APP_DIR}/${REMOTE_ENV_FILE}" ]] || { echo "운영 환경 파일이 없습니다." >&2; exit 2; }
# backend 동기화·빌드와 Dagster Compose 교체가 끝날 때까지 같은 checkout을 건드리지 않는다.
release_lock_path="/home/digitie/apps/.kor-travel-forest-build/.kor-travel-forest-deploy.lock"
[[ ! -L "${release_lock_path}" ]] || { echo "Refusing deployment: symlink lock." >&2; exit 2; }
exec 9>"${release_lock_path}"
flock -n 9 || { echo "공유 checkout을 다른 배포가 변경 중입니다." >&2; exit 2; }
port_from_env() {
  local key="$1" fallback="$2" line value
  line="$(grep -E "^${key}=" "${REMOTE_APP_DIR}/${REMOTE_ENV_FILE}" || true)"
  value="$(printf '%s\n' "${line}" | tail -n 1 | cut -d= -f2-)"
  printf '%s' "${value:-${fallback}}"
}
[[ "${REMOTE_STAGE}" =~ ^/home/digitie/apps/\.kor-travel-forest-build/forest-deploy\.[A-Za-z0-9_]+$ && ! -L "${REMOTE_STAGE}" ]] || { echo "잘못된 staging 경로입니다." >&2; exit 2; }
[[ "${REMOTE_ARCHIVE}" == "${REMOTE_STAGE}/archive.tgz" ]] || { echo "잘못된 staging archive입니다." >&2; exit 2; }
stage="${REMOTE_STAGE}/source"
mkdir -m 700 "${stage}"
cleanup() { rm -rf -- "${REMOTE_STAGE}"; }
trap cleanup EXIT
tar -xzf "${REMOTE_ARCHIVE}" -C "${stage}"
# Manager current release 표식(ADR-60): checkout과 컨테이너를 바꾸기 전에 실행 이미지가 current와 같아야 한다.
source "${stage}/scripts/manager-release-pointer.sh"
require_release_pointer_in_sync || exit 2
# 두 배포가 같은 checkout을 쓴다. 관리자 동기화도 backend staging 증거를
# 무효화해야 수동 remote 재시도에서 혼합 파일을 release로 오인하지 않는다.
rm -f -- "${REMOTE_APP_DIR}/.staged-release-sha"
rsync -a --exclude="${REMOTE_ENV_FILE}" --exclude=".env.server14" --exclude=".env.server14.legacy" --exclude=".env.server14.shared-dagster-cutover" --exclude=".env.prod.legacy" --exclude="backups/" "${stage}/" "${REMOTE_APP_DIR}/"
# BEGIN retired-file prune
# 과거 release에서만 있던 정확한 파일을 지운다. `--delete`로 checkout의 알려지지 않은 운영 파일을
# 넓게 지우지 않는다. 각 파일은 이번 archive에 없을 때만, 일반 파일(심볼릭 링크 아님)일 때만 지운다.
# - middleware.ts: Next.js 16은 `proxy.ts`와 이전 `middleware.ts`가 함께 있으면 build를 중단한다.
# - vworld-map.tsx·vworld-map.test.tsx·vworld-style.ts: #70의 손으로 쓴 지도 셸. maplibre-vworld-react로 되돌린
#   뒤에도 남으면 `next build`가 걷어낸 `supercluster` import를 type-check하다 실패한다.
retired_files=(
  "packages/kor-travel-forest-admin/frontend/middleware.ts"
  "packages/kor-travel-forest-admin/frontend/components/vworld-map.tsx"
  "packages/kor-travel-forest-admin/frontend/components/vworld-map.test.tsx"
  "packages/kor-travel-forest-admin/frontend/lib/vworld-style.ts"
)
for retired in "${retired_files[@]}"; do
  if [[ ! -e "${stage}/${retired}" && -f "${REMOTE_APP_DIR}/${retired}" && ! -L "${REMOTE_APP_DIR}/${retired}" ]]; then
    rm -f -- "${REMOTE_APP_DIR}/${retired}"
    echo "지난 release 파일 제거: ${retired}"
  fi
done
# END retired-file prune
cd "${REMOTE_APP_DIR}"

# api-gateway는 설정 파일을 bind mount한다. image digest만으로는 파일 내용 변경을
# 감지하지 못하므로, 이 전용 두 서비스를 명시적으로 재생성해 공개 allowlist가
# 이전 설정에 머무르지 않게 한다. 같은 project의 backend/code-server를
# orphan으로 지우지 않도록 아래 명시한 두 서비스만 갱신한다.
# 비밀번호 저장소(볼륨·파일·계정·이미지 기능)를 Manager의 관문으로 확인한다. 통과(0)가 아니면 컨테이너를 바꾸지 않는다.
# compose 출력에는 비밀값이 있으므로 파이프로만 넘긴다.
require_password_gate() {
  docker compose --project-name kor-travel-forest --env-file "${REMOTE_ENV_FILE}" "$@" config --format json \
    | sudo -n "${ktdctl}" ui-password gate forest "${gate_image[@]}" || {
    echo "관리자 비밀번호 저장소가 준비되지 않았거나 확인할 수 없습니다. 배포를 멈춥니다(Manager docs/ui-password.md)." >&2
    exit 2
  }
}
ktdctl=/opt/kor-travel-docker-manager/backend/.venv/bin/ktdctl
# BEGIN admin replacement gate
if [[ "${admin_deploy_mode}" == deploy-prebuilt ]]; then
  gate_image=(--image "${prebuilt_admin_id}")
  prebuilt_admin_compose="${stage}/prebuilt-admin-compose.json"
  python3 ./scripts/verify-prebuilt-handoff.py --admin-overlay --revision "${CANDIDATE_SHA}" \
    --admin-image-id "${prebuilt_admin_id}" --gateway-image-id "${prebuilt_gateway_id}" > "${prebuilt_admin_compose}"
  require_password_gate -f docker-compose.forest-admin.yml -f "${prebuilt_admin_compose}"
  FOREST_ADMIN_RELEASE_SHA="${CANDIDATE_SHA}" docker compose --project-name kor-travel-forest --env-file "${REMOTE_ENV_FILE}" -f docker-compose.forest-admin.yml -f "${prebuilt_admin_compose}" up -d --no-build --pull never --no-deps --force-recreate forest-api-gateway forest-admin-web
else
gate_image=()
require_password_gate -f docker-compose.forest-admin.yml
FOREST_ADMIN_RELEASE_SHA="${CANDIDATE_SHA}" docker compose --project-name kor-travel-forest --env-file "${REMOTE_ENV_FILE}" -f docker-compose.forest-admin.yml up -d --build --force-recreate forest-api-gateway forest-admin-web
fi
# END admin replacement gate
api_port="$(port_from_env FOREST_PUBLIC_API_PORT 12401)"
web_port="$(port_from_env FOREST_PUBLIC_WEB_PORT 12405)"
for url in "http://127.0.0.1:${api_port}/health" "http://127.0.0.1:${web_port}/login"; do
  ready=false
  for attempt in $(seq 1 20); do
    if curl --fail --silent --show-error --max-time 5 "${url}" >/dev/null; then
      ready=true
      break
    fi
    sleep 3
  done
  "${ready}" || { echo "health check 시간 초과: ${url}" >&2; exit 1; }
done
printf '%s\n' "${CANDIDATE_SHA}" > .forest-admin-release-sha
chmod 600 .forest-admin-release-sha
# health 뒤에만 새 current를 발행한다. 이 배포는 migrate를 바꾸지 않으므로 현재 표식의 migrate ID를 넘긴다.
publish_release_pointer_keeping_migrate
REMOTE

echo "forest admin 배포 완료: ${CANDIDATE_SHA}"
