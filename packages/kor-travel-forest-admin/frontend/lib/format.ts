/**
 * 표시용 포맷 유틸(design.md §Copy). 구현은 `@kor-travel/ui/admin-format`이 정본이다.
 *
 * - 빈 값 글리프는 `NULL_GLYPH`(U+2014 em dash) 하나만 쓴다 — `-`(hyphen) 금지.
 * - `formatCount`는 미지 값(null/undefined) 또는 loading 중에 `—`를 돌려준다(가짜 0 금지, M36).
 * - `formatDateTime`은 Asia/Seoul 고정이고, 밀리초로 보이는 큰 숫자는 `—`다(공용판 계약).
 */
export { NULL_GLYPH, formatCount, formatDateTime, shortId, type FormatCountOptions } from "@kor-travel/ui/admin-format";
