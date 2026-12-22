## 2026-12-18 — backend Dockerfile fuel MCP UI stage의 vendor tgz를 #422 lock과 맞춤(#422 후속)

- #422가 vendor tgz를 `vworld-map-*` 1.1.0·`@kor-travel/ui`·`tokens` 1.6.1로 바꾸고 `packages/kor-travel-fuel-mcp-ui` lock에 ui·tokens 1.6.1 `file:` 의존을 더했지만, `backend/Dockerfile`의 fuel MCP UI stage COPY는 옛 `vworld-map-core-1.0.1`·`vworld-map-web-1.0.4`만 복사했다. main에서 backend 이미지가 빌드되지 않았다(odroid 배포 빌드 `COPY source가 없거나 전부 제외됐습니다`, 고친 뒤에도 `npm ci` ENOENT kor-travel-ui-1.6.1.tgz).
- COPY 한 줄을 lock의 `file:` 네 개(tokens·ui 1.6.1, vworld-map-core·web 1.1.0)로 바꿨다.
- 검증: 로컬 `docker build --target fuel-mcp-ui-export` 성공(index.html 1.0MB).
