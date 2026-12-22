/** 실패 원문은 서버에서 고정 코드·허용된 숫자/분류로 축약한다. URL·SQL·키는 반환하지 않는다. */
type ObjectValue = Record<string, unknown>;
export type CollectionEvent = {
  event_kind?: string | null;
  message: string;
  step_key?: string | null;
  diagnostics?: Record<string, string | number | boolean>[];
};
const object = (value: unknown): ObjectValue => value !== null && typeof value === "object" && !Array.isArray(value) ? value as ObjectValue : {};
const text = (value: unknown) => typeof value === "string" ? value : "";

/** 소통 저장 실패·통계 재대조 지연의 고정 원인 코드(backend `DATABASE_FAILURE_REASONS`, `sqlstate_<등급>`). */
export const TRAFFIC_REASON_LABELS: Record<string, string> = { statement_timeout: "DB 문장 시간 초과", lock_timeout: "DB 잠금 대기 초과", deadlock: "DB 교착", serialization: "DB 직렬화 충돌", unique_violation: "중복 키 충돌", connection: "DB 연결 오류", client_timeout: "DB 응답 대기 초과", cancelled: "실행 취소·시간 예산 종료", busy: "다른 실행이 통계 갱신 중", database: "기타 DB 오류", other: "기타 오류" };
export const TRAFFIC_STEP_LABELS: Record<string, string> = { raw_response: "응답 원본 저장", history: "관측 이력 저장", current_upsert: "현재값 승격", touched_statistics: "원천 안 5분 통계", commit: "원천 확정", statistics: "최근 2시간 통계 재대조" };
/** 허용된 원인 코드만 한국어로 바꾼다. 그 밖의 값은 null(화면에 싣지 않음). */
export function trafficReasonLabel(value: unknown): string | null {
  if (typeof value !== "string") return null;
  if (Object.hasOwn(TRAFFIC_REASON_LABELS, value)) return TRAFFIC_REASON_LABELS[value];
  const sqlstate = value.match(/^sqlstate_([0-9A-Z]{2})$/);
  return sqlstate ? `DB 오류(SQLSTATE 등급 ${sqlstate[1]})` : null;
}
/** 소통 5분 통계 재대조 지연 안내(원본·이번 원본의 통계는 보존, 다음 수집이 자동 복구). */
export const TRAFFIC_STATISTICS_DEFERRED_NOTE = "원본·통계 보존 · 소통 5분 통계 최근 2시간 재대조 대기 (다음 수집이 자동 복구)";
/** 장기 복구를 이번 실행에서 건너뛴 사유(backend `REPAIR_DEFER_REASONS`). */
export const TRAFFIC_REPAIR_DEFER_LABELS: Record<string, string> = { run_budget: "이번 수집이 이미 오래 걸림", window_deferred: "최근 2시간 재대조가 지연됨", failure_backoff: "구간이 연속 실패해 한 시간 쉬는 중" };
const UTC_SECOND = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/;
/** backend가 싣는 UTC 초 단위 시각(`…Z`)을 KST `MM.DD HH:mm`으로 바꾼다(실행 환경 ICU와 무관). 형식이 다르면 null. */
export function trafficRepairTime(value: unknown): string | null {
  if (typeof value !== "string" || !UTC_SECOND.test(value)) return null;
  const time = Date.parse(value);
  if (!Number.isFinite(time)) return null;
  const kst = new Date(time + 9 * 3_600_000), pad = (part: number) => String(part).padStart(2, "0");
  return `${pad(kst.getUTCMonth() + 1)}.${pad(kst.getUTCDate())} ${pad(kst.getUTCHours())}:${pad(kst.getUTCMinutes())}`;
}
/**
 * 소통 5분 통계의 어긋남(최근 2시간 재대조·장기 복구가 바로잡은 행)과 장기 복구 결과의 고정 안내.
 * 어긋남과 복구 실패는 경고(실패 아님 — 이미 바로잡았거나 다음 수집이 같은 구간부터 다시 한다), 나머지는 안내다.
 * 허용된 상태·사유·형식의 값만 읽는다.
 */
export function trafficStatisticsNotes(entries: readonly ObjectValue[]): { notes: string[]; warning: boolean } {
  const values: ObjectValue = {};
  for (const entry of entries) {
    const label = text(entry.label);
    if (label.startsWith("traffic_statistics_")) values[label] = entry.intValue ?? entry.floatValue ?? entry.boolValue ?? entry.text;
  }
  const rows = (key: string) => { const value = values[key]; return typeof value === "number" && Number.isInteger(value) && value > 0 && value <= 1e9 ? value : 0; };
  const notes: string[] = [];
  const drift = rows("traffic_statistics_drift_rows"), repairDrift = rows("traffic_statistics_repair_drift_rows");
  if (drift) notes.push(`소통 5분 통계 어긋남 ${drift}행 바로잡음 · 최근 2시간 재대조 (반복되면 수집 실패 이력·수동 수정 확인)`);
  const start = trafficRepairTime(values.traffic_statistics_repair_range_start), end = trafficRepairTime(values.traffic_statistics_repair_range_end);
  const range = start && end ? ` (${start}~${end} KST)` : "";
  const status = text(values.traffic_statistics_repair_status), reason = text(values.traffic_statistics_repair_reason);
  if (status === "repaired") notes.push(repairDrift ? `소통 5분 통계 장기 복구: 원본과 다른 ${repairDrift}행 바로잡음${range}` : `소통 5분 통계 장기 복구 확인${range} · 어긋남 없음`);
  if (status === "busy") notes.push("소통 5분 통계 장기 복구 양보 · 다른 통계 갱신 중 (다음 수집이 이어서)");
  if (status === "deferred") notes.push(`소통 5분 통계 장기 복구 건너뜀${Object.hasOwn(TRAFFIC_REPAIR_DEFER_LABELS, reason) ? ` · ${TRAFFIC_REPAIR_DEFER_LABELS[reason]}` : ""} (다음 수집이 이어서)`);
  const failure = trafficReasonLabel(reason);
  if (status === "failed") notes.push(`소통 5분 통계 장기 복구 실패${failure ? ` · 원인 ${failure}` : ""} · 다음 수집이 같은 구간부터 다시`);
  if (values.traffic_statistics_repair_sweep_complete === true) notes.push("소통 5분 통계 장기 복구 한 바퀴 완료");
  if (values.traffic_statistics_repair_budget_exhausted === true) notes.push("소통 5분 통계 장기 복구 실행 예산 소진 · 다음 수집이 이어서");
  return { notes, warning: drift > 0 || repairDrift > 0 || status === "failed" };
}

export const GRID_FAILURE_LABELS:Record<string,string>={PROVIDER_NETWORK:"제공기관 연결 실패",PROVIDER_SERVER:"제공기관 서버 오류",PROVIDER_PARSE:"제공기관 응답 해석 실패",PROVIDER_NO_DATA:"제공기관 자료 없음",DB_LOCK_CONTENTION:"DB 잠금 경합"};

/** JSON metadata 중 고정된 격자 오류 건수만 읽는다. 임의 키·값·원문은 반환하지 않는다. */
export function gridFailureCounts(raw:unknown):Record<string,number> {
  if(!Array.isArray(raw))return {};
  const entry=raw.slice(0,64).map(object).find(value=>value.label==="grid_failure_counts");
  const encoded=entry?.jsonString;
  if(typeof encoded!=="string"||encoded.length>4096||new TextEncoder().encode(encoded).byteLength>4096)return {};
  try{
    const parsed=object(JSON.parse(encoded)),counts:Record<string,number>={};
    for(const key of Object.keys(GRID_FAILURE_LABELS)){
      const value=parsed[key];
      if(typeof value==="number"&&Number.isInteger(value)&&value>=0&&value<=1_000_000_000)counts[key]=value;
    }
    return counts;
  }catch{return {};}
}

const reasons: Record<string, [string, string]> = {
  KMA_ALL_GRIDS_FAILED: ["이번 기상청 조회 대상 격자의 수집이 모두 미완료입니다.", "원인별 건수와 제공기관·DB 상태를 확인하고 다음 수집에서 재개하세요. 마지막 정상 자료를 빈 결과로 바꾸지 않습니다."],
  COLLECTION_DEFERRED: ["현재 수집이 진행 중이거나 수집 주기에 따라 이번 실행을 이월했습니다.", "기존 실행과 다음 수집 시각을 확인하세요. 기존 정상 자료는 유지합니다."],
  FIELD_COMPLETENESS_BLOCKED: ["필드 채움률이 degraded라 차단 모드(COLLECTION_FIELD_COMPLETENESS_BLOCKING=true)가 이번 배치를 저장하지 않았습니다.", "직전 성공 자료는 그대로입니다. 원천 응답 규격(필드 이름)과 provider 라이브러리를 고치거나, 원천이 정당하게 바뀌었으면 선언·확인 설정을 고친 뒤 다시 수집하세요."],
  FIELD_COMPLETENESS_DEGRADED: ["수집은 성공했지만 채워져 있던 원천 필드가 비어 들어왔습니다(필드 채움률 저하).", "결과의 degraded 필드와 원천 응답 규격(필드 이름 변경)·provider 라이브러리를 확인하세요. 저장 자료와 export는 막지 않았습니다."],
  DERIVED_CACHE_DEFERRED: ["관측 자료는 저장했지만 파생 자료(조회 캐시 또는 통계) 갱신이 지연됐습니다.", "저장 자료는 유지합니다. 다음 갱신 결과를 확인하세요."],
  REFERENCE_EXPORT_DEFERRED: ["기준자료의 파생 읽기 본문 준비가 지연됐습니다.", "마지막 정상 읽기 본문을 유지합니다. 다음 준비 실행을 확인하세요."],
  REFERENCE_EXPORT_PARTIAL: ["수집 자료는 저장했고, 일부 기준정보 export 본문(Map 읽기용) 준비만 실패했습니다.", "수집 자료와 마지막 정상 본문은 그대로입니다. 실패한 종류는 다음 준비나 첫 export 요청이 본문을 다시 구성합니다. 같은 종류가 반복해서 실패하면 오류 유형을 확인하세요."],
  REFERENCE_EXPORT_FAILED: ["기준정보 export 본문(Map 읽기용)을 한 종류도 준비하지 못했습니다.", "수집 자료와 마지막 정상 본문은 그대로이고, 첫 export 요청이 본문을 직접 구성합니다. 반복되면 DB 상태와 오류 유형을 확인하세요."],
  REFERENCE_EXPORT_BUSY: ["다른 준비가 같은 기준정보 export 본문을 만드는 중이라 이번 준비를 건너뛰었습니다.", "실패가 아닙니다. 다음 준비가 그 본문을 재사용합니다. 같은 종류가 연속 3회 겹치면 실패로 올려 표시하니 그때는 잠금을 쥔 DB 세션을 확인하세요."],
  ALERT_PAGE_METADATA: ["특보 응답의 페이지 번호·크기·전체 행 수가 완결성 조건과 다릅니다.", "페이지 진단값과 제공기관 응답 규격을 확인하세요. 잘못된 결과는 게시하지 않았습니다."],
  ALERT_PAGE_ROWS: ["특보 페이지의 선언된 행 수와 실제 행 수가 다릅니다.", "원천 응답을 확인하세요. 마지막 정상 자료를 유지합니다."],
  ALERT_PAGE_TOTAL_CHANGED: ["특보 페이지 조회 중 전체 행 수가 바뀌었습니다.", "다음 정기 수집에서 다시 확인합니다. 이번 불완전 결과는 게시하지 않았습니다."],
  ALERT_PAGE_DUPLICATE: ["특보 페이지에 같은 발표가 중복됐습니다.", "원천 페이지와 중복 식별자를 확인해야 합니다."],
  ALERT_FIRST_PAGE_CHANGED: ["전체 조회 중 특보 첫 페이지 내용이 바뀌었습니다.", "다음 정기 수집에서 다시 확인합니다. 마지막 정상 자료를 유지합니다."],
  ALERT_TOO_MANY_ROWS: ["특보 응답이 수집 행·페이지 상한을 넘었습니다.", "원천 범위와 수집 상한을 확인하세요. 상한을 자동으로 우회하지 않습니다."],
  ALERT_RESPONSE_TOO_LARGE: ["특보 응답이 허용 크기를 넘었습니다.", "원천 응답 크기와 수집 범위를 확인하세요."],
  ALERT_RUN_OWNERSHIP_LOST: ["특보 수집 실행의 소유권이 회수됐습니다.", "기존 작업자 상태를 먼저 확인하세요. 중복 실행하지 않습니다."],
  ALERT_PROVIDER_AUTH: ["기상청 인증 또는 서비스 접근 권한이 거절됐습니다.", "활용신청·서비스 키 권한을 확인해야 합니다. 즉시 반복 호출하지 않습니다."],
  ALERT_PROVIDER_RATE_LIMIT: ["기상청 호출 한도에 도달했습니다.", "한도 종류와 복구 정책을 확인하세요. 초당 한도는 호출 보호 후, 일일 한도는 초기화 이후에 다시 수집합니다."],
  ALERT_PROVIDER_UNAVAILABLE: ["기상청 네트워크 또는 제공기관 요청에 실패했습니다.", "제공기관 상태를 확인하고 다음 정기 실행 결과를 확인하세요."],
  ALERT_TIMEOUT: ["특보 요청 또는 게시가 실행 시간 예산을 넘었습니다.", "다음 정기 실행에서 재시도합니다. 반복되면 단계별 시간을 확인하세요."],
  ALERT_COLLECTION_CANCELLED: ["특보 수집이 취소됐습니다.", "취소 요청과 실행 소유권을 확인하세요."],
  ALERT_COLLECTION_FAILED: ["특보 수집을 완료하지 못했습니다.", "실행 단계와 오류 유형을 확인하세요. 원문은 별도 Dagster에서 확인할 수 있습니다."],
  TRAFFIC_FLOW_INVALID_RECORDS: ["고속도로 소통 응답에 해석할 수 없는 행이 있습니다.", "수신·파싱·불량 행 수와 제공기관 필드 규격을 확인하세요. 정상 저장분은 유지합니다."],
  INVALID_ROWS_ISOLATED: ["원천 응답의 일부 행이 규격과 달라 그 행만 격리하고 나머지는 저장했습니다.", "수신·해석·불량 행 수를 확인하세요. 같은 응답은 다시 요청하지 않으며 불량 비율이 상한을 넘으면 실패로 남깁니다."],
  TRAFFIC_FLOW_COUNT: ["고속도로 소통의 선언 건수와 실제 전체 목록이 다릅니다.", "불완전한 목록으로 현재 자료를 바꾸지 않습니다. 다음 정기 실행을 확인하세요."],
  PROVIDER_AUTH: ["제공기관 인증 또는 접근 권한이 거절됐습니다.", "서비스 활용신청·인증 설정을 확인하세요. 즉시 반복 호출하지 않습니다."],
  PROVIDER_RATE_LIMIT: ["제공기관 호출 한도에 도달했습니다.", "한도 종류와 복구 정책을 확인하세요. 초당 한도는 호출 보호 후, 일일 한도는 초기화 이후에 다시 수집합니다."],
  REQUEST_TIMEOUT: ["제공기관 요청이 제한 시간 안에 끝나지 않았습니다.", "다음 정기 실행에서 재시도합니다. 반복되면 제공기관 응답과 네트워크를 확인하세요."],
  DATABASE_RETRYABLE: ["DB 잠금 경합 또는 일시적인 저장 시간 초과가 발생했습니다.", "저장 재시도 결과와 DB 대기를 확인하세요. 외부 자료를 중복 수집하지 않습니다."],
  ALL_SOURCES_FAILED: ["이번 실행에서 시도한 제공기관 원천 전부, 또는 한 제공기관의 호출 전부가 실패했습니다. 제공기관 전면 장애나 응답 규격 변경과 구분할 수 없어 부분 실패 기준(건수·비율)과 무관하게 실패로 남깁니다.", "제공기관 상태·인증·응답 규격과 DB 대기(잠금·시간 초과)를 확인하세요. 저장한 이력·기준정보와 마지막 정상 자료는 유지합니다. 다음 정기 실행 결과를 확인하세요."],
  PARTIAL_SOURCE_FAILURE: ["일부 원천 또는 데이터셋 수집에 실패했습니다.", "성공 저장분과 마지막 정상 자료를 유지합니다. 실패한 원천의 후속 실행을 확인하세요."],
  OPINET_BROWSER_TIMEOUT: ["오피넷 브라우저의 지역·유종 조회가 제한 시간을 넘었습니다.", "저장한 정상 결과와 호출 보호를 유지합니다. 다음 정기 재시도 결과를 확인하세요."],
  OPINET_BROWSER_RESOURCE_POLICY: ["오피넷 브라우저의 이미지·글꼴 차단 명령이 실패했습니다.", "저장한 정상 결과와 진행분을 유지합니다. 자동 재시도 또는 재시도가 남은 지역부터 이어 합니다."],
  COLLECTION_TIMEOUT: ["수집 실행이 허용된 시간 예산을 넘었습니다.", "실패 단계와 처리 건수를 확인하세요. 호출 보호 간격을 지켜 재시도합니다."],
  COLLECTION_FAILED: ["수집을 완료하지 못했습니다.", "실패 단계와 성공 저장 건수를 확인하세요. 성공 저장분은 유지합니다."],
  VADAHUB_SCHEMA_CHANGED: ["배편 기준자료의 공식 파일 형식이 기존 규격과 달라졌습니다.", "실패한 데이터셋의 파일 규격을 확인해야 합니다. 마지막 정상 자료는 보존합니다."],
  VADAHUB_SOURCE_FAILED: ["배편 기준자료의 일부 원천을 읽지 못했습니다.", "실패한 데이터셋을 확인하고 호출 보호 이후 후속 실행을 확인하세요."],
  RUN_WORKER_LOST: ["실행 작업자(프로세스)가 결과를 남기지 못하고 사라졌습니다. 작업자 재시작·강제 종료·배포 중단에서 생깁니다.", "마지막 정상 자료는 그대로입니다. 유가 수집은 회수 sensor가 실행 소실로 기록하며, 재시도하면 같은 회차를 저장된 진행분에서 이어 합니다. 다른 작업은 다음 정기 실행을 확인하세요."],
  UNKNOWN_FAILURE: ["등록되지 않은 실행 오류입니다. 원문은 보안상 이 화면에 전달하지 않습니다.", "실행 ID로 Dagster 원본을 확인하세요. 확인 전 무제한 재시도하지 않습니다."],
};
const stages: Record<string, string> = { run_start: "실행 시작", page_request: "원천 페이지 요청", page_validation: "페이지 완결성 검사", publication: "자료 게시", fetch: "원천 요청", normalize: "자료 정규화", publish: "DB 게시", storage: "DB 저장", provider_parse: "제공기관 응답 해석", provider_fetch: "제공기관 요청", collection: "수집 실행", validation: "원천 자료 규격 검사" };
const steps: Record<string, string> = { collect_airport_parking: "공항 주차 수집", enrich_new_reference_locations: "기준정보 좌표 보강", collect_place_locations: "VWorld 장소 좌표 조회", collect_kakao_place_locations: "카카오 장소 좌표 조회", kma_regional_alert_events_sync: "지역별 기상특보 수집", collect_highway_forest: "고속도로 소통·돌발 수집", collect_fuel_forest: "주유소·유가 수집", collect_vadahub_reference: "배편 기준자료 수집", prepare_reference_exports: "기준정보 export 본문 준비", refresh_addresses: "주소 갱신" };
/** 기준정보 export 본문 종류(고정 식별자)와 종류 목록 metadata. 목록에 없는 값이 하나라도 있으면 표시하지 않는다. */
const referenceKinds: Record<string, string> = { "rail-stations-v1": "철도역", "ferry-ports-v1": "여객선 터미널", "bus-terminals-v1": "버스터미널", "parking-current-v1": "공항 주차 현재값" };
const referenceKindLabels: Record<string, string> = { failed_kinds: "준비 실패 종류", deferred_kinds: "준비 이월 종류", busy_kinds: "다른 준비와 겹친 종류" };
function referenceKindList(value: unknown): string | null {
  const raw = text(value);
  if (!/^[a-z0-9-]{1,40}(,[a-z0-9-]{1,40}){0,7}$/.test(raw)) return null;
  const names = raw.split(",").map(kind => Object.hasOwn(referenceKinds, kind) ? referenceKinds[kind] : null);
  return names.every(name => name !== null) ? names.join(", ") : null;
}
const trafficDeferredReason: [string, string] = ["고속도로 소통 원본과 이번 원본의 5분 통계는 저장했지만 최근 2시간 통계 재대조가 미뤄졌습니다.", "원본·성공 상태·이번 원본의 통계는 유지합니다. 다음 정기 수집이 최근 2시간을 다시 만듭니다. 여러 번 연속되면 지연 원인과 소통 통계 재대조 시간을 확인하세요."];
const numbers: Record<string, string> = { planned_grids: "계획 격자 수", failed_grids: "미완료 격자 수", deferred_grids: "재개 대기 격자 수", requested_page: "요청 페이지", returned_page: "반환 페이지", page_size: "페이지 크기", total_count: "전체 행 수", expected_rows: "예상 행 수", returned_rows: "반환 행 수", requests_fetched: "요청 횟수", http_status: "HTTP 상태", received_rows: "수신 행 수", parsed_rows: "파싱 행 수", invalid_rows: "불량 행 수", fetch_ms: "요청 소요(ms)", normalize_ms: "정규화 소요(ms)", publish_ms: "게시 소요(ms)", published_values: "저장 값 수", completed_grids: "완료 격자 수", run_id: "저장 실행 ID", error_count: "오류 수", raw_response_count: "저장 원문 수", traffic_snapshot_count: "소통 저장 수", incident_snapshot_count: "돌발 저장 수", fuel_station_count: "주유소 저장 수", fuel_price_count: "가격 저장 수", failed_dataset_count: "실패 데이터셋 수", successful_dataset_count: "성공 데이터셋 수", traffic_history_seconds: "소통 이력 저장(초)", traffic_current_upsert_seconds: "소통 현재값 승격(초)", traffic_touched_statistics_seconds: "원천 안 5분 통계(초)", traffic_statistics_seconds: "소통 통계 재대조(초)", traffic_unchanged_rows: "소통 반복 관측(확인만)", traffic_touched_buckets: "원천 안 재집계 5분 구간", parking_sources_total: "시도한 주차 원천 수", parking_sources_failed: "실패한 주차 원천 수", provider_calls: "제공기관 호출 수", provider_failed: "실패한 호출 수", vworld_provider_calls: "VWorld 호출 수", vworld_provider_failed: "VWorld 실패 호출 수", kakao_provider_calls: "카카오 호출 수", kakao_provider_failed: "카카오 실패 호출 수", traffic_statistics_drift_rows: "최근 2시간 통계 어긋남 행", traffic_statistics_repair_drift_rows: "장기 복구 어긋남 행" };
const fieldNames = new Set(["totalCount", "pageNo", "numOfRows"]);
const fieldTypes = new Set(["null", "boolean", "integer", "number", "string", "object", "array"]);
const classNames = new Set(["Failure", "AlertCollectionError", "KrexParseError", "TimeoutError", "RuntimeError", "ValueError", "KeyError", "TypeError", "OperationalError", "IntegrityError", "DagsterExecutionStepExecutionError", "SchemaError", "ValidationError"]);

const values: Record<string, Record<string, string>> = {
  rate_limit_scope: { daily: "일일 호출 한도", per_second: "초당 호출 한도" },
  dataset: { passenger_routes: "연안여객 항로", ferry_routes: "도선 항로", ferry_facilities: "도선 시설", official_terminals: "공식 여객터미널 파일" },
  scope: { highway: "고속도로", fuel: "유가" },
  status: { failed: "실패", failure: "실패", partial_success: "일부 실패", skipped: "건너뜀" },
  recovery_hint: { CHECK_RUN_DETAIL: "실행 상세 확인", CHECK_RESPONSE_CONTRACT: "응답 규격 확인 후 재시도", RETRY_AFTER_BACKOFF: "호출 보호 시간 이후 재시도", WAIT_QUOTA_RESET: "일일 한도 초기화 이후 재시도" },
};
function errorChain(raw: unknown): ObjectValue[] {
  const chain: ObjectValue[] = [];
  for (let value = object(raw); Object.keys(value).length && chain.length < 4; value = object(value.cause)) chain.push(value);
  return chain;
}
function metadata(raw: unknown): ObjectValue {
  const result: ObjectValue = {};
  const entries = object(raw).metadataEntries;
  if (!Array.isArray(entries)) return result;
  for (const value of entries.slice(0, 64)) {
    const entry = object(value), label = text(entry.label);
    const number = entry.intValue ?? entry.floatValue;
    if ((label === "retryable" || label === "successful_data_preserved" || label === "auto_retry" || label === "traffic_statistics_refreshed" || label === "traffic_source_committed") && typeof entry.boolValue === "boolean") result[label] = entry.boolValue;
    else if ((label === "traffic_statistics_deferred_reason" || label === "traffic_store_failure_reason") && trafficReasonLabel(entry.text) !== null) result[label] = entry.text;
    else if (label === "traffic_failed_step" && Object.hasOwn(TRAFFIC_STEP_LABELS, text(entry.text))) result[label] = entry.text;
    else if (Object.hasOwn(values, label) && Object.hasOwn(values[label], text(entry.text))) result[label] = entry.text;
    else if (label === "error_type" && classNames.has(text(entry.text))) result[label] = entry.text;
    else if (Object.hasOwn(numbers, label) && typeof number === "number" && Number.isFinite(number) && number >= 0 && number <= 1_000_000_000) result[label] = number;
    else if (label === "error_code" && Object.hasOwn(reasons, text(entry.text))) result[label] = entry.text;
    else if (label === "source_error_code" && Object.hasOwn(reasons, text(entry.text)) && text(entry.text) !== "UNKNOWN_FAILURE") result[label] = entry.text;
    else if (label === "stage" && Object.hasOwn(stages, text(entry.text))) result[label] = entry.text;
    else if (label === "metadata_field" && fieldNames.has(text(entry.text))) result[label] = entry.text;
    else if (label === "metadata_type" && fieldTypes.has(text(entry.text))) result[label] = entry.text;
    else if (Object.hasOwn(referenceKindLabels, label) && referenceKindList(entry.text) !== null) result[label] = referenceKindList(entry.text);
  }
  return result;
}
function codeFor(message: string, data: ObjectValue): string {
  if (typeof data.error_code === "string") return data.error_code;
  const known = Object.keys(reasons).find(code => code !== "UNKNOWN_FAILURE" && new RegExp(`\\b${code}\\b`).test(message));
  if (known) return known;
  // Dagster run monitoring·외부 실패 표시: 작업자가 결과 없이 사라진 실행(op 예외가 아니다).
  if (/Detected run worker status|marked as failed from outside the execution context/.test(message)) return "RUN_WORKER_LOST";
  if (/traffic flow response contains invalid records/.test(message)) return "TRAFFIC_FLOW_INVALID_RECORDS";
  if (/traffic flow count must match|incomplete total_count/.test(message)) return "TRAFFIC_FLOW_COUNT";
  if (/quota|rate.limit|429/i.test(message)) return "PROVIDER_RATE_LIMIT";
  if (/AuthError|인증.*거절|등록되지 않은 서비스키/.test(message)) return "PROVIDER_AUTH";
  if (/deadlock detected|LockNotAvailable|lock timeout|statement timeout/.test(message)) return "DATABASE_RETRYABLE";
  if (/Opinet browser resource policy failed/.test(message)) return "OPINET_BROWSER_RESOURCE_POLICY";
  if (/Opinet.*TimeoutError|Opinet.*timeout/i.test(message)) return "OPINET_BROWSER_TIMEOUT";
  if (/TimeoutError|timed out|시간.*초과/.test(message)) return "REQUEST_TIMEOUT";
  if (/partial_success|일부.*수집.*실패|모든 dataset 수집이 실패/.test(message)) return "PARTIAL_SOURCE_FAILURE";
  return "UNKNOWN_FAILURE";
}

/** 임의 예외 문자열을 복사하지 않고 안전한 오류 분류와 숫자만 새 문자열로 만든다. */
export function failureDiagnostic(raw: unknown): string {
  const event = object(raw), chain = errorChain(event.error), data = metadata(event.failureMetadata);
  const input = [text(event.message), ...chain.flatMap(item => [text(item.className), text(item.message)])].map(value => value.slice(0, 8192)).join("\n");
  for (const key of ["received_rows", "parsed_rows", "invalid_rows"]) {
    const match = input.match(new RegExp(`\\b${key}=([0-9]{1,9})\\b`));
    if (match && data[key] === undefined) data[key] = Number(match[1]);
  }
  const code = codeFor(input, data);
  // 같은 DERIVED_CACHE_DEFERRED라도 소통 5분 통계 재대조 지연은 "캐시"가 아니므로 고정 사유를 바꾼다.
  const [reason, retry] = code === "DERIVED_CACHE_DEFERRED" && data.traffic_statistics_refreshed === false ? trafficDeferredReason : reasons[code];
  const lines = [`오류 코드: ${code}`, `실패 단계: ${(Object.hasOwn(stages, text(data.stage)) ? stages[text(data.stage)] : Object.hasOwn(steps, text(event.stepKey)) ? steps[text(event.stepKey)] : "작업 실행")}`, `원인: ${reason}`, `대응: ${retry}`];
  const classes = [...new Set(chain.map(item => text(item.className)).filter(name => classNames.has(name)))];
  if (classes.length) lines.push(`오류 유형: ${classes.join(" → ")}`);
  if (data.source_error_code && data.source_error_code !== code) lines.push(`원인 분류: ${data.source_error_code} · ${reasons[text(data.source_error_code)][0]}`);
  if (data.error_type && !classes.includes(text(data.error_type))) lines.push(`원천 오류 유형: ${data.error_type}`);
  for (const [key, mapping] of Object.entries(values)) if (data[key]) lines.push(`${({ dataset: "실패 데이터셋", scope: "수집 범위", status: "저장 결과", recovery_hint: "복구 정책", rate_limit_scope: "호출 한도 종류" } as Record<string, string>)[key]}: ${mapping[text(data[key])]}`);
  if (typeof data.retryable === "boolean") lines.push(`재시도 가능: ${data.retryable ? "예 · 호출 보호 후 정기 실행" : "아니오 · 복구 정책 확인"}`);
  if (typeof data.auto_retry === "boolean") lines.push(`자동 재시도: ${data.auto_retry ? "예 · 같은 실행에서 잠시 뒤 다시 시도" : "아니오 · 필요하면 재시도 버튼으로 다시 실행"}`);
  if (typeof data.successful_data_preserved === "boolean") lines.push(`성공 저장분 보존: ${data.successful_data_preserved ? "예" : "확인 필요"}`);
  if (data.metadata_field) lines.push(`검사 필드: ${data.metadata_field} · 응답 형식: ${data.metadata_type ?? "미제공"}`);
  if (data.traffic_statistics_refreshed === false) lines.push(`소통 5분 통계 재대조: 대기${data.traffic_statistics_deferred_reason ? ` · 원인 ${trafficReasonLabel(data.traffic_statistics_deferred_reason)}` : ""} · 다음 수집이 자동 복구`);
  if (data.traffic_source_committed === false) lines.push(`소통 원천 저장: 되돌림${data.traffic_failed_step ? ` · 단계 ${TRAFFIC_STEP_LABELS[text(data.traffic_failed_step)]}` : ""}${data.traffic_store_failure_reason ? ` · 원인 ${trafficReasonLabel(data.traffic_store_failure_reason)}` : ""} · 마지막 정상 자료 유지`);
  for (const [key, label] of Object.entries(referenceKindLabels)) if (typeof data[key] === "string") lines.push(`${label}: ${data[key]}`);
  for (const [key, label] of Object.entries(numbers)) if (data[key] !== undefined) lines.push(`${label}: ${data[key]}`);
  for(const [code,count] of Object.entries(gridFailureCounts(object(event.failureMetadata).metadataEntries))) lines.push(`격자 원인 · ${GRID_FAILURE_LABELS[code]}: ${count}`);
  return lines.join("\n");
}


const outcomes: Record<string,string> = { success: "자료 수집 완료", partial: "일부 자료 미완료 · 정상 자료 유지", partial_success: "일부 자료 미완료 · 정상 자료 유지", deferred: "다음 수집으로 이월 · 정상 자료 유지", failed: "자료 수집 실패 · 마지막 정상 자료 유지", disabled: "수집 비활성 · 이번 수집 미실행", skipped: "이번 수집 건너뜀", not_ready: "원천 설정 또는 수집 주기로 대기", no_data: "원천 자료 미제공", collected: "자료 수집 완료", collected_with_warnings: "자료 저장 완료 · 후속 처리 경고", cache_refresh_failed: "자료 저장 완료 · 읽기 캐시 갱신 지연", source_unavailable: "원천 응답 지연 · 정상 자료 유지" };
function outcomeNotes(metadata: readonly ObjectValue[]) {
  const notes: string[] = [];
  const notExecuted=metadata.some(item=>item.label==="status"&&["skipped","disabled","not_ready"].includes(text(item.text))||item.label==="skipped"&&item.boolValue===true);
  for (const item of metadata) {
    const key = text(item.label);
    if ((key === "status" || key === "collection_outcome") && Object.hasOwn(outcomes, text(item.text))) {
      notes.push(outcomes[text(item.text)]);
    }
    if (key === "fuel_statistics_published" && item.boolValue === false && !notExecuted) { notes.push("원본 보존 · 유가 통계 게시 대기"); }
    // 이전 통계 세대 정리는 원천 성공과 분리된다. 실패는 경고로, 예산 소진(따라잡는 중)은 안내로만 보인다.
    if (key === "fuel_statistics_cleanup" && item.text === "failed") { notes.push("원본 보존 · 이전 유가 통계 정리 실패 · 다음 수집에서 다시 정리"); }
    if (key === "fuel_statistics_cleanup" && item.text === "budget_exhausted") notes.push("이전 유가 통계 정리 진행 중 · 남은 세대는 다음 수집에서 이어 정리");
    if (key === "field_completeness_status" && item.text === "degraded") { notes.push("원천 필드 채움률 저하 · 자료는 저장됨 · 원천 응답 규격 확인 필요"); }
    if (key === "cache_refresh_failed" && item.boolValue === true) { notes.push("읽기 캐시 갱신 지연 · 저장 자료는 유지"); }
    // 고속도로 소통 5분 통계 재대조 지연(WLH-06). error_code가 격리·제공기관 코드여도 따로 보인다.
    if (key === "traffic_statistics_refreshed" && item.boolValue === false && !notExecuted) { notes.push(TRAFFIC_STATISTICS_DEFERRED_NOTE); }
    if (key === "traffic_statistics_deferred_reason" && trafficReasonLabel(item.text) !== null) notes.push(`재대조 지연 원인: ${trafficReasonLabel(item.text)}`);
    if (key === "traffic_source_committed" && item.boolValue === false) { notes.push("소통 원천 저장 되돌림 · 마지막 정상 자료 유지"); }
    if (key === "traffic_failed_step" && Object.hasOwn(TRAFFIC_STEP_LABELS, text(item.text))) notes.push(`소통 저장 중단 단계: ${TRAFFIC_STEP_LABELS[text(item.text)]}`);
    if (key === "traffic_store_failure_reason" && trafficReasonLabel(item.text) !== null) notes.push(`소통 저장 실패 원인: ${trafficReasonLabel(item.text)}`);
    if (["successful_data_preserved", "previous_data_preserved"].includes(key) && item.boolValue === true) notes.push("정상 저장분 보존");
    if (key === "deferred_reason" && item.text === "collector_busy") notes.push("같은 수집이 이미 진행 중입니다.");
    if (key === "deferred_reason" && item.text === "cooldown_or_disabled") notes.push("수집 주기 또는 원천 활성 상태에 따라 대기합니다.");
    if (key === "skipped" && item.boolValue === true) { notes.push("이번 수집 건너뜀 · 신규 적재 완료를 뜻하지 않음"); }
  }
  // 소통 5분 통계 어긋남·장기 복구 결과(어긋남·복구 실패는 경고, 수집 결과는 바꾸지 않는다).
  return [...new Set([...notes, ...trafficStatisticsNotes(metadata).notes])];
}

const outputCounts: Record<string, string> = {
  isolated_rows: "격리 행",
  received_rows: "수신 행",
  parsed_rows: "파싱 행",
  invalid_rows: "불량 행",
  fuel_statistics_pruned_rows: "정리한 이전 통계 행",
};
const countFormat = new Intl.NumberFormat("ko-KR");

function outputCountNotes(entries: readonly ObjectValue[]) {
  return entries.flatMap(entry => {
    const label = text(entry.label);
    const value = entry.intValue ?? entry.floatValue;
    return Object.hasOwn(outputCounts, label) && typeof value === "number" && Number.isInteger(value) && value > 0
      ? [`${outputCounts[label]} ${countFormat.format(value)}`] : [];
  });
}

export function describeCollectionEvent(event: CollectionEvent) {
  const entries = event.diagnostics ?? [];
  if (event.event_kind === "ExecutionStepFailureEvent" || event.event_kind === "RunFailureEvent") {
    return failureDiagnostic({ message: event.message, stepKey: event.step_key, failureMetadata: { metadataEntries: entries } });
  }
  if (!entries.length) return null;
  return [...outcomeNotes(entries), ...outputCountNotes(entries), ...(entries.some(entry => entry.label === "error_code")
    ? [failureDiagnostic({ stepKey: event.step_key, failureMetadata: { metadataEntries: entries } })] : [])].filter(Boolean).join("\n") || null;
}
