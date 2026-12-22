import { describe, expect, it } from "vitest";
import { describeCollectionEvent } from "./dagster-failure-diagnostics";

const failure = (message: string, diagnostics: Record<string, string | number | boolean>[] = [], step_key: string | null = null) =>
  describeCollectionEvent({ event_kind: "ExecutionStepFailureEvent", message, diagnostics, step_key })!;

describe("수집 실패의 고정 진단", () => {
  it("서버가 고른 오류 코드와 단계를 문장보다 먼저 쓴다", () => {
    const result = failure("KrmountTimeoutError: <redacted>",
      [{ label: "error_code", text: "SOURCE_SCHEMA_DRIFT" }, { label: "stage", text: "provider_parse" }], "collect_trail_point");
    expect(result).toContain("오류 코드: SOURCE_SCHEMA_DRIFT");
    expect(result).toContain("실패 단계: 제공기관 응답 해석");
    expect(result).not.toContain("REQUEST_TIMEOUT");
  });
  it.each([
    ["ShrunkSourceFeatureSetError: 312 → 20", "SOURCE_FEATURE_SHRINK_REFUSED"],
    ["ChangedSourceFeatureSetError: 위치 값이 비었습니다", "SOURCE_FEATURE_CHANGE_REFUSED"],
    ["KrforestRateLimitError: LIMITED_NUMBER_OF_SERVICE_REQUESTS", "PROVIDER_RATE_LIMIT"],
    ["KrforestAuthError: 등록되지 않은 서비스키", "PROVIDER_AUTH"],
    ["OperationalError: canceling statement due to lock timeout", "DATABASE_RETRYABLE"],
    ["ReadTimeout: ", "REQUEST_TIMEOUT"],
    ["KrmountServerError: HTTP 504", "PROVIDER_UNAVAILABLE"],
    ["Detected run worker status RunWorkerStatus.NOT_FOUND. Marking run 0f1e2d as failed.", "RUN_WORKER_LOST"],
    ["This run has been marked as failed from outside the execution context.", "RUN_WORKER_LOST"],
  ])("코드가 없으면 가린 문장에서 분류한다: %s", (message, code) => {
    const result = failure(message, [], "collect_recreation_forest");
    expect(result).toContain(`오류 코드: ${code}`);
    expect(result).toContain("실패 단계: 자연휴양림 수집");
    expect(result).not.toContain("0f1e2d");
  });
  it("모르는 오류·단계와 임의 metadata는 옮기지 않는다", () => {
    const secret = "fixture-unlabelled-private-key";
    const result = failure(`<script>${secret}</script> https://example.invalid/?key=${secret} SELECT * FROM private_table`, [
      { label: "raw_payload", text: secret }, { label: "stage", text: secret }, { label: "error_code", text: "__proto__" },
    ], "constructor");
    expect(result).toContain("UNKNOWN_FAILURE");
    expect(result).toContain("실패 단계: 작업 실행");
    for (const value of [secret, "https://", "<script>", "SELECT", "function"]) expect(result).not.toContain(value);
  });
});

describe("수집 결과의 고정 문구", () => {
  const output = (diagnostics: Record<string, string | number | boolean>[]) =>
    describeCollectionEvent({ event_kind: "StepOutput", message: "", diagnostics, step_key: "collect_trail_point" });

  it("받은 건수와 바뀐 건수를 0까지 보인다", () => {
    expect(output([{ label: "status", text: "success" }, { label: "collection_run_id", intValue: 7 }, { label: "received", intValue: 12345 },
      { label: "stored", intValue: 12000 }, { label: "added", intValue: 0 }, { label: "changed", intValue: -1 }, { label: "retired", floatValue: 1.5 }]))
      .toBe("자료 수집 완료\n수신 12,345 · 저장 12,000 · 추가 0");
  });
  it("저장은 했지만 채움률이 낮으면 확인할 일을 함께 보인다", () => {
    const result = output([{ label: "status", text: "success" }, { label: "error_code", text: "FIELD_COMPLETENESS_DEGRADED" }]);
    expect(result).toContain("자료 수집 완료");
    expect(result).toContain("필드 채움률 저하");
  });
  it("진단이 없으면 원래 문장을 쓰도록 비운다", () => {
    expect(output([])).toBeNull();
    expect(output([{ label: "path", text: "private-canary" }])).toBeNull();
  });
});
