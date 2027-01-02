import { REASONS } from "./dagster-failure-diagnostics";

/** 공용 Dagster에서 수행한 같은 상태도 동일하게 집계한다. */
export function needsProviderAttention(item: {enabled: boolean; status: string; error_code?: string | null}) {
  const status = item.status.replace(/^shared_job_/, "");
  return item.enabled && Boolean(item.error_code || ["failed", "upstream_error"].includes(status));
}

/** 한 번도 받지 않은 자료. 새 자료는 일정을 켜기 전까지 이 상태가 정상이라 확인할 일과 따로 센다. 받다가 실패한 것은 확인할 일이다. */
export function neverCollected(item: {enabled: boolean; status: string; error_code?: string | null}) {
  return item.enabled && !item.error_code && item.status.replace(/^shared_job_/, "") === "not_collected";
}

/** 필드 채움률 저하(수집·저장은 성공, 원천 필드가 비어 들어옴). 실패가 아니라 "품질 확인"이고 경고 톤이다. */
export function fieldCompletenessDegraded(item: {error_code?: string | null}): boolean {
  return item.error_code === "field_completeness_degraded";
}

/** 운영 상태 목록의 상태 문구. 채움률 저하는 실패가 아니라 "품질 확인"이다. */
export function providerStatusLabel(item: {status: string; error_code?: string | null}, fallback: (status: string) => string): string {
  return fieldCompletenessDegraded(item) ? "품질 확인" : fallback(item.status);
}

/** 운영 상태 목록의 오류 안내. */
export function providerErrorMessage(item: {error_code?: string | null; degraded_fields?: string[] | null; partially_unread?: boolean}): string | null {
  if (!item.error_code) return null;
  if (item.error_code === "field_completeness_degraded") {
    // 수집은 성공했고 자료도 저장됐다. 원천 필드 이름·규격이 바뀌어 값이 비어 들어오는 경우다(2026-12-02 사고).
    const fields = (item.degraded_fields ?? []).slice(0, 8).join(", ");
    return `필드 채움률 저하 · 저장은 했지만 채워져 있던 필드가 비어 들어왔습니다${fields ? `(${fields})` : ""}. 원천 응답 규격(필드 이름)과 provider 라이브러리를 확인해 주세요.`;
  }
  const code = item.error_code.toUpperCase();
  const partial = item.partially_unread ? "저장한 자료는 일부를 읽지 못한 수집의 것입니다. " : "";
  if (Object.hasOwn(REASONS, code)) return `수집 실패 · ${partial}${REASONS[code].join(" ")}`;
  return "수집 실패 · Dagster 실행 로그에서 원인을 확인해 주세요.";
}
