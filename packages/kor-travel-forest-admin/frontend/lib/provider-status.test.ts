import {expect, test} from "vitest";
import {needsProviderAttention, neverCollected, providerErrorMessage, providerStatusLabel} from "./provider-status";

test.each(["failed", "upstream_error", "shared_job_failed", "shared_job_upstream_error"])("%s는 오류 코드가 없어도 확인이 필요하다", (status) => {
  expect(needsProviderAttention({enabled: true, status, error_code: null})).toBe(true);
});
test("정상과 비활성은 확인 필요 집계에서 제외한다", () => {
  expect(needsProviderAttention({enabled: true, status: "shared_job_success", error_code: null})).toBe(false);
  expect(needsProviderAttention({enabled: false, status: "shared_job_not_collected", error_code: null})).toBe(false);
});

test.each(["not_collected", "shared_job_not_collected"])("한 번도 받지 않은 자료(%s)는 확인할 일과 따로 센다", (status) => {
  expect(needsProviderAttention({enabled: true, status, error_code: null})).toBe(false);
  expect(neverCollected({enabled: true, status, error_code: null})).toBe(true);
  expect(neverCollected({enabled: false, status, error_code: null})).toBe(false);
  // 첫 수집이 실패했으면 확인할 일이다.
  expect(needsProviderAttention({enabled: true, status, error_code: "PROVIDER_AUTH"})).toBe(true);
  expect(neverCollected({enabled: true, status, error_code: "PROVIDER_AUTH"})).toBe(false);
});

test("축소 거부는 원인 미상 실패와 다른 문구로 저장하지 않았음을 알린다", () => {
  expect(providerErrorMessage({error_code: "source_schema_drift", partially_unread: true})).toContain("일부를 읽지 못한");
  expect(providerErrorMessage({error_code: "source_schema_drift"})).not.toContain("일부를 읽지 못한");
  const refused = providerErrorMessage({error_code: "source_feature_shrink_refused"});
  expect(refused).toContain("저장하지 않았습니다");
  expect(refused).toContain("마지막 정상 자료는 그대로");
  expect(providerErrorMessage({error_code: "collection_failed"})).toBe("수집 실패 · Dagster 실행 로그에서 원인을 확인해 주세요.");
  expect(providerErrorMessage({error_code: null})).toBeNull();
  expect(needsProviderAttention({enabled: true, status: "failed", error_code: "source_feature_shrink_refused"})).toBe(true);
});

test("필드 채움률 저하는 수집 실패가 아니라 원천 규격 확인 안내이고 확인 필요로 센다", () => {
  const message = providerErrorMessage({error_code: "field_completeness_degraded",
    degraded_fields: ["address:all_null", "phone:all_null"]});
  expect(message).toContain("필드 채움률 저하");
  expect(message).toContain("address:all_null, phone:all_null");
  expect(message).not.toContain("수집 실패");
  expect(providerErrorMessage({error_code: "field_completeness_degraded"})).not.toContain("()");
  expect(needsProviderAttention({enabled: true, status: "success", error_code: "field_completeness_degraded"})).toBe(true);
  const fallback = (status: string) => `fallback:${status}`;
  expect(providerStatusLabel({status: "success", error_code: "field_completeness_degraded"}, fallback)).toBe("품질 확인");
  expect(providerStatusLabel({status: "failed", error_code: "collection_failed"}, fallback)).toBe("fallback:failed");
});
