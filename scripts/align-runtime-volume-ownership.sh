#!/usr/bin/env bash
# backend 이미지가 root에서 uid·gid 10001(appuser)로 바뀐 뒤(T-510, backend/Dockerfile `USER 10001:10001`) 옛 root 이미지가
# 운영 볼륨에 남긴 파일을 그 소유로 맞춘다. 멱등이다 — 이미 10001인 항목은 건드리지 않는다. 옛 root 이미지로 되돌려도
# root는 이 파일을 그대로 읽고 쓰므로 rollback을 막지 않는다.
#
# 사용(운영 호스트, docker 권한):
#   scripts/align-runtime-volume-ownership.sh <새 backend 이미지>            # dry-run: 바꿀 항목 수만 센다
#   scripts/align-runtime-volume-ownership.sh --apply <새 backend 이미지>    # 실제로 바꾼다
#
# 대상은 실행 중인 compose 컨테이너의 실제 마운트다(`--volumes-from`이라 볼륨 이름·bind 경로를 따로 적지 않는다).
# - dagster-code-server: /opt/dagster/state/{artifacts,compute_logs}(공용 dagster.yaml의 로컬 쓰기). /opt/dagster/state 루트와
#   generation marker는 바꾸지 않는다 — Manager가 루트의 root 소유·group/other 쓰기 없음을 검증한다.
# - backend: /app/backups(BACKUP_DIR, 루트 포함).
# 새 이미지로 교체하기 직전(run 0건일 때)에 한 번, 교체 직후에 한 번 더 돌린다 — 그 사이 옛 root 컨테이너가 만든 파일까지
# 맞춘다. Manager `service-release apply-core-candidate`가 도는 동안에는 돌리지 않는다(state volume 참조 검사가 이 임시
# 컨테이너를 별칭으로 본다).
set -euo pipefail

RUNTIME_UID=10001
RUNTIME_GID=10001
mode=dry-run
if [[ "${1:-}" == "--apply" ]]; then
  mode=apply
  shift
fi
if [[ "$#" != 1 || -z "$1" || "$1" == -* ]]; then
  echo "Usage: $0 [--apply] <backend image>" >&2
  exit 2
fi
image="$1"
project="${COMPOSE_PROJECT_NAME:-kor-travel-forest}"

# 다른 이미지(옛 root 이미지 등)를 기준으로 맞추지 않는다.
image_user="$(docker image inspect -f '{{.Config.User}}' "${image}")" || {
  echo "Refusing: cannot inspect ${image}." >&2
  exit 2
}
if [[ "${image_user}" != "${RUNTIME_UID}:${RUNTIME_GID}" ]]; then
  echo "Refusing: ${image} runs as '${image_user}', expected ${RUNTIME_UID}:${RUNTIME_GID}." >&2
  exit 2
fi

# find 술어: 10001:10001이 아닌 항목. dry-run은 세기만 하고 apply는 고친 뒤 남은 수를 다시 센다(0이어야 한다).
not_owned="\\( ! -uid ${RUNTIME_UID} -o ! -gid ${RUNTIME_GID} \\)"
paths_for() {
  case "$1" in
    dagster-code-server) echo "/opt/dagster/state/artifacts /opt/dagster/state/compute_logs" ;;
    backend) echo "/app/backups" ;;
  esac
}

status=0
for service in dagster-code-server backend; do
  container="${project}-${service}-1"
  if ! docker container inspect "${container}" >/dev/null 2>&1; then
    echo "Refusing: ${container} is not present; run this next to the running compose project." >&2
    exit 2
  fi
  paths="$(paths_for "${service}")"
  # 빈 볼륨에는 폴더가 없다. apply는 만들고 dry-run은 바꿀 항목 하나로 센다. 링크나 파일이면 거절한다.
  missing="printf '%s 1\\n' \"\$p\"; continue"
  if [[ "${mode}" == "apply" ]]; then
    missing="install -d -m 755 -o ${RUNTIME_UID} -g ${RUNTIME_GID} \"\$p\""
  fi
  script="set -eu; for p in ${paths}; do if [ ! -e \"\$p\" ] && [ ! -L \"\$p\" ]; then ${missing}; fi;"
  script+=" [ -d \"\$p\" ] && [ ! -L \"\$p\" ] || { echo \"Unsafe directory: \$p\" >&2; exit 1; };"
  if [[ "${mode}" == "apply" ]]; then
    script+=" find \"\$p\" -xdev ${not_owned} -exec chown -h ${RUNTIME_UID}:${RUNTIME_GID} {} +;"
  fi
  script+=" printf '%s %s\\n' \"\$p\" \"\$(find \"\$p\" -xdev ${not_owned} -print | wc -l)\"; done"
  output="$(docker run --rm --network none --user 0:0 --volumes-from "${container}" --entrypoint /bin/sh "${image}" -c "${script}")" || {
    echo "Refusing: ownership ${mode} failed for ${container}." >&2
    exit 1
  }
  while read -r path count; do
    [[ -n "${path}" ]] || continue
    echo "${mode} ${service} ${path}: ${count} item(s) not owned by ${RUNTIME_UID}:${RUNTIME_GID}"
    if [[ "${mode}" == "apply" && "${count}" != "0" ]]; then
      status=1
    fi
  done <<<"${output}"
  check="set -eu; for p in ${paths}; do [ -w \"\$p\" ] && [ -x \"\$p\" ] || { echo \"Not writable: \$p\" >&2; exit 1; }; done"
  if ! docker run --rm --network none --user "${RUNTIME_UID}:${RUNTIME_GID}" --volumes-from "${container}" \
      --entrypoint /bin/sh "${image}" -c "${check}"; then
    echo "Runtime user cannot write required directories for ${container}." >&2
    status=1
  fi
done
exit "${status}"
