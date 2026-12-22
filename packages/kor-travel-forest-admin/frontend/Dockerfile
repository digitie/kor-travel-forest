# 베이스: common 권장안(docs/standards/container-base-images.md §3·§4) node:26.13.1-trixie-slim + multi-arch index digest
# (linux/amd64·linux/arm64 포함, 2026-12-19 확인). 옛 alpine(musl)에서 옮겼다 — native 모듈은 glibc(-gnu) 판을 쓴다.
FROM node:26.13.1-trixie-slim@sha256:abe7e5a82b61a8ef67b315b85497c9e65173387ccf2f4a029248184b8e020be5 AS target-dependencies
WORKDIR /app
COPY packages/kor-travel-forest-admin/frontend/package.json \
     packages/kor-travel-forest-admin/frontend/package-lock.json ./
COPY packages/kor-travel-forest-admin/frontend/vendor ./vendor
COPY packages/kor-travel-forest-admin/frontend/.npmrc ./.npmrc
COPY frontend/src /frontend/src
RUN --mount=type=cache,id=kor-travel-web-npm-v2,target=/root/.npm,sharing=locked \
    npm install --global npm@12.0.1 \
    && npm ci --engine-strict --prefer-offline --no-audit --no-fund

# Next.js 빌드는 builder CPU에서 실행하고 런타임 모듈은 타깃 CPU에서 설치한다.
FROM --platform=$BUILDPLATFORM node:26.13.1-trixie-slim@sha256:abe7e5a82b61a8ef67b315b85497c9e65173387ccf2f4a029248184b8e020be5 AS dependencies
WORKDIR /app
COPY packages/kor-travel-forest-admin/frontend/package.json \
     packages/kor-travel-forest-admin/frontend/package-lock.json ./
COPY packages/kor-travel-forest-admin/frontend/vendor ./vendor
COPY packages/kor-travel-forest-admin/frontend/.npmrc ./.npmrc
COPY frontend/src /frontend/src
RUN --mount=type=cache,id=kor-travel-web-npm-v2,target=/root/.npm,sharing=locked \
    npm install --global npm@12.0.1 \
    && npm ci --engine-strict --prefer-offline --no-audit --no-fund

FROM dependencies AS builder
ARG BUILDARCH
ARG NEXT_PUBLIC_FOREST_DAGSTER_URL=https://dagster.digitie.mywire.org
ENV NEXT_PUBLIC_FOREST_DAGSTER_URL=${NEXT_PUBLIC_FOREST_DAGSTER_URL}
ARG NEXT_PUBLIC_VWORLD_API_KEY
ENV NEXT_PUBLIC_VWORLD_API_KEY=${NEXT_PUBLIC_VWORLD_API_KEY}
COPY packages/kor-travel-forest-admin/frontend ./
RUN npm run check:dependencies
RUN --mount=type=cache,id=kor-travel-forest-admin-next-v2-${BUILDARCH},target=/app/.next/cache,sharing=locked \
    npm run build

FROM node:26.13.1-trixie-slim@sha256:abe7e5a82b61a8ef67b315b85497c9e65173387ccf2f4a029248184b8e020be5 AS runner
# Compose healthcheck가 점검마다 Node를 띄우지 않고 curl을 exec 형식으로 부른다(H1, 이미지 +5.4MB).
# Debian 저장소 판은 베이스 digest가 고정한 trixie를 따른다. 설치는 정적 스크립트로 한다(Common Node guard).
COPY deploy/healthcheck-curl/install.sh /tmp/install-healthcheck-curl.sh
RUN sh /tmp/install-healthcheck-curl.sh && rm /tmp/install-healthcheck-curl.sh
RUN npm install --global npm@12.0.1
WORKDIR /app
ARG FOREST_ADMIN_RELEASE_SHA=unknown
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    HOME=/home/node \
    NPM_CONFIG_CACHE=/home/node/.npm \
    XDG_CACHE_HOME=/home/node/.cache \
    FOREST_ADMIN_RELEASE_SHA=${FOREST_ADMIN_RELEASE_SHA}
COPY --from=builder /app/package.json /app/package-lock.json /app/.npmrc ./
COPY --from=target-dependencies /app/node_modules ./node_modules
COPY --from=builder --chown=node:node /app/.next ./.next
COPY --from=builder /app/public ./public
COPY --from=builder /app/next.config.ts /app/tsconfig.json ./
COPY --from=builder /app/proxy.ts ./proxy.ts
COPY scripts/verify-web-runtime.cjs /app/verify-web-runtime.cjs
RUN mkdir -p /app/.next/cache /home/node/.npm /home/node/.cache \
    && chown node:node /app/.next/cache /home/node/.npm /home/node/.cache
USER node
EXPOSE 12305
CMD ["npm", "run", "start", "--", "--hostname", "0.0.0.0", "--port", "12305"]
