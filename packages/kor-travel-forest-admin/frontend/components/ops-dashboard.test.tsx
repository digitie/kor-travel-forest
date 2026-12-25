// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import { Overview } from "./ops-dashboard";

const at = "2026-12-13T07:00:00+09:00";
function response(data: object, meta = {}) {
  return Response.json({ data, meta: { generated_at: at, request_id: "snapshot", duration_ms: 1, ...meta } });
}
function setup(...responses: Response[]) {
  const fetchMock = vi.fn();
  for (const item of responses) fetchMock.mockResolvedValueOnce(item);
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test("개요 권한만 있으면 세부 원천을 요청하지 않고 내 동작과 응답 시각을 표시한다", async () => {
  const calls = setup(response({
    provided: ["recent_actions", "open_signatures", "stale_datasets"], open_signatures: 7, stale_datasets: 1,
    recent_actions: [{ action_id: "own", action: "run.cancel", target_id: "r1", actor: "admin", result: "accepted", at }],
  }));
  render(<Overview capabilities={["overview"]} />);
  expect((await screen.findByRole("link", { name: "실행 취소" })).getAttribute("href")).toBe("/ops?view=action&id=own");
  expect(screen.getByText("주기 조회")).toBeTruthy();
  expect(screen.getByText("12-13 07:00")).toBeTruthy();
  expect(screen.queryByRole("searchbox")).toBeNull();
  expect(screen.queryByText(/미해결 원인|신선도 위반|24시간 실패|대기열|데몬/)).toBeNull();
  expect(calls.mock.calls.map(([url]) => url)).toEqual(["/api/ops/overview"]);
});

test("상한 도달 시 전체 실행 수를 추정하지 않고 표본에서만 검색한다", async () => {
  const run = { job_key: "forest:trail", run_id: "r1", status: "STARTED", started_at: at };
  setup(response({ provided: [] }), response({
    active_limit_reached: true, active_runs: [run, { ...run, run_id: "r2", status: "QUEUED" }], schedules: [],
  }));
  render(<Overview capabilities={["overview", "dagster"]} />);
  await screen.findByRole("table", { name: /조회 표본/ });
  expect(screen.getAllByText(/조회 상한 도달/)).toHaveLength(2);
  const search = screen.getByRole("searchbox");
  fireEvent.change(search, { target: { value: "R2" } });
  fireEvent.submit(screen.getByRole("search"));
  const table = within(screen.getByRole("table", { name: /검색 결과 1건/ }));
  expect(table.queryByText("run r1")).toBeNull();
  expect(table.getByRole("link").getAttribute("href")).toBe("/ops?view=run&id=r2");
});

test("미해결 원인과 24시간 표본을 구분하고 실패 메시지 원문은 전달하지 않는다", async () => {
  setup(response({ provided: ["open_signatures"], open_signatures: 6 }), response({ items: [{
    signature: "s1", job_keys: ["job1"], state: "acked", count_24h: 8, last_seen_at: at, reason: "TIMEOUT",
    sample_message: "raw-message-marker",
  }] }, { page: { page_size: 25, next_cursor: "more" } }));
  render(<Overview capabilities={["overview", "failures"]} />);
  await screen.findByText("24시간 8회");
  expect(screen.getByText("전체 발생 건수 확인 불가")).toBeTruthy();
  expect(screen.getByText("미해결 원인(음소거 제외·수동 취소 포함) 6")).toBeTruthy();
  expect(screen.getByRole("link", { name: "job1 · TIMEOUT" }).getAttribute("href")).toBe("/ops?view=failure&id=s1");
  expect(screen.queryByText(/raw-message-marker/)).toBeNull();
});

test("Dagster 장애에도 독립 조회의 실제 0건과 자료 지연은 유지한다", async () => {
  setup(response({ provided: ["stale_datasets", "stalled_runs"], stale_datasets: 1, stalled_runs: null }, {
    sources: [{ name: "dagster", status: "unavailable", checked_at: at }],
  }), Response.json({ code: "UPSTREAM", request_id: "req-diagnostics-1" }, { status: 503 }),
  response({ items: [] }, { page: { page_size: 25, next_cursor: null } }),
  response({ items: [{ label: "숲길 코스", dataset_key: "krmount_courses", state: "stale", actual: { last_success_at: at } }] }));
  render(<Overview capabilities={["overview", "dagster", "datasets", "failures"]} />);
  await screen.findByText("req-diagnostics-1");
  expect(screen.getByText(/^Dagster 진단/).textContent).toContain("조회 실패 (UPSTREAM)");
  expect(screen.getByText(/숲길 코스 · 자료 지연/).textContent).toContain("마지막 수집 성공");
  expect(screen.getByText("정체 의심 확인 불가")).toBeTruthy();
  expect(screen.getByRole("link", { name: /24시간 실패/ }).textContent).toContain("0수동 취소 제외");
  expect(screen.getByRole("link", { name: /신선도 위반/ }).textContent).toContain("1자료 지연·수집 실패 합계");
  expect(screen.getAllByText("해당 항목이 없습니다.")).toHaveLength(1);
});

test.each([null, "2026-12-13T08:00:00+09:00"])("다음 실행 시각 %s에서 지연 판정 불가와 실제 0건을 구분한다", async next => {
  setup(response({ provided: [] }), response({
    active_runs: [], active_limit_reached: false,
    schedules: [{ name: "hourly", status: "RUNNING", next_tick_at: next, flags: { overdue: false } }],
  }));
  render(<Overview capabilities={["overview", "dagster"]} />);
  const card = await screen.findByRole("link", { name: /지연된 스케줄/ });
  expect(card.textContent).toContain(next ? "0" : "확인 불가");
});

test("개요 조회 장애 시 독립적인 데이터셋 공지를 유지하고 합계는 확인 불가로 둔다", async () => {
  setup(Response.json({}, { status: 503 }), response({ items: [
    { label: "자연휴양림", state: "failing", actual: { last_success_at: null } },
  ] }));
  render(<Overview capabilities={["overview", "datasets"]} />);
  expect((await screen.findByText(/^개요 ·/)).textContent).toContain("조회 실패 (503)");
  expect(screen.getByRole("link", { name: /신선도 위반/ }).textContent).toContain("확인 불가");
  expect(screen.getByText(/자연휴양림 · 수집 실패/)).toBeTruthy();
});

test("모든 조회가 실패하면 요청 번호와 다시 시도를 보인다", async () => {
  setup(Response.json({ request_id: "req-overview-1" }, { status: 503 }));
  render(<Overview capabilities={["overview"]} />);
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain("운영 개요를 확인할 수 없습니다.");
  expect(alert.textContent).toContain("req-overview-1");
  expect(within(alert).getByRole("button", { name: "다시 시도" })).toBeTruthy();
});

test("24시간 실패에 시간 초과 자동 취소를 포함하고 수동 취소만 제외한다", async () => {
  const row = { state: "open", last_seen_at: at, reason: "CANCELED" };
  const calls = setup(response({ provided: [] }), response({ items: [
    { ...row, signature: "CANCELED:max_runtime:slow", job_keys: ["slow"], count_24h: 1 },
    { ...row, signature: "CANCELED:manual:stop", job_keys: ["stop"], count_24h: 3 },
  ] }, { page: { next_cursor: null, page_size: 25 } }));
  render(<Overview capabilities={["overview", "failures"]} />);
  await screen.findByText("24시간 1회");
  expect(screen.getByText("실행 시간 초과 자동 취소")).toBeTruthy();
  expect(screen.queryByText("24시간 3회")).toBeNull();
  expect(screen.getByRole("link", { name: /24시간 실패/ }).textContent).toContain("1수동 취소 제외");
  expect(new URL(calls.mock.calls[1][0], "http://localhost").searchParams.get("include_canceled")).toBe("true");
});

test("수동 취소로만 채워진 첫 쪽은 다음 쪽이 있으면 전체 0건으로 표시하지 않는다", async () => {
  const calls = setup(response({ provided: [] }), response({ items: [
    { signature: "CANCELED:manual:stop", state: "open", last_seen_at: at, job_keys: ["stop"], count_24h: 1 },
  ] }, { page: { next_cursor: "next", page_size: 25 } }));
  render(<Overview capabilities={["overview", "failures"]} />);
  await screen.findByText("전체 발생 건수 확인 불가");
  expect(screen.queryByText("해당 항목이 없습니다.")).toBeNull();
  expect(screen.queryByText("24시간 1회")).toBeNull();
  expect(calls).toHaveBeenCalledTimes(2);
});

test("처리 중인 동작도 만료 여부를 조회할 수 있고 확정 차단만 상세 링크를 숨긴다", async () => {
  const row = { action: "run.cancel", actor: "admin", at };
  setup(response({ provided: ["recent_actions"], recent_actions: [
    { ...row, action_id: "waiting", target_id: "r1", result: null },
    { ...row, action_id: "blocked", target_id: "r2", result: "blocked" },
    { ...row, action_id: "unknown", target_id: "r3", result: "unknown" },
  ] }));
  render(<Overview capabilities={["overview"]} />);
  const rows = await screen.findAllByRole("listitem");
  expect(rows[0].textContent).toContain("처리 중");
  expect(rows[1].textContent).toContain("차단됨");
  expect(within(rows[0]).getByRole("link").getAttribute("href")).toBe("/ops?view=action&id=waiting");
  expect(within(rows[1]).queryByRole("link")).toBeNull();
  expect(within(rows[2]).getByRole("link").getAttribute("href")).toBe("/ops?view=action&id=unknown");
});

test.each([["all", "최근 동작"], ["own", "내 최근 동작"]])("범위 %s의 제목은 %s이고 한 사람을 보인다", async (scope, title) => {
  setup(response({ provided: ["recent_actions"], recent_actions_scope: scope, recent_actions: [
    { action_id: "a", action: "run.cancel", target_id: "r1", actor: "다른 관리자", result: "accepted", at },
  ] }));
  render(<Overview capabilities={["overview"]} />);
  await screen.findByRole("heading", { name: title });
  expect(screen.getByRole("listitem").textContent).toContain("다른 관리자");
});
