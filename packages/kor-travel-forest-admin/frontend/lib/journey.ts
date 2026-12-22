export type PlaceKind = "fuel_station";
export type FuelPrice = { product_code: string; price: number | null; observed_at: string; provider_updated_at?: string | null };
export function hasFuelPrice(row: FuelPrice) {
  return row.price !== null && Number.isFinite(row.price) && row.price > 0;
}
export type Place = {
  id: number; kind: PlaceKind; source: string; provider_id?: string | null; name: string; longitude: number | null; latitude: number | null; subtitle?: string | null; brand_code?: string | null; brand_name?: string | null; latest_price?: number | null; price_product_code?: string | null; prices: FuelPrice[]; line_names: string[]; facilities: string[]; is_kpetro?: boolean | null; is_electronic?: boolean | null; phone?: string | null; address?: string | null; updated_at: string };
export function seoulDate(offset = 0, now = Date.now()) {
  const date = new Date(now + 9 * 3600_000);
  date.setUTCDate(date.getUTCDate() + offset);
  return date.toISOString().slice(0, 10);
}

export function money(value: string | number | null | undefined, suffix = "원") {
  if (value == null || value === "") return "요금 미제공";
  const numeric = Number(String(value).replace(/[,원\s]/g, ""));
  return Number.isFinite(numeric) && numeric >= 0 ? `${numeric.toLocaleString("ko-KR")}${suffix}` : "요금 확인 필요";
}
export function dateTime(value: string | null | undefined) {
  return value && Number.isFinite(Date.parse(value)) ? new Date(value).toLocaleString("ko-KR", { timeZone: "Asia/Seoul", dateStyle: "short", timeStyle: "short" }) : "확인되지 않음";
}
export function hasCoordinates<T extends Pick<Place, "longitude" | "latitude">>(place: T): place is T & { longitude: number; latitude: number } {
  return typeof place.longitude === "number" && typeof place.latitude === "number"
    && Number.isFinite(place.longitude) && Number.isFinite(place.latitude)
    && Math.abs(place.longitude) <= 180 && Math.abs(place.latitude) <= 90;
}
// 확대 수준과 현재 화면 면적당 장소 수로 묶음 반경을 선택한다.
export function clusterAtScale(zoom: number, latitude: number, count = 0, width = 800, height = 540, detailZoom = 11) {
  // 광역 지도에서는 유지하고, 동네 수준에서도 화면 면적 대비 과밀하면 묶는다.
  // 작은 모바일 화면에서 데스크톱과 같은 수의 가격표가 한꺼번에 펼쳐지지 않는다.
  if (![zoom, latitude, count, width, height].every(Number.isFinite)) return true;
  const budget = Math.max(6, Math.min(60, Math.floor(width * height / 22_000)));
  return zoom < detailZoom || count > budget;
}
export class TransportError extends Error {
  constructor(message: string, public status: number, public retryAfter: number, public code?: string) { super(message); }
}
export async function forestGet<T>(path: string, signal?: AbortSignal): Promise<T> {
  const response = await fetch(`/api/forest/${path}`, { cache: "no-store", signal });
  if (!response.ok) {
    const body = await response.json().catch(() => null) as { detail?: unknown; code?: unknown } | null;
    const seconds = Number(response.headers.get("retry-after") ?? "0");
    const fallback = response.status === 401 ? "로그인 상태를 다시 확인해 주세요." : response.status === 404 ? "요청한 정보를 찾을 수 없습니다." : response.status === 422 ? "검색 조건을 다시 확인해 주세요." : "정보를 불러오지 못했습니다. 다시 확인해 주세요.";
    const message = typeof body?.detail === "string" && /[가-힣]/.test(body.detail) ? body.detail : fallback;
    throw new TransportError(message, response.status, Number.isFinite(seconds) ? Math.max(0, seconds) : 0,
      typeof body?.code === "string" ? body.code : undefined);
  }
  return response.json() as Promise<T>;
}
