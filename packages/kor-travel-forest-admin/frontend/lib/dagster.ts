import type { OpsScheduleItem } from "@kor-travel/ui/ops";

import { describeCollectionEvent, type CollectionEvent } from "./dagster-failure-diagnostics";
import { query, readOps, type Envelope } from "./ops-console-client";

export type DagsterRun ={ runId: string; status: string; jobName: string; startTime: number | null; endTime: number | null; tags?: { key: string; value: string }[]; jobKey?: string; maxRuntimeMs?: number | null; collectionOutcome?: "partial" | "deferred" | null; fieldCompleteness?: "degraded" | null };
export type DagsterSchedule = { name: string; cronSchedule: string; pipelineName: string; scheduleState: { status: string } };
export type DagsterOverview = { runs: DagsterRun[]; activeRuns?: DagsterRun[]; activeLimitReached?: boolean; schedules: DagsterSchedule[]; checkedAt?: string; warning?: string };
export const JOB_LABELS: Record<string, string> = { realtime_collection_job: "실시간 수집 (고속도로)", fuel_collection_job: "주유소·유가", rail_reference_collection_job: "철도·도시철도 기준정보", maritime_reference_collection_job: "여객항구 기준정보", ferry_timetable_collection_job: "여객선 10일 시간표", bus_reference_collection_job: "고속·시외버스 터미널" };
export function statusLabel(value: string): string {
  const key = value.toLowerCase();
  if (key.startsWith("shared_job_")) return `공동 작업 ${statusLabel(key.slice(11))}`;
  if (key === "throttled") return "호출 보호 대기";
  return ({ success: "성공", failure: "실패", failed: "실패", partial: "일부 실패", partial_success: "일부 실패", started: "진행 중", starting: "시작 중", running: "진행 중", queued: "대기 중", disabled: "비활성", stopped: "중지", canceled: "취소", canceling: "취소 중", skipped: "실행 건너뜀", not_collected: "수집 이력 없음", on_demand: "요청 시 조회", unconnected: "미연결" } as Record<string, string>)[key] ?? "상태 확인 필요";
}
JOB_LABELS.general_rail_timetable_collection_job = "일반철도 예정 시간표";
JOB_LABELS.kric_timetable_collection_job = "도시철도 예정 시간표";
JOB_LABELS.place_location_collection_job = "시설 좌표 보강 (VWorld)";
JOB_LABELS.kakao_place_location_collection_job = "시설 좌표 보강 (Kakao)";
JOB_LABELS.rest_area_reference_collection_job = "휴게소 기준정보";
JOB_LABELS.rest_area_fuel_price_collection_job = "휴게소 유가";
JOB_LABELS.rest_area_food_collection_job = "휴게소 먹거리";
JOB_LABELS.vadahub_reference_collection_job = "배편 항로·시설 기준자료";
JOB_LABELS.recreation_forest_collection_job = "자연휴양림";
JOB_LABELS.mountain_course_collection_job = "숲길 코스";
JOB_LABELS.trail_point_collection_job = "숲길 지점";
JOB_LABELS.highway_collection_job = "고속도로 소통·돌발 (옛 작업)";
export function jobBudgetSeconds(job: string) { return ["ferry_timetable_collection_job", "kric_timetable_collection_job"].includes(job) ? 4 * 3600 : job === "fuel_collection_job" ? 2 * 3600 + 600 : job.includes("reference") ? 3600 : 600; }
export function scheduleDescription(cron: string) {
  const [minute, hour, day, month, weekday] = cron.split(" ");
  if (day !== "*" || month !== "*" || weekday !== "*") return "개별 실행 규칙 (상세 확인)";
  if (minute?.startsWith("*/") && hour === "*") return `${minute.slice(2)}분마다`;
  if (/^\d+$/.test(minute ?? "") && hour?.startsWith("*/")) return `${hour.slice(2)}시간마다 ${minute}분`;
  if (/^\d+$/.test(minute ?? "") && /^\d+(,\d+)*$/.test(hour ?? "")) return `매일 ${hour.split(",").map((value) => `${value.padStart(2, "0")}:${minute.padStart(2, "0")}`).join(" · ")}`;
  return "개별 실행 규칙 (상세 확인)";
}
export function runStalled(run: DagsterRun, now = Date.now()) {
  const legacyBudget = Number(run.tags?.find(tag => tag.key === "dagster/max_runtime")?.value);
  const budget = run.maxRuntimeMs ?? ((legacyBudget || jobBudgetSeconds(run.jobName)) * 1000);
  return run.status === "STARTED" && run.startTime != null && now - run.startTime * 1000 >= budget;
}

type ConsoleRun = {
  run_id: string; job_key: string; status: string; started_at: string | null; ended_at: string | null;
  max_runtime_ms: number | null; collection_outcome: DagsterRun["collectionOutcome"];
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
    collectionOutcome: row.collection_outcome, fieldCompleteness: row.field_completeness,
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
