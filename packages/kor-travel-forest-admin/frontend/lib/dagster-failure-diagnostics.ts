/**
 * 수집 실행 이벤트를 화면 문장으로 바꾼다. 서버(`ops_collection_diagnostics.py`)가 고정 코드와 숫자만 골라 주고,
 * 여기서도 아는 코드와 숫자만 문장으로 만든다. 예외 원문·URL·SQL·키는 옮기지 않는다.
 */
type Entry = Record<string, unknown>;
export type CollectionEvent = {
  event_kind?: string | null;
  message: string;
  step_key?: string | null;
  diagnostics?: Record<string, string | number | boolean>[];
};
const text = (value: unknown) => typeof value === "string" ? value : "";

export const REASONS: Record<string, [reason: string, action: string]> = {
  FIELD_COMPLETENESS_BLOCKED: ["채워져 있던 원천 필드가 비어 들어와 이번 배치를 저장하지 않았습니다(차단 설정이 켜져 있습니다).", "직전 성공 자료는 그대로입니다. 원천 응답 규격(필드 이름)과 provider 라이브러리를 확인하세요."],
  FIELD_COMPLETENESS_DEGRADED: ["수집은 성공했지만 채워져 있던 원천 필드가 비어 들어왔습니다(필드 채움률 저하).", "원천 응답 규격(필드 이름 변경)과 provider 라이브러리를 확인하세요. 자료는 저장했습니다."],
  SOURCE_SCHEMA_DRIFT: ["원천 응답의 형식이 바뀌어 읽지 못했습니다.", "원천 응답 규격과 provider 라이브러리를 고친 뒤 다시 실행하세요. 마지막 정상 자료는 그대로입니다."],
  SOURCE_FEATURE_SHRINK_REFUSED: ["원천이 준 건수가 저장된 건수보다 크게 줄어 이번 결과를 저장하지 않았습니다.", "원천의 실제 감소인지 확인하세요. 마지막 정상 자료는 그대로입니다."],
  SOURCE_FEATURE_CHANGE_REFUSED: ["원천 번호가 다른 장소를 가리키거나 위치 값이 비어 이번 결과를 저장하지 않았습니다.", "원천이 번호를 다시 매겼는지, 좌표 열이 바뀌었는지 확인하세요. 마지막 정상 자료는 그대로입니다."],
  SOURCE_FEATURE_EMPTY: ["원천이 저장할 자료를 하나도 주지 않았습니다.", "원천에서 자료가 보이는지 확인하세요. 마지막 정상 자료는 그대로입니다."],
  PROVIDER_AUTH: ["제공기관 인증 또는 접근 권한이 거절됐습니다.", "서비스 활용신청과 키를 확인하세요. 즉시 반복 호출하지 않습니다."],
  PROVIDER_RATE_LIMIT: ["제공기관 호출 한도에 도달했습니다.", "초당 한도는 잠시 뒤, 일일 한도는 초기화 뒤에 다시 실행하세요. 정규 일정과 재실행 센서가 켜져 있으면 몇 시간 뒤 자동으로 다시 실행합니다."],
  PROVIDER_PAGE_MISMATCH: ["받는 도중 제공기관의 자료가 새로 만들어져 한 시점의 자료를 모으지 못했습니다.", "다시 실행하세요. 다른 시점의 쪽을 섞지 않도록 처음부터 받습니다."],
  PROVIDER_UNAVAILABLE: ["제공기관 서버가 응답하지 않거나 오류를 돌려줬습니다.", "제공기관 상태를 확인하고 다시 실행하세요. 여러 쪽을 받는 수집은 받은 쪽부터 이어 합니다."],
  REQUEST_TIMEOUT: ["제공기관 요청이 제한 시간 안에 끝나지 않았습니다.", "다시 실행하세요. 여러 쪽을 받는 수집은 받은 쪽부터 이어 합니다."],
  DATABASE_RETRYABLE: ["DB 잠금 경합 또는 저장 시간 초과가 발생했습니다.", "DB 대기를 확인하고 다시 실행하세요. 마지막 정상 자료는 그대로입니다."],
  RUN_DEADLINE_EXCEEDED: ["실행 시간 상한 안에 끝나지 않았습니다.", "제공기관 응답이 느린지 확인하고 다시 실행하세요. 여러 쪽을 받는 수집은 받은 쪽부터 이어 합니다."],
  RUN_WORKER_LOST: ["실행 작업자가 결과를 남기지 못하고 사라졌습니다. 작업자 재시작·강제 종료·배포 중단에서 생깁니다.", "마지막 정상 자료는 그대로입니다. 실행 기록은 회수 sensor가 정리하며, 다시 실행하면 됩니다."],
  UNKNOWN_FAILURE: ["등록되지 않은 실행 오류입니다. 원문은 보안상 이 화면에 전달하지 않습니다.", "실행 ID로 Dagster 원본을 확인하세요. 확인 전 무제한 재시도하지 않습니다."],
};
const STAGES: Record<string, string> = { provider_parse: "제공기관 응답 해석" };
const STEPS: Record<string, string> = {
  collect_recreation_forest: "자연휴양림 수집", collect_mountain_course: "숲길 코스 수집", collect_trail_point: "숲길 지점 수집",
  collect_arboretum: "수목원·휴양림 위치도 수집", collect_forest_welfare: "산림복지시설 수집", collect_visitor_center: "국립공원 탐방안내소 수집",
  collect_shelter: "국립공원 대피소 수집", collect_campground: "국립공원 야영장 수집", collect_restroom: "국립공원 화장실 수집",
  collect_geosite: "지질명소 수집", collect_park_trail: "국립공원 탐방로 수집", collect_protected_area: "국립공원·보호지역 경계 수집",
  collect_mountain_trail: "등산로 수집", collect_dulle_trail: "지리산 둘레길 수집", collect_landslide_forecast: "산사태 예보 수집",
  collect_trail_control: "국립공원 탐방로 통제 이력·공지 수집", collect_visit_course: "국립공원 탐방코스 수집", collect_trail_section: "국립공원 탐방로 구간 수집",
  collect_camp_shelter: "국립공원 야영장·대피소 현황 수집", collect_visitor_office: "국립공원 탐방안내소 현황 수집", collect_park_overview: "국립공원 개요 수집",
  collect_reservation_unit: "국립공원 예약시설 수집", collect_scenic_resource: "국립공원 경관자원 수집", collect_viewpoint: "국립공원 조망점 수집",
  collect_recreation_detail: "국립자연휴양림 시설·예약 정책 수집", collect_arboretum_detail: "수목원 관람정보 수집", collect_healing_forest: "치유의숲 수집",
  collect_barrier_free_trail: "무장애나눔길 수집", collect_garden: "정원 수집", collect_kid_forest: "유아숲체험원 수집", collect_renowned_forest: "국유림 명품숲 수집",
  collect_ecotour_place: "생태관광지 수집", collect_top_mountain: "100대 명산 소개 수집", collect_trail_grade: "국가숲길 이용등급 수집",
  collect_mountain_info: "산 정보 수집", collect_dulle_section: "둘레길 구간 소개 수집", collect_trail_facility: "숲길 편의·안내시설 수집",
  collect_mountain_peak: "100대 명산 봉우리 수집",
};
const COUNTS: Record<string, string> = { received: "수신", stored: "저장", added: "추가", changed: "변경", retired: "사라짐" };
const countFormat = new Intl.NumberFormat("ko-KR");

function known(entries: readonly Entry[], label: string, values: Record<string, unknown>) {
  const value = text(entries.find(entry => entry.label === label)?.text);
  return Object.hasOwn(values, value) ? value : undefined;
}

function counts(entries: readonly Entry[]) {
  return entries.flatMap(entry => {
    const label = text(entry.label);
    const value = entry.intValue ?? entry.floatValue;
    return Object.hasOwn(COUNTS, label) && typeof value === "number" && Number.isInteger(value) && value >= 0
      ? [`${COUNTS[label]} ${countFormat.format(value)}`] : [];
  });
}

function codeFor(message: string) {
  const written = Object.keys(REASONS).find(code => message.includes(code));
  if (written) return written;
  // Dagster run monitoring·외부 실패 표시: 작업자가 결과 없이 사라진 실행(op 예외가 아니다).
  if (/Detected run worker status|marked as failed from outside the execution context/.test(message)) return "RUN_WORKER_LOST";
  if (/ShrunkSourceFeatureSetError/.test(message)) return "SOURCE_FEATURE_SHRINK_REFUSED";
  if (/ChangedSourceFeatureSetError/.test(message)) return "SOURCE_FEATURE_CHANGE_REFUSED";
  if (/RunDeadlineExceeded/.test(message)) return "RUN_DEADLINE_EXCEEDED";
  if (/quota|rate.?limit|\b429\b/i.test(message)) return "PROVIDER_RATE_LIMIT";
  if (/AuthError|인증.*거절|등록되지 않은 서비스키/.test(message)) return "PROVIDER_AUTH";
  if (/deadlock detected|LockNotAvailable|lock timeout|statement timeout/.test(message)) return "DATABASE_RETRYABLE";
  if (/Timeout|timed out|시간.*초과/.test(message)) return "REQUEST_TIMEOUT";
  if (/\b50[0-4]\b|ServerError|ConnectError/.test(message)) return "PROVIDER_UNAVAILABLE";
  return "UNKNOWN_FAILURE";
}

function diagnosis(event: CollectionEvent, entries: readonly Entry[]) {
  const code = known(entries, "error_code", REASONS) ?? codeFor(event.message.slice(0, 8192));
  const stage = known(entries, "stage", STAGES);
  const step = text(event.step_key);
  const [reason, action] = REASONS[code];
  return [`오류 코드: ${code}`, `실패 단계: ${stage ? STAGES[stage] : Object.hasOwn(STEPS, step) ? STEPS[step] : "작업 실행"}`,
    `원인: ${reason}`, `대응: ${action}`];
}

export function describeCollectionEvent(event: CollectionEvent) {
  const entries = event.diagnostics ?? [];
  if (event.event_kind === "ExecutionStepFailureEvent" || event.event_kind === "RunFailureEvent") {
    return diagnosis(event, entries).join("\n");
  }
  const lines = known(entries, "status", { success: true }) ? ["자료 수집 완료"] : [];
  const numbers = counts(entries);
  if (numbers.length) lines.push(numbers.join(" · "));
  if (known(entries, "error_code", REASONS)) lines.push(...diagnosis(event, entries));
  return lines.join("\n") || null;
}
