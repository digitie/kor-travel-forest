export function dateTime(value: string | null | undefined) {
  return value && Number.isFinite(Date.parse(value)) ? new Date(value).toLocaleString("ko-KR", { timeZone: "Asia/Seoul", dateStyle: "short", timeStyle: "short" }) : "확인되지 않음";
}
export class ForestRequestError extends Error {
  constructor(message: string, public status: number, public retryAfter: number, public code?: string, public requestId?: string) { super(message); }
}
export async function forestGet<T>(path: string, signal?: AbortSignal): Promise<T> {
  const response = await fetch(`/api/forest/${path}`, { cache: "no-store", signal });
  if (!response.ok) {
    const body = await response.json().catch(() => null) as { detail?: unknown; code?: unknown; request_id?: unknown } | null;
    const seconds = Number(response.headers.get("retry-after") ?? "0");
    const fallback = response.status === 401 ? "로그인 상태를 다시 확인해 주세요." : response.status === 404 ? "요청한 정보를 찾을 수 없습니다." : response.status === 422 ? "검색 조건을 다시 확인해 주세요." : "정보를 불러오지 못했습니다. 다시 확인해 주세요.";
    const message = typeof body?.detail === "string" && /[가-힣]/.test(body.detail) ? body.detail : fallback;
    throw new ForestRequestError(message, response.status, Number.isFinite(seconds) ? Math.max(0, seconds) : 0,
      typeof body?.code === "string" ? body.code : undefined,
      response.headers.get("x-request-id") ?? (typeof body?.request_id === "string" ? body.request_id : undefined));
  }
  return response.json() as Promise<T>;
}
