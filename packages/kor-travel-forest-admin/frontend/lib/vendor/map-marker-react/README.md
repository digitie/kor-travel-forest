# Map의 표식 그림글자 표

`maki.ts`와 `maki.test.ts`는 [`digitie/kor-travel-map`](https://github.com/digitie/kor-travel-map)의 `packages/map-marker-react/src/`를 **수정 없이**
복사한 것이다. 관리 지도가 Map과 같은 그림을 쓰려고 둔다. 색은 공용 색표(`@kor-travel/ui/map-markers`의 `MARKER_PALETTE`)를 쓰고, 배지는
`components/map-overlays.tsx`가 그린다.

| 항목 | 값 |
| --- | --- |
| 원본 commit | `bcbd14c24f0cdd49533f3a64ee87cb2c7e69d1a2` |
| 라이선스 | MIT(원본 패키지의 `package.json`). 전문은 같은 폴더 `LICENSE` |
| 저작권 | Copyright (c) 2026 digitie |

- 직접 고치지 않는다. Map 쪽을 고친 뒤 다시 복사하고 위 commit을 바꾼다.
- 자료마다 쓰는 그림 이름과 색 번호는 `lib/source-features.ts`에 있다.
