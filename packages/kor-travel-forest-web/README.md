# 숲·산 공개 지도

Google 계정으로 로그인해야 지도와 검색, 상세를 열 수 있다. 로그인 유지는 기본으로 켜져 있으며 30일간 유효하다. 해제하면 서버 세션은 최대 12시간 유지되고 브라우저에는 세션 쿠키만 남는다. 공용 기기에서는 검색창 옆(넓은 화면에서는 검색창 위)의 로그아웃 단추로 사용을 마친다.

관리 화면과 분리한 정적 웹을 nginx가 제공한다. 웹은 같은 출처의 `/map-auth/forest/`와 `/v1/public/`만 사용한다. 로그인 뒤 같은 탭에서 열었던 지도 주소로 돌아온다. 게이트웨이는 각 자료 요청마다 Forest 전용 세션을 확인하고 브라우저 자격을 제외한 지도 전용 자격으로 자료를 요청한다. 세션이 만료되면 지도를 닫고 재로그인을 안내한다. 인증 서비스에 장애가 있으면 다시 확인할 때까지 지도를 열지 않는다.

기존 지도 설계는 [공개 지도 설계](../../docs/design/2026-12-22-forest-public-map.md)에 있다.

```bash
npm ci
npm run dev   # http://127.0.0.1:12408
npm run check:dependencies && npm run lint && npm run type-check && npm test
npm run image:up && npm run test:e2e && npm run image:down                                       # 배포하는 이미지를 열어 본다(Docker)
```

- 개발 서버 단독으로는 인증 경로가 없다. Playwright의 `e2e/auth.spec.ts`와 `e2e/fixtures.ts`가 인증과 자료, 타일을 대신 응답한다. 실제 계정이나 인증 키는 필요 없다.
- 기존 이미지 빌드 입력인 `NEXT_PUBLIC_FOREST_API_URL`과 `NEXT_PUBLIC_VWORLD_API_KEY`는 그대로 필요하다. 브라우저는 빌드 입력에 적힌 API 주소로 직접 요청하지 않는다. 지도 키는 브라우저에 공개된다.
- `vendor/`는 관리 화면의 것과 같은 파일이다. common을 올릴 때 함께 바꾼다.
- 배포는 [배포 런북](../../docs/runbooks/deployment.md)을 따른다.

공용 `GoogleLogin`과 `createMapAuthClient("forest")`가 로그인 유지 선택과 인증 요청을 맡는다. 웹은 탭별 PKCE 검증값·공유 주소를 보관하고 콜백을 한 번만 교환한다. Google은 [Forest API 콜백](../../docs/runbooks/deployment.md#forest-자체-google-로그인)으로 돌아오며 세션 쿠키 `__Host-kt-forest`는 웹 출처에만 둔다.
