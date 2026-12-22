# parking-radar design direction

> Hallmark redesign record · 2026-08-22 · internal product dashboard

## Intent

parking-radar is an operational instrument, not a marketing landing page. The redesign keeps the dense parking and analytics workflow, but gives it a calm workbench rhythm: one clear status header, deliberate control surfaces, compact evidence cards, and charts that remain readable at 320px.

## Visual language

- 관리 화면과 같은 파란색(`--brand`)으로 선택 상태와 주요 동작을 표시한다. 주황색(`--warning`)은 주의가 필요한 상태에 쓴다.
- 밝은 화면은 푸른 기가 도는 밝은 회색을 바탕으로 한다. 공개 앱은 운영체제의 다크 모드 설정에 따라 어두운 회청색 바탕으로 전환한다.
- Surfaces: one raised level for primary panels; borders and spacing carry hierarchy instead of decorative gradients.
- Typography: Korean-friendly sans for labels and body copy; monospace only for timestamps and operational values.
- 모서리 반경은 패널에 `--radius-panel`(0.5rem), 컨트롤에 `--radius-control`(0.375rem)을 적용한다.
- Motion: transitions are limited to 160ms opacity/transform changes; `prefers-reduced-motion` removes nonessential motion.

## Tokens

색상은 `frontend/src/app/tokens.css`에서 OKLCH로 정의한다. 바탕은 `--surface-page`, 카드 면은 `--card`, 본문은 `--text-primary`, 입력 테두리는 `--control-line`을 사용한다. 밝은 화면의 공통 토큰은 `frontend/tests/parking-public-palette.test.ts`에서 관리자 팔레트와 대조한다.

## Layout contract

1. Status header: title, freshness stamp, and collection action.
2. Control band: airport and lot selectors plus refresh action.
3. Current state: primary availability signal followed by desktop table or mobile cards.
4. Lazy analytics: history, daily overlay, weekday/holiday patterns, threshold evidence, and flight markers.
5. Operations footer: fee calculator and no-auth internal backup/restore tool.

Breakpoints are checked at 320, 375, 414, 768, and 1440 CSS pixels. Long tables scroll within their own surface; page-level horizontal overflow is clipped with `overflow-x: clip`.

## Interaction states

Every action exposes idle, hover, focus-visible, disabled/busy, success, and error feedback. Refresh and manual collection preserve the last known good dashboard while the next request is in flight. Backup restore accepts PostgreSQL custom-format `.dump` files only and displays the internal-network warning beside the action.

## Hallmark gate

The preflight audit is recorded in `docs/reports/hallmark-audit-2026-08-22.md`. The implementation gate is: no decorative gradient in the primary shell, no italic display headings, no generic hero CTA, no page-wide hidden overflow, no unbounded card grid, and no missing small-screen state. The final visual check must be run against the live service on 14.
