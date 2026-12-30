# 공개 지도: 정적 파일을 빌드해 nginx에 담는다. 실행 이미지에는 Node가 없다.
FROM --platform=$BUILDPLATFORM node:26.15.1-trixie-slim@sha256:a74d637856659a6f5bb7e8e815a0c9c0be1901711ae0d0279c1e8a53e8d0c27e AS builder
WORKDIR /app
COPY packages/kor-travel-forest-web/package.json packages/kor-travel-forest-web/package-lock.json packages/kor-travel-forest-web/.npmrc ./
COPY packages/kor-travel-forest-web/vendor ./vendor
RUN --mount=type=cache,id=kor-travel-web-npm-v2,target=/root/.npm,sharing=locked \
    npm install --global npm@12.2.3 && npm ci --engine-strict --prefer-offline --no-audit --no-fund
# 둘 다 브라우저에 그대로 나가는 값이다. 지도 키는 관리 화면과 같은 값이다.
ARG NEXT_PUBLIC_FOREST_API_URL
ARG NEXT_PUBLIC_VWORLD_API_KEY
ENV NEXT_PUBLIC_FOREST_API_URL=${NEXT_PUBLIC_FOREST_API_URL} NEXT_PUBLIC_VWORLD_API_KEY=${NEXT_PUBLIC_VWORLD_API_KEY} NEXT_TELEMETRY_DISABLED=1
COPY packages/kor-travel-forest-web ./
RUN npm run check:dependencies && npm run build && node scripts/compress.mjs

# docker-compose.forest-admin.yml의 gateway와 같은 이미지다. scripts/gateway-probe.py가 같은 값인지 확인한다.
FROM nginx:1.30-alpine@sha256:83cc137be6094da4a311e2882a048eb15d463ff06250f4c05dd611d27468bdce
ARG RELEASE_SHA=unknown
LABEL org.opencontainers.image.revision=${RELEASE_SHA}
# 폴더를 먼저 만든다. COPY가 만들면 폴더에도 644가 붙어 아래 계정이 들어가지 못한다.
RUN mkdir -p /etc/nginx/templates
COPY --chmod=755 deploy/forest-public/15-check-map-token.sh /docker-entrypoint.d/15-check-map-token.sh
COPY --chmod=644 deploy/forest-public/nginx.conf.template /etc/nginx/templates/default.conf.template
COPY --from=builder /app/out /usr/share/nginx/html
# 이미지에 들어 있는 nginx 계정. 쓰는 곳은 compose의 tmpfs뿐이다.
USER 101:101
