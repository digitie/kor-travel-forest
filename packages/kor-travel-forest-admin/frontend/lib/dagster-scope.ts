/** 공용 Dagster 안의 forest code location 이름. 바깥 링크는 이 위치를 바로 연다. */
export const DAGSTER_LOCATION_NAME = "kor-travel-forest";
/** 여러 앱이 함께 쓰는 Dagster 화면 주소. 빌드할 때 빈 값을 넣어도 기본 주소를 쓴다. */
export const DAGSTER_UI_BASE = (process.env.NEXT_PUBLIC_FOREST_DAGSTER_URL || "https://dagster.digitie.mywire.org").replace(/\/+$/, "");

export function dagsterLocationUrl(path = ""): string {
  return `${DAGSTER_UI_BASE}/locations/${encodeURIComponent(DAGSTER_LOCATION_NAME)}${path}`;
}

export function dagsterRunUrl(runId: string): string {
  return `${DAGSTER_UI_BASE}/runs/${encodeURIComponent(runId)}`;
}
