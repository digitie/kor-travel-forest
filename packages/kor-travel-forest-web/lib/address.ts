type Marked = { ktBack?: { above?: number } } | null;

/**
 * 상세를 연 채 새로 고치면 공용 BackDismissRoot가 남은 방문 기록을 치우며 그 상세를 열기 전 주소로 돌아간다.
 * 그 전에 주소를 적어 둔다(instrumentation-client.ts가 화면보다 먼저 부른다).
 */
let loaded = typeof window !== "undefined" && (history.state as Marked)?.ktBack?.above ? location.search : null;

export const addressQuery = () => loaded ?? location.search;
/** 화면을 처음 열 때 한 번만 쓴다. 그 뒤에는 주소창이 맞다. */
export const usedAddress = () => { loaded = null; };
