#!/usr/bin/env bash
set -euo pipefail

# Manager registry가 forest 소유 호스트임을 확인한 뒤 실행하는 deploy 단계다. 공용 DB 대상은 아래 DSN 검사가 고정한다. 로컬 Git checkout은
# 필요하지 않으며,
# deploy-prod.sh가 옮겨 둔 소스와 미리 만든 이미지로만 배포한다. 운영 서버에서 이미지를 만들지 않는다.
if [[ "$#" != 2 || "$1" != "--host" || -z "$2" ]]; then
  echo "Usage: $0 --host <IPv4 address>" >&2
  exit 2
fi
if [[ "${DEPLOY_MODE:-}" != "deploy-prebuilt" ]]; then
  echo "Refusing production deployment: DEPLOY_MODE must be deploy-prebuilt." >&2
  exit 2
fi
REMOTE_HOST="$2"
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
python3 "${SCRIPT_DIR}/validate-deploy-host.py" --host "${REMOTE_HOST}" --parse-only
REMOTE_APP_DIR="${REMOTE_APP_DIR:-/home/digitie/apps/kor-travel-forest}"
REMOTE_ENV_FILE="${REMOTE_ENV_FILE:-.env.prod}"
COMPOSE_PROJECT_NAME="${COMPOSE_PROJECT_NAME:-kor-travel-forest}"
CANDIDATE_SHA="${CANDIDATE_SHA:?set the staged candidate SHA}"
RELEASE_MANIFEST_FILE="${REMOTE_APP_DIR}/.release-sha"

if [[ "${REMOTE_APP_DIR}" != "/home/digitie/apps/kor-travel-forest" ]]; then
  echo "Refusing production deployment: only the approved app directory may be used." >&2
  exit 2
fi
if [[ "${REMOTE_ENV_FILE}" != ".env.prod" || "${COMPOSE_PROJECT_NAME}" != "kor-travel-forest" ]]; then
  echo "Refusing production deployment: unexpected environment file or Compose project." >&2
  exit 2
fi
if [[ ! "${CANDIDATE_SHA}" =~ ^[0-9a-f]{40}$ ]]; then
  echo "Refusing production deployment: candidate SHA must be a full Git SHA." >&2
  exit 2
fi
if [[ "$(pwd -P)" != "$(realpath -e -- "${REMOTE_APP_DIR}")" || ! -f "${REMOTE_ENV_FILE}" || ! -r "${REMOTE_ENV_FILE}" ]]; then
  echo "Refusing production deployment: run from the staged approved app directory with its environment file." >&2
  exit 2
fi
python3 "${SCRIPT_DIR}/validate-deploy-host.py" --host "${REMOTE_HOST}" --env-file "${REMOTE_APP_DIR}/${REMOTE_ENV_FILE}"
python3 "${SCRIPT_DIR}/prepare-deploy-storage.py" --app-dir "${REMOTE_APP_DIR}" --check-only

# 부른 쪽이 이미 이 lock을 FD 9로 잡고 있으면 그대로 쓰고, 아니면 여기서 잡는다.
# 경로가 다른 FD는 재사용하지 않는다.
release_lock_path="/home/digitie/apps/.kor-travel-forest-build/.kor-travel-forest-deploy.lock"
[[ ! -L "${release_lock_path}" ]] || { echo "Refusing deployment: symlink lock." >&2; exit 2; }
if [[ "$(readlink -f "/proc/$$/fd/9" 2>/dev/null || true)" != "$(realpath -m -- "${release_lock_path}")" ]]; then
  # 새로 만들 때도 소유자만 쓸 수 있게 한다. 이미 있는 파일의 권한은 바뀌지 않는다.
  previous_umask="$(umask)"; umask 077
  exec 9>"${release_lock_path}"
  umask "${previous_umask}"
fi
flock -n 9 || { echo "Refusing production deployment: shared checkout is being changed." >&2; exit 2; }
if [[ ! -f "${RELEASE_MANIFEST_FILE}" || -L "${RELEASE_MANIFEST_FILE}" ]] \
  || [[ "$(tr -d '\r\n' < "${RELEASE_MANIFEST_FILE}")" != "${CANDIDATE_SHA}" ]]; then
  echo "Refusing production deployment: staged release manifest does not match candidate." >&2
  exit 2
fi
bash ./scripts/verify-release-stage.sh "${REMOTE_APP_DIR}" "${CANDIDATE_SHA}"

# 외부 controller의 strict 선택과 고정 receipt는 운영 env가 덮어쓰지 못한다.
prebuilt_handoff_file="${PREBUILT_HANDOFF_FILE:-}"
prebuilt_handoff_sha256="${PREBUILT_HANDOFF_SHA256:-}"
readonly prebuilt_handoff_file prebuilt_handoff_sha256
set -a
source "${REMOTE_ENV_FILE}"
set +a

require_exact() {
  local name="$1"
  local expected="$2"
  local actual="${!name-}"
  if [[ "${actual}" != "${expected}" ]]; then
    echo "Refusing production deployment: ${name}=${actual@Q}, expected ${expected@Q}." >&2
    exit 2
  fi
}

require_exact PUBLIC_API_PORT 12402
require_exact ENABLE_SCHEDULER true
require_exact RUN_DB_MIGRATIONS true
require_exact BACKUP_DIR /app/backups
if [[ ! "${DATABASE_URL:-}" =~ ^postgresql\+asyncpg://[^@]+@127\.0\.0\.1:11000/kor_travel_forest$ ]]; then
  echo "Refusing production deployment: DATABASE_URL must target the Manager shared application DB." >&2
  exit 2
fi
# 공식 배포는 호스트별 Manager 정본만 소비한다. show는 준비/설치/서비스 변경을 하지 않는다.
manager_instance_config() {
  python3 "${SCRIPT_DIR}/validate-deploy-host.py" --host "${REMOTE_HOST}" \
    --env-file "${REMOTE_APP_DIR}/${REMOTE_ENV_FILE}" --instance-config
}
verify_manager_instance_config() {
  local current
  current="$(manager_instance_config)" || return 2
  if [[ "${current}" != "${MANAGER_INSTANCE_CONFIG_JSON}" ]]; then
    echo "Refusing production deployment: Manager instance configuration changed." >&2
    return 2
  fi
}
MANAGER_INSTANCE_CONFIG_JSON="$(manager_instance_config)" || exit 2
manager_instance_path="$(printf '%s' "${MANAGER_INSTANCE_CONFIG_JSON}" | python3 -c 'import json,sys; print(json.load(sys.stdin)["path"])')" || exit 2
if [[ -n "${KOR_TRAVEL_DAGSTER_SHARED_INSTANCE_CONFIG:-}" && "${KOR_TRAVEL_DAGSTER_SHARED_INSTANCE_CONFIG}" != "${manager_instance_path}" ]]; then
  echo "Refusing production deployment: independent instance configuration override." >&2
  exit 2
fi
export KOR_TRAVEL_DAGSTER_SHARED_INSTANCE_CONFIG="${manager_instance_path}"

RUNTIME_ENV_FILE="$(mktemp "${REMOTE_APP_DIR}/.env.prod.runtime.XXXXXX")"
PREBUILT_COMPOSE_FILE=""
cleanup_remote() {
  local exit_status=$?
  set +e
  # 실패해도 여기서 되돌리지 않는다. 복구는 이 스크립트를 부른 쪽이 정한다.
  if [[ -n "${PREBUILT_COMPOSE_FILE:-}" ]]; then
    rm -f -- "${PREBUILT_COMPOSE_FILE}"
  fi
  rm -f -- "${RUNTIME_ENV_FILE}"
  exit "${exit_status}"
}
trap cleanup_remote EXIT
awk '!/^(RELEASE_SHA|BACKEND_RUNTIME_IMAGE|KOR_TRAVEL_DAGSTER_SHARED_INSTANCE_CONFIG)=/' "${REMOTE_ENV_FILE}" > "${RUNTIME_ENV_FILE}"
printf 'RELEASE_SHA=%s\n' "${CANDIDATE_SHA}" >> "${RUNTIME_ENV_FILE}"
printf 'KOR_TRAVEL_DAGSTER_SHARED_INSTANCE_CONFIG=%s\n' \
  "${KOR_TRAVEL_DAGSTER_SHARED_INSTANCE_CONFIG}" >> "${RUNTIME_ENV_FILE}"
chmod 600 "${RUNTIME_ENV_FILE}"
# 백엔드 계열 이미지는 release마다 자기 태그를 받는다. migrate·Dagster 서비스도 같은 이미지로 뜬다. env 파일에 두면
# 다음 release가 옛 태그를 읽으므로 셸 env로만 준다(셸 env가 --env-file보다 우선한다).
export BACKEND_RUNTIME_IMAGE="kor-travel-forest-backend:rel-${CANDIDATE_SHA:0:12}"
# 위 `set -a; source`는 env 파일의 `RELEASE_SHA=` 줄도 셸 env로 export한다. 셸 env가 --env-file보다
# 우선하므로 runtime env에서 그 줄을 지운 것만으로는 옛 SHA가 이긴다. 셸 env도 candidate로 덮는다.
export RELEASE_SHA="${CANDIDATE_SHA}"

# provider 자격증명 암호화 키(common AC-16)는 n150 공용 `/opt/kor-travel-docker-manager/.env`(root 0600)의
# `KOR_TRAVEL_FOREST_CREDENTIAL_ENCRYPTION_KEY` **한 줄만** 읽어 셸 env로 준다(docs/plans/credential-key-naming-alignment.md).
# 공용 .env 전체를 --env-file로 넘기지 않는다 — `KT_OPS_*` 등 다른 이름이 forest compose에 섞인다. 셸 env는 --env-file보다
# 우선하고, compose가 컨테이너 안 이름 `FOREST_CREDENTIAL_ENCRYPTION_KEY`로 매핑한다(없으면 옛 이름으로 대체, 릴리스 N 동안).
# runtime env 사본에는 쓰지 않고 값은 출력하지 않는다.
SHARED_MANAGER_ENV_FILE="/opt/kor-travel-docker-manager/.env"
if forest_credential_key="$(sudo -n sed -n 's/^KOR_TRAVEL_FOREST_CREDENTIAL_ENCRYPTION_KEY=//p'       "${SHARED_MANAGER_ENV_FILE}" 2>/dev/null | tail -n 1)" && [[ -n "${forest_credential_key}" ]]; then
  export KOR_TRAVEL_FOREST_CREDENTIAL_ENCRYPTION_KEY="${forest_credential_key}"
else
  echo "WARN: KOR_TRAVEL_FOREST_CREDENTIAL_ENCRYPTION_KEY missing in ${SHARED_MANAGER_ENV_FILE}; falling back to FOREST_CREDENTIAL_ENCRYPTION_KEY from ${REMOTE_ENV_FILE}." >&2
fi
unset forest_credential_key

# 공용 Dagster 제어 평면(kor-travel-docker-manager ADR-54). 이 프로젝트의 Dagster 프로세스는 code-server
# 하나이고, 공용 daemon·webserver가 그것을 location `kor-travel-forest`로 싣는다. 비밀번호는 Manager의
# `x-dagster-shared-control-env`와 같은 규칙이다 — URL에 그대로 들어가므로 URI unreserved 문자만 받는다.
if [[ ! "${KOR_TRAVEL_DAGSTER_SHARED_APP_PASSWORD:-}" =~ ^[A-Za-z0-9._~-]+$ ]]; then
  echo "Refusing production deployment: KOR_TRAVEL_DAGSTER_SHARED_APP_PASSWORD must be the Manager shared Dagster password (URI-unreserved characters)." >&2
  exit 2
fi
# staged release의 추적 파일을 그대로 쓴다. 호스트에 따로 설치한 사본은 없다.
FOREST_OVERRIDE_FILE="${REMOTE_APP_DIR}/forest.override.yml"

compose() {
  local extra=()
  if [[ -n "${PREBUILT_COMPOSE_FILE}" ]]; then
    extra=(-f "${PREBUILT_COMPOSE_FILE}")
  fi
  docker compose --project-name "${COMPOSE_PROJECT_NAME}" --env-file "${RUNTIME_ENV_FILE}" -f docker-compose.yml -f docker-compose.shared.yml -f "${FOREST_OVERRIDE_FILE}" "${extra[@]}" "$@"
}

verify_legacy_compose() {
  "$@" config --format json | python3 "${SCRIPT_DIR}/verify-forest-override.py" --legacy-replacement
}

strict_prebuilt_gate() {
  python3 "${SCRIPT_DIR}/verify-prebuilt-handoff.py" \
    --receipt "${prebuilt_handoff_file}" --sha256 "${prebuilt_handoff_sha256}" \
    --revision "${CANDIDATE_SHA}" "$@"
}

shared_dagster_graphql_url="http://127.0.0.1:11002/graphql"
# 이 이미지의 dagster 버전 — 컨테이너를 네트워크 없이 잠깐 띄워 묻는다(서비스를 바꾸지 않는다).
image_dagster_version() {
  docker run --rm --network none --entrypoint python "${BACKEND_RUNTIME_IMAGE}" -I -c 'import importlib.metadata as m; print(m.version("dagster"))'
}
# 공용 Dagster 제어 평면(호스트 webserver)의 dagster 버전.
shared_dagster_version() {
  curl -fsS --max-time 20 -H 'Content-Type: application/json' -d '{"query":"{ version }"}' "${shared_dagster_graphql_url}" |
    python3 -c 'import json,sys; print(json.load(sys.stdin)["data"]["version"])'
}
# 앱의 dagster($1)를 공용 host($2)에서 돌릴 수 있는가 — 같은 minor이고 host보다 높지 않아야 한다. 정식 X.Y.Z가 아니면(빈 값, 사전 배포) 거부한다.
# 같은 함수가 Manager(scripts/dagster-shared-cutover.sh)·transport·forest(scripts/deploy-prod-remote.sh)에 있다. 바꾸면 셋을 함께 바꾼다.
dagster_runs_on_host() {
  [[ "$1" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ && "$2" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || return 1
  [[ "${1%.*}" == "${2%.*}" ]] && ((10#${1##*.} <= 10#${2##*.}))
}
# The manager workspace and registry pin this location to 12406. Validate the tracked overlay and its
# rendered effect before any image build or container replacement.
# Manager current release 표식(ADR-60): 실행 중 이미지가 current와 다르면 어떤 파일·컨테이너도 바꾸기 전에 멈춘다.
source "${SCRIPT_DIR}/manager-release-pointer.sh"
require_release_pointer_in_sync || exit 2
# Check the staged model before replacing anything.
if [[ ! -f "${FOREST_OVERRIDE_FILE}" || -L "${FOREST_OVERRIDE_FILE}" ]]; then
  echo "Refusing production deployment: staged release is missing a regular forest.override.yml." >&2
  exit 2
fi
verify_legacy_compose compose || exit 2
PREBUILT_COMPOSE_FILE="$(mktemp "${REMOTE_APP_DIR}/.prebuilt-compose.XXXXXX.json")"
strict_prebuilt_gate --overlay > "${PREBUILT_COMPOSE_FILE}"
verify_legacy_compose compose || exit 2

# code-server의 dagster는 공용 plane 호스트와 같은 minor이고 호스트보다 높지 않아야 한다. 높으면 공용 webserver가 unhealthy가 되어
# 다른 테넌트까지 내려간다(버전 상한). 호스트를 먼저 올리므로 앱은 한동안 더 낮은 patch로 돈다(Manager docs/dagster-host-upgrade.md).
# 컨테이너를 바꾸기 전에 본다.
image_version="$(image_dagster_version)" || { echo "Refusing production deployment: cannot read the dagster version of ${BACKEND_RUNTIME_IMAGE}." >&2; exit 1; }
host_version="$(shared_dagster_version)" || { echo "Refusing production deployment: cannot ask the shared Dagster webserver for its version." >&2; exit 1; }
if ! dagster_runs_on_host "${image_version}" "${host_version}"; then
  echo "Refusing production deployment: ${BACKEND_RUNTIME_IMAGE} has dagster ${image_version}, the shared Dagster plane runs ${host_version} — pin backend/pyproject.toml to the same minor, at or below the host version." >&2
  exit 2
fi

dagster_code_server="${COMPOSE_PROJECT_NAME}-dagster-code-server-1"
dagster_location="kor-travel-forest"
# 공용 webserver의 loopback(인증 없음, host network).
dagster_graphql_url="http://127.0.0.1:11002/graphql"
dagster_workspace_query='{"query":"{workspaceOrError{__typename ... on Workspace{locationEntries{name locationOrLoadError{__typename}}}}}"}'
# 공용 webserver가 이 location을 무엇으로 싣고 있는가 — RepositoryLocation·PythonError 등, 없으면 absent.
location_state() {
  curl -fsS --max-time 20 -H 'Content-Type: application/json' -d "${dagster_workspace_query}" "${dagster_graphql_url}" |
    python3 -c 'import json,sys; w=json.load(sys.stdin)["data"]["workspaceOrError"]; assert w["__typename"] == "Workspace", w; got={e["name"]: (e["locationOrLoadError"] or {}).get("__typename") for e in w["locationEntries"]}; print(got.get(sys.argv[1]) or "absent")' "${dagster_location}"
}
wait_code_server_health() {
  # 실행 중이고 아직 `starting`이면 compose healthcheck의 냉기동 창만큼 기다린다(`docker-compose.shared.yml`
  # dagster-code-server: start_period 600초 + interval 90초 + timeout 10초 = 700초). start_period 안에서는
  # start_interval(5초)마다 probe하므로 그 안에 뜬 자식은 늦어도 창 끝 뒤 첫 interval probe(+timeout)에 healthy가 된다.
  # compose 값을 바꾸면 이 값도 바꾼다(`test_code_server_health_wait_matches_the_compose_healthcheck`가 대조).
  # unhealthy·정지 등 다른 상태는 기존 5분(60×5초) 예산이다.
  local health="" attempt=0 limit start_wait_seconds=700
  while :; do
    attempt=$((attempt + 1))
    health="$(docker inspect -f '{{.State.Running}} {{if .State.Health}}{{.State.Health.Status}}{{else}}missing{{end}}' "${dagster_code_server}" 2>/dev/null || true)"
    if [[ "${health}" == "true healthy" ]]; then
      return 0
    fi
    limit=60
    if [[ "${health}" == "true starting" ]]; then
      limit=$(((start_wait_seconds + 4) / 5))
    fi
    if ((attempt >= limit)); then
      echo "Dagster code-server가 healthy가 되지 않았다: ${dagster_code_server} (${health:-missing})" >&2
      return 1
    fi
    sleep 5
  done
}
wait_location_loaded() {
  local state="" attempt
  for attempt in $(seq 1 36); do
    state="$(location_state 2>/dev/null || true)"
    if [[ "${state}" == "RepositoryLocation" ]]; then
      return 0
    fi
    if [[ "${attempt}" == "36" ]]; then
      echo "공용 Dagster webserver가 ${dagster_location}을 싣지 못했다: ${state:-조회 실패}" >&2
      return 1
    fi
    sleep 5
  done
}
# 공용 Dagster가 이 location을 싣고 있고 옛 daemon·webserver가 없을 때만 바꾼다. 실제 상태로 본다.
plane_state="$(location_state)" || { echo "Refusing production deployment: cannot ask the shared Dagster webserver (${dagster_graphql_url}) for its workspace." >&2; exit 1; }
if [[ "${plane_state}" == "absent" ]]; then
  echo "Refusing production deployment: the shared Dagster plane does not list ${dagster_location}." >&2
  exit 2
fi
for legacy in dagster-daemon dagster-webserver; do
  if [[ "$(docker inspect -f '{{.State.Running}}' "${COMPOSE_PROJECT_NAME}-${legacy}-1" 2>/dev/null || true)" == true ]]; then
    echo "Refusing production deployment: the old ${legacy} still runs next to the shared plane (double fire)." >&2
    exit 2
  fi
done

# BEGIN replacement gate
verify_manager_instance_config || exit 2
# 모든 준비 뒤 최신 state·run5·worker·STOPPED를 재검산한다. busy는 대기 없이 실패한다.
# 이 probe와 Compose launch 사이에는 원자적 fence가 없다.
verify_legacy_compose compose || exit 2
strict_prebuilt_gate
compose up -d --no-build --pull never --no-deps backend dagster-code-server
# END replacement gate
compose ps
# Compose가 컨테이너를 만들었다는 것과 공용 plane이 이 location을 다시 싣는 것은 다르다.
wait_code_server_health
wait_location_loaded
health_payload=""
for attempt in $(seq 1 30); do
  # DB까지 준비된 뒤에 도는 커밋을 읽는다.
  if curl -fsS -o /dev/null "http://127.0.0.1:${PUBLIC_API_PORT:-12402}/readyz" 2>/dev/null \
      && health_payload="$(curl -fsS "http://127.0.0.1:${PUBLIC_API_PORT:-12402}/health" 2>/dev/null)"; then
    break
  fi
  if [[ "${attempt}" == "30" ]]; then
    echo "backend did not become ready within 60 seconds" >&2
    exit 1
  fi
  sleep 2
done
if ! grep -Fq "\"release_sha\":\"${CANDIDATE_SHA}\"" <<<"${health_payload}"; then
  echo "deployed health release_sha does not match candidate ${CANDIDATE_SHA}: ${health_payload}" >&2
  exit 1
fi
# health 뒤에만 실제 실행 이미지를 Manager current로 발행한다. migrate는 one-shot이라 resolved 이미지 ID를 명시한다.
migrate_image_id=""
if migrate_image_ref="$(compose config --format json | python3 -c 'import json,sys; print(json.load(sys.stdin)["services"]["migrate"]["image"])')"; then
  migrate_image_id="$(docker image inspect -f '{{.Id}}' "${migrate_image_ref}")" || migrate_image_id=""
fi
publish_release_pointer "${migrate_image_id}"
