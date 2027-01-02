import type { OpsScheduleItem } from "@kor-travel/ui/ops";

import { describeCollectionEvent, type CollectionEvent } from "./dagster-failure-diagnostics";
import { query, readOps, type Envelope } from "./ops-console-client";

export type DagsterRun ={ runId: string; status: string; jobName: string; startTime: number | null; endTime: number | null; tags?: { key: string; value: string }[]; jobKey?: string; maxRuntimeMs?: number | null; fieldCompleteness?: "degraded" | null };
export type DagsterSchedule = { name: string; cronSchedule: string; pipelineName: string; scheduleState: { status: string } };
export type DagsterOverview = { runs: DagsterRun[]; activeRuns?: DagsterRun[]; activeLimitReached?: boolean; schedules: DagsterSchedule[]; checkedAt?: string; warning?: string };
export const JOB_LABELS: Record<string, string> = {
  recreation_forest_collection_job: "자연휴양림",
  mountain_course_collection_job: "숲길 코스",
  trail_point_collection_job: "숲길 지점",
  arboretum_collection_job: "수목원·휴양림 위치도",
  forest_welfare_collection_job: "산림복지시설",
  visitor_center_collection_job: "국립공원 탐방안내소",
  shelter_collection_job: "국립공원 대피소",
  campground_collection_job: "국립공원 야영장",
  restroom_collection_job: "국립공원 화장실",
  geosite_collection_job: "지질명소",
  park_trail_collection_job: "국립공원 탐방로",
  protected_area_collection_job: "국립공원·보호지역 경계",
  mountain_trail_collection_job: "등산로",
  dulle_trail_collection_job: "지리산 둘레길",
  landslide_forecast_collection_job: "산사태 예보",
  trail_control_collection_job: "국립공원 탐방로 통제 이력·공지",
  visit_course_collection_job: "국립공원 탐방코스",
  trail_section_collection_job: "국립공원 탐방로 구간",
  camp_shelter_collection_job: "국립공원 야영장·대피소 현황",
  visitor_office_collection_job: "국립공원 탐방안내소 현황",
  park_overview_collection_job: "국립공원 개요",
  reservation_unit_collection_job: "국립공원 예약시설",
  scenic_resource_collection_job: "국립공원 경관자원",
  viewpoint_collection_job: "국립공원 조망점",
  recreation_detail_collection_job: "국립자연휴양림 시설·예약 정책",
  arboretum_detail_collection_job: "수목원 관람정보",
  healing_forest_collection_job: "치유의숲",
  barrier_free_trail_collection_job: "무장애나눔길",
  garden_collection_job: "정원",
  kid_forest_collection_job: "유아숲체험원",
  renowned_forest_collection_job: "국유림 명품숲",
  ecotour_place_collection_job: "생태관광지",
  top_mountain_collection_job: "100대 명산 소개",
  trail_grade_collection_job: "국가숲길 이용등급",
  mountain_info_collection_job: "산 정보",
  dulle_section_collection_job: "둘레길 구간 소개",
  trail_facility_collection_job: "숲길 편의·안내시설",
  mountain_peak_collection_job: "100대 명산 봉우리",
};
export function statusLabel(value: string): string {
  const key = value.toLowerCase();
  if (key.startsWith("shared_job_")) return `공동 작업 ${statusLabel(key.slice(11))}`;
  if (key === "throttled") return "호출 보호 대기";
  return ({ success: "성공", failure: "실패", failed: "실패", partial: "일부 실패", partial_success: "일부 실패", started: "진행 중", starting: "시작 중", running: "진행 중", queued: "대기 중", disabled: "비활성", stopped: "중지", canceled: "취소", canceling: "취소 중", skipped: "실행 건너뜀", not_collected: "수집 이력 없음", on_demand: "요청 시 조회", unconnected: "미연결" } as Record<string, string>)[key] ?? "상태 확인 필요";
}
/** 상한 태그가 없는 실행의 정체 기준. */
const DEFAULT_RUN_BUDGET_SECONDS = 3600;
/** Dagster는 식이 여러 개인 일정을 JSON 배열 글자로 준다. 달마다 주기가 다른 일정이다. */
function cronList(cron: string): string[] {
  if (!cron.startsWith("[")) return [cron];
  try {
    const parsed: unknown = JSON.parse(cron);
    return Array.isArray(parsed) && parsed.every(item => typeof item === "string") ? parsed : [cron];
  } catch {
    return [cron];
  }
}
export function scheduleDescription(cron: string): string {
  const crons = cronList(cron);
  if (crons.length > 1) {
    const parts = crons.map(item => {
      const fields = item.split(" ");
      const months = fields[3] ?? "";
      if (fields.length !== 5 || !/^\d+(-\d+)?(,\d+(-\d+)?)*$/.test(months)) return null;
      return `${months.replaceAll("-", "~").replaceAll(",", "·")}월 ${scheduleDescription([...fields.slice(0, 3), "*", fields[4]].join(" "))}`;
    });
    return parts.includes(null) ? "개별 실행 규칙 (상세 확인)" : parts.join(", ");
  }
  const [minute, hour, day, month, weekday] = (crons[0] ?? "").split(" ");
  if (day !== "*" || month !== "*" || weekday !== "*") return "개별 실행 규칙 (상세 확인)";
  if (minute?.startsWith("*/") && hour === "*") return `${minute.slice(2)}분마다`;
  if (/^\d+$/.test(minute ?? "") && hour === "*") return `매시 ${minute}분`;
  if (/^\d+$/.test(minute ?? "") && hour?.startsWith("*/")) return `${hour.slice(2)}시간마다 ${minute}분`;
  if (/^\d+$/.test(minute ?? "") && /^\d+(,\d+)*$/.test(hour ?? "")) return `매일 ${hour.split(",").map((value) => `${value.padStart(2, "0")}:${minute.padStart(2, "0")}`).join(" · ")}`;
  return "개별 실행 규칙 (상세 확인)";
}
export function runStalled(run: DagsterRun, now = Date.now()) {
  const legacyBudget = Number(run.tags?.find(tag => tag.key === "dagster/max_runtime")?.value);
  const budget = run.maxRuntimeMs ?? ((legacyBudget || DEFAULT_RUN_BUDGET_SECONDS) * 1000);
  return run.status === "STARTED" && run.startTime != null && now - run.startTime * 1000 >= budget;
}

type ConsoleRun = {
  run_id: string; job_key: string; status: string; started_at: string | null; ended_at: string | null;
  max_runtime_ms: number | null;
  field_completeness: DagsterRun["fieldCompleteness"];
};
export type ConsoleDiagnostics = {
  recent_runs: ConsoleRun[];
  active_runs: ConsoleRun[];
  active_limit_reached: boolean;
  schedules: (Pick<OpsScheduleItem, "name" | "job_key" | "cron"> & { status: string; code_location?: string | null; next_tick_at?: string | null; flags?: { overdue?: boolean } })[];
};
const seconds = (at: string | null) => at && Number.isFinite(Date.parse(at)) ? Date.parse(at) / 1000 : null;
const jobName = (jobKey: string) => jobKey.slice(jobKey.indexOf(":") + 1);

function asRun(row: ConsoleRun): DagsterRun {
  return {
    runId: row.run_id, jobKey: row.job_key, jobName: jobName(row.job_key), status: row.status,
    startTime: seconds(row.started_at), endTime: seconds(row.ended_at), maxRuntimeMs: row.max_runtime_ms,
    fieldCompleteness: row.field_completeness,
  };
}

export function activeRunCounts(runs?: readonly { status: string }[], limitReached?: boolean) {
  if (!runs || limitReached !== false) return { running: null, queued: null };
  return {
    running: runs.filter(run => run.status === "STARTED").length,
    queued: runs.filter(run => run.status === "QUEUED").length,
  };
}

export async function getDagsterOverview(signal?: AbortSignal): Promise<DagsterOverview> {
  signal?.throwIfAborted();
  const { data, meta } = await readOps<ConsoleDiagnostics>("dagster/diagnostics", signal);
  signal?.throwIfAborted();
  if (!Array.isArray(data?.recent_runs) || !Array.isArray(data.active_runs) || !Array.isArray(data.schedules)) {
    throw new Error("Dagster 작업 목록을 확인하지 못했습니다.");
  }
  return {
    runs: data.recent_runs.map(asRun), activeRuns: data.active_runs.map(asRun),
    activeLimitReached: data.active_limit_reached,
    checkedAt: meta.generated_at ?? undefined,
    schedules: data.schedules.map(row => ({
      name: row.name, pipelineName: row.job_key ? jobName(row.job_key) : row.name,
      cronSchedule: row.cron ?? "", scheduleState: { status: row.status },
    })),
    warning: data.active_limit_reached ? "진행 중 실행이 조회 상한 1000건에 도달했습니다. 전체 목록은 Dagster에서 확인하세요." : undefined,
  };
}

export type DagsterRunFailureDetail = { message: string | null; complete: boolean };

export async function getRunFailure(runId: string, signal?: AbortSignal): Promise<DagsterRunFailureDetail> {
  signal?.throwIfAborted();
  const deadline = performance.now() + 15_000;
  const timeout = AbortSignal.timeout(15_000);
  const bounded = signal ? AbortSignal.any([signal, timeout]) : timeout;
  const checked = () => {
    bounded.throwIfAborted();
    if (performance.now() >= deadline) throw new Error("실패 원인 조회 시간이 초과됐습니다.");
  };
  let cursor: string | null = null;
  const seen = new Set<string>();
  let step: string | null = null;
  let run: string | null = null;
  for (let page = 0; page < 20; page++) {
    checked();
    const response: Envelope<{ items: CollectionEvent[] }> = await readOps(
      `dagster/runs/${encodeURIComponent(runId)}/events${query({ cursor, errors_only: true, page_size: 200 })}`, bounded);
    checked();
    const { data, meta } = response;
    if (!Array.isArray(data?.items) || !meta.page) throw new Error("실행 로그를 읽지 못했습니다.");
    for (const event of data.items) {
      if (event.event_kind === "ExecutionStepFailureEvent") step = describeCollectionEvent(event);
      if (event.event_kind === "RunFailureEvent") run = describeCollectionEvent(event);
    }
    const next: string | null | undefined = meta.page.next_cursor;
    if (run || !next) return { message: step ?? run, complete: true };
    if (seen.has(next)) throw new Error("실행 로그의 다음 페이지를 확인하지 못했습니다.");
    seen.add(next);
    cursor = next;
  }
  return { message: step, complete: false };
}
