type Marked = { ktBack?: { above?: number } } | null;

/**
 * 상세를 연 채 새로 고치면 공용 BackDismissRoot가 남은 방문 기록을 치우며 그 상세를 열기 전 주소로 돌아간다.
 * 그 전에 주소를 적어 둔다(instrumentation-client.ts가 화면보다 먼저 부른다).
 */
let loaded = typeof window !== "undefined" && (history.state as Marked)?.ktBack?.above ? location.search : null;

export const addressQuery = () => loaded ?? location.search;
/** 세션이 끊겨 지도가 내려가면 열린 상세의 기록도 치워진다. 내려가기 전에 부른다. */
export const keepAddress = () => { loaded = location.search; };
/** 화면을 처음 열 때 한 번만 쓴다. 그 뒤에는 주소창이 맞다. */
export const usedAddress = () => { loaded = null; };
