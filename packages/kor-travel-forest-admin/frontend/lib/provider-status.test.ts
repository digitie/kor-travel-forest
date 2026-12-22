import {expect, test} from "vitest";
import {isolatedRows, jobStatusLabel, needsProviderAttention, providerErrorMessage, providerStatusLabel} from "./provider-status";

test.each(["failed", "upstream_error", "not_collected", "shared_job_failed", "shared_job_upstream_error", "shared_job_not_collected"])("%s는 오류 코드가 없어도 확인이 필요하다", (status) => {
  expect(needsProviderAttention({enabled: true, status, error_code: null})).toBe(true);
});
test("정상과 비활성은 확인 필요 집계에서 제외한다", () => {
  expect(needsProviderAttention({enabled: true, status: "shared_job_success", error_code: null})).toBe(false);
  expect(needsProviderAttention({enabled: false, status: "shared_job_not_collected", error_code: null})).toBe(false);
});

test("격리만 있는 부분 성공은 공항·고속도로 모두 같은 문구이고 확인 필요로 세지 않는다", () => {
  const fallback = (status: string) => `fallback:${status}`;
  expect(providerStatusLabel({status: "shared_job_partial_success", isolated_rows: 1}, fallback)).toBe("공동 작업 부분 성공(격리 1건)");
  expect(providerStatusLabel({status: "partial_success", isolated_rows: 1250}, fallback)).toBe("부분 성공(격리 1,250건)");
  expect(providerStatusLabel({status: "failed", isolated_rows: null}, fallback)).toBe("fallback:failed");
  expect(isolatedRows({isolated_rows: 0})).toBeNull();
  expect(needsProviderAttention({enabled: true, status: "shared_job_partial_success", error_code: null})).toBe(false);
  expect(needsProviderAttention({enabled: true, status: "partial_success", error_code: null})).toBe(false);
});

test("공동 job 상태도 격리만 있으면 부분 성공이고, 오류 코드가 함께 오면 실패 문구를 쓴다", () => {
  const fallback = (status: string) => `fallback:${status}`;
  expect(jobStatusLabel({job_status: "partial_success", job_isolated_rows: 4}, fallback)).toBe("부분 성공(격리 4건)");
  expect(jobStatusLabel({job_status: "partial_success", job_isolated_rows: null}, fallback)).toBe("fallback:partial_success");
  expect(jobStatusLabel({job_status: null}, fallback)).toBe("이력 없음");
  expect(providerStatusLabel({status: "shared_job_partial_success", isolated_rows: 1, error_code: "collection_failed"}, fallback))
    .toBe("fallback:shared_job_partial_success");
});

test("실행 소실은 원인 미상 실패와 다른 문구로 재시도 가능함을 알린다", () => {
  const lost = providerErrorMessage({source: "opinet_browser", error_code: "collection_lost"});
  expect(lost).toContain("실행 소실");
  expect(lost).toContain("재시도");
  expect(providerErrorMessage({source: "opinet_browser", error_code: "collection_failed"})).toBe("수집 실패 · Dagster 실행 로그에서 원인을 확인해 주세요.");
  expect(providerErrorMessage({source: "fuel_latest_prices", error_code: "read_model_refresh_pending"})).toContain("다음 고속도로 수집에서 갱신합니다");
  expect(providerErrorMessage({source: "opinet_browser", error_code: null})).toBeNull();
  expect(needsProviderAttention({enabled: true, status: "failed", error_code: "collection_lost"})).toBe(true);
});

test("필드 채움률 저하는 수집 실패가 아니라 원천 규격 확인 안내이고 확인 필요로 센다", () => {
  const message = providerErrorMessage({source: "krex_rest_area", error_code: "field_completeness_degraded",
    degraded_fields: ["route_name:all_null", "direction:all_null"]});
  expect(message).toContain("필드 채움률 저하");
  expect(message).toContain("route_name:all_null, direction:all_null");
  expect(message).not.toContain("수집 실패");
  expect(providerErrorMessage({source: "krex_rest_area", error_code: "field_completeness_degraded"})).not.toContain("()");
  expect(needsProviderAttention({enabled: true, status: "success", error_code: "field_completeness_degraded"})).toBe(true);
  const fallback = (status: string) => `fallback:${status}`;
  expect(providerStatusLabel({status: "success", error_code: "field_completeness_degraded"}, fallback)).toBe("품질 확인");
  expect(providerStatusLabel({status: "failed", error_code: "collection_failed"}, fallback)).toBe("fallback:failed");
});

test("휴게소 축소 거부는 36시간 자동 해제, 자연키 붕괴는 원천 수정 또는 1회 확인을 안내한다", () => {
  const shrink = providerErrorMessage({source: "krex_rest_area", error_code: "rest_area_shrink_refused"});
  expect(shrink).toContain("축소 거부");
  expect(shrink).toContain("36시간");
  const collapsed = providerErrorMessage({source: "krex_rest_area", error_code: "rest_area_identity_collapsed"});
  expect(collapsed).toContain("자연키 붕괴");
  expect(collapsed).toContain("krex_rest_area:<필드>");
  expect(collapsed).toContain("바로 지워");
  expect(needsProviderAttention({enabled: true, status: "failed", error_code: "rest_area_identity_collapsed"})).toBe(true);
});
