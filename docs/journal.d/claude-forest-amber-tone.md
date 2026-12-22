## 2026-12-17 — Forest brand 색조를 자홍(hue 330)으로 바꾼다(`claude/forest-amber-tone`)

- 소유자 지시: Forest 색조가 다른 프로젝트와 겹치지 않게 한다. 기존 brand `oklch(47% .14 255)`는 Weather와 같은 값이고
  Geo(약 263)와도 같은 파랑 계열이었다. 사용 중인 색조는 Map·common teal 169, Weather 255, Geo 약 263, Concierge violet 약 293,
  Pinvi red 약 15이고, 상태색은 destructive 27·warning 71·success 149다. 겹치지 않는 자홍 330을 골랐다(황갈은 warning과 겹친다).
- 변경: `forest-palette.css`(관리자 정본)와 공개 앱 `frontend/src/app/tokens.css`(라이트·다크)의 brand·hover·tint·foreground·focus.
  표면·문자 중립색은 그대로다. 공개 앱 토큰은 관리자 팔레트와 같은 값이어야 한다(`parking-public-palette.test.ts`).
- 대비(WCAG, sRGB 환산): brand/foreground 6.37, brand on tint 5.70, brand on card 6.41, 다크 brand on page 8.16, 다크 foreground on brand 8.04.
