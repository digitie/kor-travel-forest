# 숲·산 공개 지도

로그인 없이 보는 지도다. 관리 화면과 다른 앱이고 정적 파일로 빌드해 nginx가 제공한다. 설계는 [공개 지도 설계](../../docs/design/2026-12-22-forest-public-map.md)에 있다.

```bash
npm ci
NEXT_PUBLIC_FOREST_API_URL=http://127.0.0.1:12402 NEXT_PUBLIC_VWORLD_API_KEY=... npm run dev   # http://127.0.0.1:12408
npm run check:dependencies && npm run lint && npm run type-check && npm test
npm run image:up && npm run test:e2e && npm run image:down                                       # 배포하는 이미지를 열어 본다(Docker)
```

- `NEXT_PUBLIC_*` 두 값은 브라우저에 그대로 나간다. 지도 키는 공개 도메인으로 제한한 것을 쓴다. 개발 서버는 키가 없으면 배경 없이 검색과 목록만 나온다. 이미지는 두 값이 없으면 만들어지지 않는다.
- `vendor/`는 관리 화면의 것과 같은 파일이다. common을 올릴 때 함께 바꾼다.
- 배포는 [배포 런북](../../docs/runbooks/deployment.md)을 따른다.
