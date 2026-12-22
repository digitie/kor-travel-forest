import { describe, expect, it } from "vitest";
import { failureDiagnostic, gridFailureCounts, describeCollectionEvent } from "./dagster-failure-diagnostics";

const event = {
  __typename: "ExecutionStepFailureEvent", stepKey: "kma_regional_alert_events_sync", message: "step failed",
  error: { className: "DagsterExecutionStepExecutionError", message: "wrapper", cause: { className: "AlertCollectionError", message: "ALERT_PAGE_METADATA" } },
  failureMetadata: { metadataEntries: [
    { label: "error_code", text: "ALERT_PAGE_METADATA" }, { label: "stage", text: "page_validation" },
    { label: "requested_page", intValue: 1 }, { label: "metadata_field", text: "pageNo" }, { label: "metadata_type", text: "null" },
    { label: "total_count", intValue: 0 },
  ] },
};

describe("수집 실패 상세의 서버 정제", () => {
  it("단계·근본 원인·분류·0을 포함한 실제 페이지 진단을 제공한다", () => {
    const result = failureDiagnostic(event);
    expect(result).toContain("ALERT_PAGE_METADATA");
    expect(result).toContain("페이지 완결성 검사");
    expect(result).toContain("AlertCollectionError");
    expect(result).toContain("요청 페이지: 1");
    expect(result).toContain("전체 행 수: 0");
    expect(result).toContain("검사 필드: pageNo · 응답 형식: null");
  });
  it("기존 예외 chain의 안전한 행 수를 읽고 응답 규격 확인을 안내한다", () => {
    const result = failureDiagnostic({ error: { className: "Failure", message: "INVALID_ROWS_ISOLATED (received_rows=8352, parsed_rows=8351, invalid_rows=1)" } });
    expect(result).toContain("INVALID_ROWS_ISOLATED");
    expect(result).toContain("수신 행 수: 8352");
    expect(result).toContain("불량 행 수: 1");
    expect(result).toContain("나머지는 저장했습니다");
  });
  it("scope·재시도·성공 저장분과 단계 수치를 고정 규격으로 표시한다", () => {
    const result = failureDiagnostic({ failureMetadata: { metadataEntries: [
      { label: "error_code", text: "COLLECTION_TIMEOUT" }, { label: "scope", text: "fuel" },
      { label: "stage", text: "provider_fetch" }, { label: "retryable", boolValue: true },
      { label: "successful_data_preserved", boolValue: true }, { label: "publish_ms", floatValue: 150.25 },
      { label: "fuel_price_count", intValue: 0 },
    ] } });
    expect(result).toContain("제공기관 요청");
    expect(result).toContain("수집 범위: 유가");
    expect(result).toContain("재시도 가능: 예");
    expect(result).toContain("성공 저장분 보존: 예");
    expect(result).toContain("게시 소요(ms): 150.25");
    expect(result).toContain("가격 저장 수: 0");
  });
  it("auth·한도·timeout에 서로 다른 대응을 보여준다", () => {
    expect(failureDiagnostic({ message: "ALERT_PROVIDER_AUTH" })).toContain("활용신청·서비스 키 권한");
    expect(failureDiagnostic({ message: "ALERT_PROVIDER_RATE_LIMIT" })).toContain("한도 종류와 복구 정책");
    expect(failureDiagnostic({ message: "Opinet browser action failed: cause=TimeoutError" })).toContain("OPINET_BROWSER_TIMEOUT");
  });
  it("오피넷 시각 자원 차단 실패와 자동 재시도 여부를 구분한다", () => {
    const result = failureDiagnostic({ message: "교통정보 수집에 실패했습니다(status=failed): Opinet browser resource policy failed command=Fetch.failRequest cause=Error reason=unclassified" });
    expect(result).toContain("오류 코드: OPINET_BROWSER_RESOURCE_POLICY");
    expect(result).not.toContain("Fetch.failRequest");
    const metadata = (auto: boolean) => failureDiagnostic({ failureMetadata: { metadataEntries: [
      { label: "error_code", text: "DATABASE_RETRYABLE" }, { label: "auto_retry", boolValue: auto }] } });
    expect(metadata(true)).toContain("자동 재시도: 예");
    expect(metadata(false)).toContain("자동 재시도: 아니오 · 필요하면 재시도 버튼");
    expect(metadata(true)).toContain("DB 잠금 경합");
  });
  it("URL·키·SQL·HTML·임의 metadata를 응답에 그대로 전달하지 않는다", () => {
    const secret = "fixture-unlabelled-private-key";
    const result = describeCollectionEvent({ event_kind: "ExecutionStepFailureEvent",
      message: `ALERT_PAGE_METADATA <script>${secret}</script> https://example.invalid/?key=${secret} SELECT * FROM private_table`,
      diagnostics: [
        { label: "raw_payload", text: secret }, { label: "stage", text: secret },
        { label: "metadata_field", text: secret }, { label: "requested_page", intValue: -1 },
        { label: "page_size", floatValue: Infinity }, { label: "total_count", intValue: 1_000_000_001 },
      ],
    });
    const serialized = JSON.stringify(result);
    for (const value of [secret, "https://", "<script>", "SELECT", "raw_payload", '"stack"', '"error"']) expect(serialized).not.toContain(value);
    expect(serialized).toContain("ALERT_PAGE_METADATA");
    expect(serialized).not.toContain("요청 페이지");
  });
  it.each([
    "Detected run worker status RunWorkerStatus.NOT_FOUND. Marking run 0f1e2d as failed.",
    "This run has been marked as failed from outside the execution context.",
  ])("작업자가 결과 없이 사라진 실행은 미등록 오류가 아니라 실행 소실로 안내한다: %s", (message) => {
    const result = failureDiagnostic({ message, stepKey: "collect_fuel_forest" });
    expect(result).toContain("오류 코드: RUN_WORKER_LOST");
    expect(result).toContain("재시도하면 같은 회차를 저장된 진행분에서 이어 합니다");
    expect(result).not.toContain("UNKNOWN_FAILURE");
    expect(result).not.toContain("0f1e2d");
  });
  it("새 오류는 고정된 미등록 안내를 주고 위조한 class·stage는 숨긴다", () => {
    const result = failureDiagnostic({ message: "unknown-secret", stepKey: "constructor", error: { className: "unknown-secret" }, failureMetadata: { metadataEntries: [{ label: "error_code", text: "__proto__" }] } });
    expect(result).toContain("UNKNOWN_FAILURE");
    expect(result).toContain("실패 단계: 작업 실행");
    expect(result).not.toContain("unknown-secret");
    expect(result).not.toContain("function");
  });

});

describe("한도·부분 완료 복구 정책",()=>{
 it("일일한도와 초당보호를 서로 다른 복구 정책으로 보인다",()=>{
  const message=(scope:string,retryable:boolean,hint:string)=>failureDiagnostic({failureMetadata:{metadataEntries:[{label:"error_code",text:"PROVIDER_RATE_LIMIT"},{label:"rate_limit_scope",text:scope},{label:"retryable",boolValue:retryable},{label:"recovery_hint",text:hint}]}});
  const daily=message("daily",false,"WAIT_QUOTA_RESET"),burst=message("per_second",true,"RETRY_AFTER_BACKOFF");
  expect(daily).toContain("일일");expect(daily).toContain("아니오 · 복구 정책 확인");expect(daily).toContain("일일 한도 초기화 이후");expect(burst).toContain("초당");expect(burst).toContain("예 · 호출 보호 후");
 });
 it.each(["COLLECTION_DEFERRED","DERIVED_CACHE_DEFERRED","FIELD_COMPLETENESS_DEGRADED","FIELD_COMPLETENESS_BLOCKED","INVALID_ROWS_ISOLATED"])("%s는 고정 복구 원인을 설명한다",code=>{const text=failureDiagnostic({failureMetadata:{metadataEntries:[{label:"error_code",text:code}]}});expect(text).toContain(code);expect(text).not.toContain("UNKNOWN_FAILURE");expect(text).not.toContain("무제한 재시도");});
});

describe("격자 실패 JSON의 고정 진단",()=>{
 it("허용 원인별 건수와 전체 격자 실패 코드를 표시한다",()=>{
  const result=failureDiagnostic({failureMetadata:{metadataEntries:[{label:"error_code",text:"KMA_ALL_GRIDS_FAILED"},{label:"planned_grids",intValue:20},{label:"grid_failure_counts",jsonString:JSON.stringify({PROVIDER_NETWORK:2,PROVIDER_SERVER:3,PROVIDER_PARSE:4,PROVIDER_NO_DATA:5,DB_LOCK_CONTENTION:6,private:"private-canary"})}]}});
  expect(result).toContain("KMA_ALL_GRIDS_FAILED");expect(result).not.toContain("UNKNOWN_FAILURE");expect(result).toContain("계획 격자 수: 20");expect(result).toContain("제공기관 연결 실패: 2");expect(result).toContain("제공기관 서버 오류: 3");expect(result).toContain("제공기관 응답 해석 실패: 4");expect(result).toContain("제공기관 자료 없음: 5");expect(result).toContain("DB 잠금 경합: 6");expect(result).not.toContain("private-canary");
 });
 it.each(["{","[]",JSON.stringify({PROVIDER_NETWORK:"2",PROVIDER_SERVER:-1,PROVIDER_PARSE:0.2,PROVIDER_NO_DATA:1e10,DB_LOCK_CONTENTION:{private:"private-canary"}}),JSON.stringify({PROVIDER_NETWORK:1,padding:"x".repeat(4096)}),JSON.stringify({PROVIDER_NETWORK:1,padding:"한".repeat(2000)})])("잘못되거나 4KB를 넘는 JSON은 원문 없이 제외한다",jsonString=>{expect(gridFailureCounts([{label:"grid_failure_counts",jsonString}])).toEqual({});});
 it("0은 보존하고 임의 metadata JSON은 읽지 않는다",()=>{expect(gridFailureCounts([{label:"grid_failure_counts",jsonString:'{"PROVIDER_NETWORK":0,"private":"private-canary"}'}])).toEqual({PROVIDER_NETWORK:0});expect(gridFailureCounts([{label:"private",jsonString:'{"PROVIDER_NETWORK":2}'}])).toEqual({});});
});

describe("전량 실패(ALL_SOURCES_FAILED) 진단(2026-11-24 소유자 결정)", () => {
  it("전량 실패 run을 미등록 오류가 아닌 고정 사유로 보인다", () => {
    const text = failureDiagnostic({ __typename: "ExecutionStepFailureEvent", stepKey: "collect_fuel_forest",
      message: "원천 2곳이 모두 실패했습니다(ALL_SOURCES_FAILED).",
      failureMetadata: { metadataEntries: [
        { label: "error_code", text: "ALL_SOURCES_FAILED" }, { label: "stage", text: "provider_fetch" },
        { label: "status", text: "failed" }, { label: "recovery_hint", text: "CHECK_RUN_DETAIL" },
        { label: "successful_data_preserved", boolValue: true },
        { label: "collection_run_status", text: "partial_success" },
        { label: "retryable", boolValue: false }, { label: "source_error_code", text: "PROVIDER_RATE_LIMIT" },
      ] } });
    expect(text).toContain("오류 코드: ALL_SOURCES_FAILED");
    expect(text).not.toContain("UNKNOWN_FAILURE");
    expect(text).toContain("실패 단계: 제공기관 요청");
    expect(text).toContain("원천 전부, 또는 한 제공기관의 호출 전부가 실패했습니다");
    expect(text).toContain("저장 결과: 실패");
    expect(text).not.toContain("일부 실패");
    expect(text).not.toContain("partial_success");
    expect(text).toContain("재시도 가능: 아니오");
    expect(text).toContain("원인 분류: PROVIDER_RATE_LIMIT · 제공기관 호출 한도에 도달했습니다.");
  });
  it("원인 분류는 등록된 코드만 싣는다", () => {
    const text = failureDiagnostic({ failureMetadata: { metadataEntries: [
      { label: "error_code", text: "ALL_SOURCES_FAILED" }, { label: "source_error_code", text: "private-canary" },
    ] } });
    expect(text).not.toContain("원인 분류");
    expect(text).not.toContain("private-canary");
  });
});
