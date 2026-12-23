import { afterEach, expect, test, vi } from "vitest";
import { getDagsterOverview, getRunFailure, runStalled, scheduleDescription, statusLabel } from "./dagster";

afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

test("서버의 정제 단계 진단은 일반 RunFailure에 덮이지 않는다", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(detailPage([
    { event_kind: "ExecutionStepFailureEvent", message: "safe", diagnostics: [
      { label: "error_code", text: "SOURCE_SCHEMA_DRIFT" }, { label: "stage", text: "provider_parse" },
    ] },
    { event_kind: "RunFailureEvent", message: "general" },
  ])));
  const result = await getRunFailure(runId);
  expect(result).toMatchObject({ complete: true });
  expect(result.message).toContain("SOURCE_SCHEMA_DRIFT");
  expect(result.message).toContain("제공기관 응답 해석");
});

test("job 실행 상한 태그가 오래 걸리는 정상 작업의 오탐을 막는다", () => {
  const run = { runId: "run", jobName: "trail_point_collection_job", status: "STARTED", startTime: 0, endTime: null,
    tags: [{ key: "dagster/max_runtime", value: "14400" }] };
  expect(runStalled(run, 3600_000)).toBe(false);
  expect(runStalled(run, 14400_000)).toBe(true);
});

test("선택한 실행에서 서버 cursor로 다음 오류 쪽을 읽는다", async () => {
  const fetch = vi.fn().mockResolvedValueOnce(detailPage([], "next")).mockResolvedValueOnce(
    detailPage([{ event_kind: "RunFailureEvent", message: "REQUEST_TIMEOUT" }]),
  );
  vi.stubGlobal("fetch", fetch);
  expect((await getRunFailure(runId)).message).toContain("REQUEST_TIMEOUT");
  expect(fetch.mock.calls[1][0]).toBe(`/api/ops/dagster/runs/${runId}/events?cursor=next&errors_only=true&page_size=200`);
});

test("수집 전 보호 대기는 성공이나 장애로 표시하지 않는다", () => {
  expect(statusLabel("throttled")).toBe("호출 보호 대기");
  expect(statusLabel("not_collected")).toBe("수집 이력 없음");
});

const runId = "00000000-0000-4000-8000-000000000001";

function detailPage(items: object[] = [], next: string | null = null) {
  return Response.json({ data: { items }, meta: { page: { page_size: 200, next_cursor: next } } });
}

test("홈 개요는 BFF의 별도 진행 중 목록·실행 예산을 쓴다", async () => {
  const active = { run_id: runId, job_key: "forest:trail_point_collection_job", status: "STARTED",
    started_at: new Date(Date.now() - 5 * 3600_000).toISOString(), ended_at: null, max_runtime_ms: 4 * 3600_000 };
  const fetch = vi.fn().mockResolvedValue(Response.json({
    data: { recent_runs: [], active_runs: [active], schedules: [] }, meta: {},
  }));
  vi.stubGlobal("fetch", fetch);
  const result = await getDagsterOverview();
  expect(result.runs).toEqual([]);
  expect(result.activeRuns?.[0]).toMatchObject({ runId, jobKey: active.job_key, jobName: "trail_point_collection_job" });
  expect(runStalled(result.activeRuns![0])).toBe(true);
  expect(fetch).toHaveBeenCalledExactlyOnceWith("/api/ops/dagster/diagnostics", { cache: "no-store", signal: undefined });
});

test("개요에서 누락된 진행 중 목록이나 스케줄을 0건으로 바꾸지 않는다", async () => {
  for (const data of [{ recent_runs: [], schedules: [] }, { recent_runs: [], active_runs: [] }]) {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(Response.json({ data, meta: {} })));
    await expect(getDagsterOverview()).rejects.toThrow("작업 목록");
  }
});

test("미조회와 조회 완료 뒤 이벤트 없음은 다르다", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => detailPage()));
  expect(await getRunFailure(runId)).toEqual({ message: null, complete: true });
});

test("상세 오류를 빈 성공으로 감추지 않는다", async () => {
  for (const response of [new Response("unavailable", { status: 503 }), Response.json({ errors: [{ message: "error" }] }),
    Response.json({ data: { runsOrError: { __typename: "PythonError" } } }), Response.json({ data: { runsOrError: { __typename: "Runs", results: [] } } }),
    Response.json({ data: { runsOrError: { __typename: "Runs", results: [{ eventConnection: { events: null } }] } } })]) {
    vi.stubGlobal("fetch", vi.fn(async () => response));
    await expect(getRunFailure(runId)).rejects.toThrow();
  }
});

test("20page까지만 읽고 마지막 요약을 incomplete로 표시한다", async () => {
  let page = 0;
  const fetch = vi.fn(async () => detailPage([{ event_kind: "ExecutionStepFailureEvent",
    message: ++page === 20 ? "PROVIDER_AUTH" : "REQUEST_TIMEOUT" }], "page-" + page));
  vi.stubGlobal("fetch", fetch);
  const result = await getRunFailure(runId);
  expect(result.complete).toBe(false);
  expect(result.message).toContain("PROVIDER_AUTH");
  expect(fetch).toHaveBeenCalledTimes(20);
});

test("같은 다음 cursor가 반복되면 완료로 표시하지 않는다", async () => {
  const fetch = vi.fn(async () => detailPage([], "repeat"));
  vi.stubGlobal("fetch", fetch);
  await expect(getRunFailure(runId)).rejects.toThrow("다음 페이지");
  expect(fetch).toHaveBeenCalledTimes(2);
});

test("전체15초는 마지막 응답 뒤에도 검사하며 예산을 늘리지 않는다", async () => {
  let now = 0;
  vi.spyOn(performance, "now").mockImplementation(() => now);
  const fetch = vi.fn(async () => { now += 8_000; return detailPage([], String(now)); });
  vi.stubGlobal("fetch", fetch);
  await expect(getRunFailure(runId)).rejects.toThrow("시간이 초과");
  expect(fetch).toHaveBeenCalledTimes(2);
});

test("최종page가15초에 도착해도 완료 응답으로 채택하지 않는다", async () => {
  let now = 0;
  vi.spyOn(performance, "now").mockImplementation(() => now);
  vi.stubGlobal("fetch", vi.fn(async () => { now = 15_000; return detailPage(); }));
  await expect(getRunFailure(runId)).rejects.toThrow("시간이 초과");
});

test("이미 취소된 overview와 상세는 요청을 만들지 않는다", async () => {
  const controller = new AbortController(); controller.abort();
  vi.stubGlobal("fetch", vi.fn());
  await expect(getDagsterOverview(controller.signal)).rejects.toThrow();
  await expect(getRunFailure(runId, controller.signal)).rejects.toThrow();
  expect(fetch).not.toHaveBeenCalled();
});

test("상세 대기 중 취소는 다음page 조회를 막는다", async () => {
  const controller = new AbortController();
  const fetch = vi.fn(async (_url: string, init: RequestInit) => {
    expect(init.signal?.aborted).toBe(false); controller.abort(); expect(init.signal?.aborted).toBe(true);
    return detailPage([], "next");
  });
  vi.stubGlobal("fetch", fetch);
  await expect(getRunFailure(runId, controller.signal)).rejects.toThrow();
  expect(fetch).toHaveBeenCalledTimes(1);
});

test("달마다 주기가 다른 일정을 달과 함께 적는다", () => {
  expect(scheduleDescription('["20 * * 5-10 *", "20 1,5 * 1-4,11,12 *"]')).toBe("5~10월 매시 20분, 1~4·11·12월 매일 01:20 · 05:20");
  expect(scheduleDescription("20 1,5 * * *")).toBe("매일 01:20 · 05:20");
  expect(scheduleDescription('["20 * * 5-10 *", "이상한 값"]')).toBe("개별 실행 규칙 (상세 확인)");
  expect(scheduleDescription("[깨진 값")).toBe("개별 실행 규칙 (상세 확인)");
});
