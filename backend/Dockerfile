# 베이스 이미지는 common 권장안(docs/standards/container-base-images.md §3·§4)을 따른다 — tag에 배포판을 적고
# multi-arch index digest(linux/amd64·linux/arm64 포함, 2026-12-24 `docker buildx imagetools inspect`로 확인)를 병기한다.
# python:3.14-slim-trixie(Python 3.14.11, Debian 13). 갱신 절차는 권장안 §4.3.
FROM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv

# ── builder: 컴파일러·헤더·git은 여기에만 둔다(권장안 §6.1). 결과(/opt/venv)만 runtime으로 복사한다. ──
FROM python:3.14-slim-trixie@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0 AS python-builder
ARG TARGETARCH

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_LINK_MODE=copy \
    PATH="/opt/venv/bin:$PATH"
COPY --from=uv /uv /uvx /bin/
RUN python -m venv /opt/venv

WORKDIR /app

# git: git+ 의존 설치. 컴파일러가 필요한 의존성은 없다.
RUN apt-get update \
    && apt-get install --no-install-recommends -y git \
    && rm -rf /var/lib/apt/lists/*

RUN --mount=type=cache,id=forest-pip-py314-${TARGETARCH},target=/root/.cache/pip,sharing=locked \
    pip install --no-cache-dir --upgrade pip

COPY --chmod=0644 backend/pyproject.toml backend/uv.lock /app/

RUN --mount=type=cache,id=forest-pip-py314-${TARGETARCH},target=/root/.cache/pip,sharing=locked \
    uv export --locked --extra dev --no-emit-project --no-hashes \
        --format requirements.txt --output-file /tmp/backend-requirements.txt \
    && WHEEL_CACHE_ABI="$(python -I -c 'import os, sysconfig; abi=sysconfig.get_config_var("SOABI"); libc=os.confstr("CS_GNU_LIBC_VERSION"); assert abi and libc; print(abi+"-"+libc.replace(" ", "-"))')" \
    && env -u PIP_NO_CACHE_DIR \
         PIP_CACHE_DIR="/root/.cache/pip/${WHEEL_CACHE_ABI}" \
         python -m pip install --no-deps -r /tmp/backend-requirements.txt

# ── runtime: 마지막 stage다(build-images.py의 backend recipe는 target 없이 마지막 stage를 쓴다). ──
FROM python:3.14-slim-trixie@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0 AS runtime
ARG TARGETARCH

# uv는 builder에만 있다. HOME은 USER의 passwd 항목(/home/appuser)에서 Docker가 정한다.
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV PATH="/opt/venv/bin:$PATH"

WORKDIR /app

# pg_dump/pg_restore(backup_restore.py)는 공용 PG 서버와 같은 major(18)여야 한다 — Debian 기본
# postgresql-client는 배포판 major(trixie=17)라 18 서버를 덤프하지 못한다. PGDG에서 major를 명시한다.
# curl은 compose healthcheck가 exec로 부르므로 남긴다.
RUN apt-get update \
    && apt-get install --no-install-recommends -y ca-certificates curl \
    && install -d /usr/share/postgresql-common/pgdg \
    && curl -fsSL -o /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc https://www.postgresql.org/media/keys/ACCC4CF8.asc \
    && . /etc/os-release \
    && echo "deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] https://apt.postgresql.org/pub/repos/apt ${VERSION_CODENAME}-pgdg main" > /etc/apt/sources.list.d/pgdg.list \
    && apt-get update \
    && apt-get install --no-install-recommends -y postgresql-client-18 \
    && rm -rf /var/lib/apt/lists/*

# runtime은 고정 uid의 시스템 사용자로 돈다(권장안 §6.2). uid·gid 10001은 Manager dagster-host·concierge dagster와 같다.
# 운영 볼륨에 남은 옛 root 소유 파일은 scripts/align-runtime-volume-ownership.sh가 맞춘다(배포 전후 한 번씩, 멱등).
RUN groupadd --system --gid 10001 appuser \
    && useradd --system --uid 10001 --gid 10001 --home-dir /home/appuser --create-home --shell /usr/sbin/nologin appuser

COPY --from=python-builder /opt/venv /opt/venv

COPY backend /app
COPY scripts /app/scripts
# Backend regression container also verifies the committed shared Dagster environment contract.
# This file contains no credentials; runtime secrets stay in the host-only env file.
COPY docker-compose.shared.yml /app/compose-contract/docker-compose.shared.yml

# 앱만 editable로 설치한다(의존은 builder의 /opt/venv).
RUN --mount=type=cache,id=forest-pip-py314-${TARGETARCH},target=/root/.cache/pip,sharing=locked \
    WHEEL_CACHE_ABI="$(python -I -c 'import os, sysconfig; abi=sysconfig.get_config_var("SOABI"); libc=os.confstr("CS_GNU_LIBC_VERSION"); assert abi and libc; print(abi+"-"+libc.replace(" ", "-"))')" \
    && env -u PIP_NO_CACHE_DIR \
         PIP_CACHE_DIR="/root/.cache/pip/${WHEEL_CACHE_ABI}" \
         python -m pip install -e ".[dev]" --no-deps && pip check

# 최종 인터프리터의 stdlib과 앱 소스(/app/app)를 root 권한에서 미리 컴파일한다. 런타임에서 이 helper를 호출하지 않는다(무효 cache의
# 암묵적 컴파일은 별도). `PYTHONDONTWRITEBYTECODE=1`이라 .pyc가 없으면 Dagster run worker·step·API 프로세스가 뜰 때마다 앱 모듈을
# 소스에서 다시 컴파일했다(2026-11-24 보고서 RT-14, 2026-12-11 DAGSTER-RUN-OVERHEAD). checked-hash는 소스 해시를 확인하므로 소스가
# 바뀐(마운트된) 경우 낡은 bytecode를 쓰지 않는다. site-packages는 pip 설치가 이미 컴파일한다(앱 소스는 공용 helper의 --source).
RUN python -I -m kortravelcommon.build_bytecode --stdlib --source /app/app

COPY .env.prod.example /app/compose-contract/.env.prod.example
COPY docs/openapi.json /app/compose-contract/openapi.json
# 이미지 안의 기존 regression도 네 역할 Dockerfile 계약을 같은 소스에서 검사한다.
COPY docker-compose.yml /app/compose-contract/docker-compose.yml
COPY docker-compose.forest-admin.yml /app/compose-contract/docker-compose.forest-admin.yml
# 회귀 컨테이너에서 legacy DB와 실험 fixture의 간격을 구분해 확인한다.
COPY docker-compose.db.yml docker-compose.live.yml /app/compose-contract/
# 운영 code-server overlay 계약(test_forest_override_contract.py)도 같은 무비밀 계약 사본으로 둔다.
COPY forest.override.yml /app/compose-contract/forest.override.yml
COPY deploy/forest-admin /app/compose-contract/deploy/forest-admin
COPY packages/kor-travel-forest-admin/frontend /app/compose-contract/packages/kor-travel-forest-admin/frontend

COPY backend/entrypoint.sh /entrypoint.sh
# 쓰기 경로만 appuser 소유로 둔다 — 백업(BACKUP_DIR),
# 공용 Dagster instance의 로컬 쓰기(공용 dagster.yaml의 /opt/dagster/state/artifacts·compute_logs), DAGSTER_HOME.
# /opt/dagster/state 자체는 root 0755로 둔다 — 운영은 그 자리에 Manager가 검증하는 state volume(root 소유·group/other
# 쓰기 없음, generation marker)을 nocopy로 붙인다. 빈 named volume은 처음 붙을 때 이 소유권을 받는다. 기존 운영 볼륨의
# 옛 root 소유 파일은 scripts/align-runtime-volume-ownership.sh로 맞춘다. 앱 소스·venv는 root 소유 읽기 전용이다.
RUN chmod +x /entrypoint.sh \
    && mkdir -p /app/backups /opt/dagster/state/artifacts /opt/dagster/state/compute_logs /app/dagster_home \
    && chown 10001:10001 /app/backups /opt/dagster/state/artifacts /opt/dagster/state/compute_logs /app/dagster_home

ARG RELEASE_SHA=unknown
ENV RELEASE_SHA=${RELEASE_SHA}

EXPOSE 8000

# 고정 uid로 둔다(이름 대신 숫자라 runAsNonRoot류 검사와 호스트 소유권 대조가 이름 해석 없이 된다).
USER 10001:10001

ENTRYPOINT ["/entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--ws-ping-interval", "20", "--ws-ping-timeout", "20", "--ws-max-size", "16384"]
