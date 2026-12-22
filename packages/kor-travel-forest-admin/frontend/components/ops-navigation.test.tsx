// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import { AdminShell } from "./admin-shell";
import { OpsConsole } from "./ops-console";
import { opsQuery } from "./ops-menu";
import { HomeOpsMenu, OpsExtensionHeader } from "./ops-navigation";

const route = vi.hoisted(() => ({ path: "/ops", view: "", id: "" }));
// rail 계정 조회(`/api/admin/me`)는 이 시험의 fetch 순서·횟수와 무관하다.
vi.mock("./admin-identity-query", () => ({ useAdminIdentity: () => ({
  received: false, actor: null, roles: { roles: [], status: "pending", issues: [], dropped: 0 },
  query: { loading: false, failed: false, error: undefined, retry: () => undefined },
}) }));
vi.mock("next/navigation", () => ({
  usePathname: () => route.path, useSearchParams: () => new URLSearchParams({ view: route.view, id: route.id }),
  useRouter: () => ({ push: vi.fn() }),
}));
const nav = (name = "주요 메뉴") => within(screen.getByRole("navigation", { name }));

function advertise(...capabilities: string[]) {
  const fetchMock = vi.fn().mockResolvedValueOnce(Response.json({ data: { capabilities, topics: [] } }));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  route.path = "/ops";
  route.view = "";
  route.id = "";
});

test("홈과 주요 메뉴가 공통 그룹·순서·라벨·경로를 공유하고 앱 확장을 한 번씩만 표시한다", async () => {
  route.path = "/";
  advertise("logs", "calls", "resources", "dagster", "datasets", "failures", "overview");
  render(<AdminShell><HomeOpsMenu /></AdminShell>);
  await nav().findByRole("link", { name: "운영 개요" });
  // 공용 buildAdminMenu 순서: 홈 → 도메인 → 운영 콘솔 그룹 → 시스템(설정·API 점검·감사·비밀번호와 키).
  const texts = nav().getAllByRole("link").map(link => link.textContent);
  expect(texts.slice(0, 2)).toEqual(["홈", "자연휴양림"]);
  const opsAndSystem = [
    "운영 개요", "Dagster 카탈로그", "실패 알림", "스케줄·센서", "데이터셋 신선도",
    "자원·실시간 지표", "API 호출", "로그·요청 타임라인", "수집 상태", "주소 갱신",
    "설정", "API 점검", "로그인·관리자 감사", "비밀번호·키",
  ];
  expect(texts.slice(-opsAndSystem.length)).toEqual(opsAndSystem);
  expect(nav().getByRole("link", { name: "로그인·관리자 감사" }).getAttribute("href")).toBe("/settings/audit");
  expect(nav().getByRole("link", { name: "비밀번호·키" }).getAttribute("href")).toBe("/settings/credentials");
  for (const menu of [nav(), nav("운영 바로가기")]) {
    const links = menu.getAllByRole("link").filter(link => link.getAttribute("href")?.startsWith("/ops"));
    expect(links.map(link => [link.textContent, link.getAttribute("href")])).toEqual([
      ["운영 개요", "/ops"], ["Dagster 카탈로그", "/ops?view=dagster"],
      ["실패 알림", "/ops?view=failures"], ["스케줄·센서", "/ops?view=schedules"],
      ["데이터셋 신선도", "/ops?view=datasets"], ["자원·실시간 지표", "/ops?view=resources"],
      ["API 호출", "/ops?view=calls"], ["로그·요청 타임라인", "/ops?view=logs"],
      ["수집 상태", "/ops/x/collections"], ["주소 갱신", "/ops/x/address-refresh"],
    ]);
    expect(menu.getAllByText(/^(수집 파이프라인|모니터링|숲·산 운영 도구)$/).map(node => node.textContent))
      .toEqual(["수집 파이프라인", "모니터링", "숲·산 운영 도구"]);
  }
  expect(fetch).toHaveBeenCalledTimes(1);
});

test("같은 수의 권한이 바뀌면 저장 로그와 실시간 제공 여부를 구분한다", async () => {
  route.path = "/";
  const calls = advertise("calls", "logs");
  calls.mockResolvedValueOnce(Response.json({
    data: { ops_contract: 1, capabilities: ["live", "calls"], topics: ["dagster.run"], actions: [] },
  }));
  render(<AdminShell><HomeOpsMenu /></AdminShell>);
  await nav().findByRole("link", { name: "로그·요청 타임라인" });
  await act(async () => { fireEvent.focus(window); });
  await waitFor(() => expect(calls).toHaveBeenCalledTimes(2));
  for (const menu of [nav(), nav("운영 바로가기")]) {
    await menu.findByRole("link", { name: "API 호출" });
    expect(menu.queryByRole("link", { name: "로그·요청 타임라인" })).toBeNull();
  }
});

test.each([
  ["run", "dagster", "Dagster 카탈로그"], ["job", "dagster", "Dagster 카탈로그"],
  ["failure", "failures", "실패 알림"], ["call", "calls", "API 호출"], ["action", "overview", "운영 개요"],
  ["request", "logs", "로그·요청 타임라인"],
])("%s 상세는 부모를 선택하고 ID가 없으면 상세 조회를 하지 않는다", async (view, capability, label) => {
  route.view = view;
  const fetchMock = advertise(capability);
  render(<AdminShell><OpsConsole view={view} id="" liveUrl={null} /></AdminShell>);
  const link = await nav().findByRole("link", { current: "page" });
  expect(link.textContent).toBe(label);
  expect(link.classList.contains("bg-kt-brand")).toBe(true);
  expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("숲·산 - " + label);
  expect(screen.queryByRole("navigation", { name: "운영 콘솔 화면" })).toBeNull();
  expect(fetchMock).toHaveBeenCalledTimes(1);
});

test("로그 권한이 없으면 요청 추적에 접근해도 개요를 잘못 선택하거나 타임라인을 조회하지 않는다", async () => {
  route.view = "request";
  route.id = "f8cf702e-5749-43b1-9443-017711876402";
  const fetchMock = advertise("overview", "calls");
  render(<AdminShell><OpsConsole view="request" id="f8cf702e-5749-43b1-9443-017711876402" liveUrl={null} /></AdminShell>);
  await screen.findByText("이 운영 화면을 사용할 수 없습니다.");
  expect(nav().queryByRole("link", { current: "page" })).toBeNull();
  expect(nav().queryByRole("link", { name: "로그·요청 타임라인" })).toBeNull();
  expect(fetchMock.mock.calls.map(([url]) => url)).toEqual(["/api/ops/capabilities"]);
});

test.each(["collections", "address-refresh"] as const)("%s 확장에서도 콘솔 화면을 전환할 수 있다", async section => {
  route.path = "/ops/x/" + section;
  advertise("dagster");
  render(<AdminShell><OpsExtensionHeader section={section} /></AdminShell>);
  await nav().findByRole("link", { name: "스케줄·센서" });
  expect(nav().getByRole("link", { current: "page" }).getAttribute("href")).toBe(route.path);
  expect(nav().queryByRole("link", { name: "로그·요청 타임라인" })).toBeNull();
});

test("도메인 화면 첫 pageshow는 권한 조회를 중복하지 않고 캐시 복원 시에는 다시 확인한다", async () => {
  route.path = "/fuel/statistics";
  const calls = advertise("logs");
  calls.mockResolvedValueOnce(Response.json({ data: { capabilities: ["overview"] } }));
  render(<AdminShell>유가</AdminShell>);
  await nav().findByRole("link", { name: "로그·요청 타임라인" });
  await act(async () => { window.dispatchEvent(new PageTransitionEvent("pageshow", { persisted: false })); });
  expect(calls).toHaveBeenCalledTimes(1);
  await act(async () => { window.dispatchEvent(new PageTransitionEvent("pagehide", { persisted: true })); });
  expect(nav().queryByRole("link", { name: "로그·요청 타임라인" })).toBeNull();
  await act(async () => { window.dispatchEvent(new PageTransitionEvent("pageshow", { persisted: true })); });
  await nav().findByRole("link", { name: "운영 개요" });
  expect(nav().queryByRole("link", { name: "로그·요청 타임라인" })).toBeNull();
  expect(calls).toHaveBeenCalledTimes(2);
});

test.each(["다시 시도", "경로 이동"])("첫 권한 조회 실패 후 %s 시 메뉴를 복구하고 다음 경로에서 권한 회수를 반영한다", async method => {
  route.path = "/";
  const calls = vi.fn()
    .mockResolvedValueOnce(Response.json({}, { status: 503 }))
    .mockResolvedValueOnce(Response.json({ data: { capabilities: ["dagster"] } }))
    .mockResolvedValueOnce(Response.json({ data: { capabilities: ["overview"] } }));
  vi.stubGlobal("fetch", calls);
  const { rerender } = render(<AdminShell><HomeOpsMenu /></AdminShell>);
  const retry = await nav().findByRole("button", { name: "운영 메뉴 다시 시도" });
  if (method === "다시 시도") fireEvent.click(retry);
  else {
    route.path = "/fuel";
    rerender(<AdminShell>지도</AdminShell>);
  }
  await nav().findByRole("link", { name: "Dagster 카탈로그" });
  route.path = "/ops";
  route.view = "dagster";
  rerender(<AdminShell><OpsConsole view="dagster" id="" liveUrl={null} /></AdminShell>);
  await screen.findByText("이 운영 화면을 사용할 수 없습니다.");
  expect(nav().queryByRole("link", { name: "Dagster 카탈로그" })).toBeNull();
  expect(calls.mock.calls.map(([url]) => url)).toEqual(Array(3).fill("/api/ops/capabilities"));
});

test.each([false, true])("호출 상세의 요청·실행 링크가 대상 권한을 따른다 (%s)", async allowed => {
  const capabilities = allowed ? ["calls", "logs", "dagster"] : ["calls"];
  const fetchMock = advertise(...capabilities);
  const id = "f8cf702e-5749-43b1-9443-017711876402";
  const at = "2026-12-13T07:00:00+09:00";
  fetchMock.mockResolvedValueOnce(Response.json({ data: {
    call_id: "c1", request_id: id, run_id: id, method: "GET", target: "source", url: "/local",
    started_at: at, ended_at: at, status: 200, duration_ms: 1, raw_responses: [],
  } }));
  const { container } = render(<OpsConsole view="call" id="c1" liveUrl={null} />);
  if (!allowed) {
    await screen.findByText("이 운영 화면을 사용할 수 없습니다.");
    expect(fetchMock).toHaveBeenCalledTimes(1);
    return;
  }
  await screen.findByText("호출 상세");
  for (const view of ["request", "run"]) {
    expect(!!container.querySelector('a[href="/ops?view=' + view + '&id=' + id + '"]')).toBe(allowed);
  }
});

test("쿼리 이동에서도 새 권한을 받기 전에 이전 권한으로 상세 요청을 시작하지 않는다", async () => {
  route.view = "request";
  const calls = advertise("logs", "dagster");
  calls.mockResolvedValueOnce(Response.json({ data: { capabilities: ["logs"], topics: [] } }));
  const { rerender } = render(<AdminShell><OpsConsole view="request" id="" liveUrl={null} /></AdminShell>);
  await nav().findByRole("link", { name: "Dagster 카탈로그" });
  route.view = "dagster";
  rerender(<AdminShell><OpsConsole view="dagster" id="" liveUrl={null} /></AdminShell>);
  await screen.findByText("이 운영 화면을 사용할 수 없습니다.");
  expect(calls.mock.calls.map(([url]) => url)).toEqual(Array(2).fill("/api/ops/capabilities"));
});

test("상세 쿼리의 중복 값과 인코딩은 서버 페이지와 같은 기준으로 해석한다", () => {
  expect(opsQuery("view=job&view=run&id=a&id=b")).toEqual({ view: "overview", id: "" });
  expect(opsQuery("view=job&id=forest%3Afuel")).toEqual({ view: "job", id: "forest:fuel" });
});

test.each([false, true])("로그 권한이 없거나 이벤트가 거절되면 실행 상세와 JSON에서 예외를 숨긴다 (최초 권한 %s)", async allowed => {
  const calls = advertise(...(allowed ? ["dagster", "logs"] : ["dagster"]));
  const at = "2026-12-13T07:00:00+09:00";
  const data = {
    run: { run_id: "run-1", job_key: "trail", status: "FAILURE", started_at: at, ended_at: at },
    tags: {}, steps: [], allowed_actions: [], failure_reason: "ERROR", failure_message: "private-exception",
  };
  calls.mockImplementation(async (url: string) => {
    if (url.includes("/events?")) return Response.json({ code: "SCOPE_DENIED" }, { status: 403 });
    return Response.json({ data: url.endsWith("/stall") ? { stalled: false } : data, meta: { generated_at: at } });
  });
  render(<OpsConsole view="run" id="run-1" liveUrl={null} />);
  if (allowed) {
    expect((await screen.findByRole("alert")).textContent).toContain("세션");
    expect(screen.queryByRole("button", { name: "JSON 보기" })).toBeNull();
    expect(screen.queryByText("private-exception")).toBeNull();
    return;
  }
  await screen.findByText(/message 없음/);
  expect(calls.mock.calls.filter(([url]) => url.includes("/events?"))).toHaveLength(allowed ? 1 : 0);
  expect(screen.queryByText("이벤트 로그")).toBeNull();
  expect(screen.queryByText("private-exception")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "JSON 보기" }));
  const dialog = await screen.findByRole("dialog");
  expect(dialog.textContent).toContain("run-1");
  expect(dialog.textContent).not.toContain("private-exception");
});

test("같은 권한의 포커스는 초안을 유지하고 동작 회수는 결과와 열린 창을 버린다", async () => {
  let actions = ["run.cancel", "failure.ack"];
  let reads = 0;
  let caps = 0;
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url.endsWith("/capabilities")) return Response.json({
      data: { capabilities: ["overview"], topics: [], actions }, meta: { request_id: String(++caps) },
    });
    reads++;
    return Response.json({ data: { action_id: "a", action: "run.cancel", result: "unknown",
      reason_code: "DAGSTER_UNKNOWN", target: { kind: "run", id: "run" }, effect: { test: "private" } } });
  }));
  render(<OpsConsole view="action" id="a" liveUrl={null} />);
  const input = await screen.findByLabelText("복구 사유");
  fireEvent.change(input, { target: { value: "민감한 사유" } });
  actions = [...actions].reverse();
  await act(async () => { fireEvent.focus(window); });
  expect(caps).toBe(2);
  expect(screen.getByDisplayValue("민감한 사유")).toBe(input);
  expect(reads).toBe(1);
  fireEvent.click(screen.getByRole("button", { name: "JSON 보기" }));
  await screen.findByRole("dialog");
  actions = [];
  await act(async () => { fireEvent.focus(window); });
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(screen.queryByDisplayValue("민감한 사유")).toBeNull();
});

test("권한이 같아도 로그인 변경과 로그아웃 시 이전 복구 입력을 버린다", async () => {
  let revision = "one";
  vi.stubGlobal("fetch", vi.fn(async (url: string) => url.endsWith("/capabilities")
    ? Response.json({ data: { capabilities: ["overview"], topics: [], actions: ["run.cancel"] } },
      { headers: { "x-ops-session-revision": revision } })
    : Response.json({ data: { action_id: "a", action: "run.cancel", result: "unknown",
      reason_code: "DAGSTER_UNKNOWN", target: { kind: "run", id: "run" } } })));
  render(<OpsConsole view="action" id="a" liveUrl={null} />);
  fireEvent.change(await screen.findByLabelText("복구 사유"), { target: { value: "비공개" } });
  revision = "two";
  await act(async () => { fireEvent.focus(window); });
  await waitFor(() => expect(screen.queryByDisplayValue("비공개")).toBeNull());
  await screen.findByLabelText("복구 사유");
  act(() => { window.dispatchEvent(new Event("kor-travel-forest:admin-logout")); });
  expect(screen.queryByLabelText("복구 사유")).toBeNull();
  expect(screen.getByRole("alert").textContent).toContain("세션");
});

test.each([true, false])("호출 집계와 별도로 로그 권한에 따라 인바운드 탭을 제한한다 (%s)", async logs => {
  const fetchMock = advertise("calls", ...(logs ? ["logs"] : []));
  fetchMock.mockResolvedValueOnce(Response.json({
    data: { items: [], window_from: "2026-01-01T00:00:00Z", window_to: "2026-01-02T00:00:00Z" },
    meta: { sources: [] },
  }));
  render(<OpsConsole view="calls" id="" liveUrl={null} />);
  const tabs = await screen.findByRole("tablist", { name: "API 호출 보기" });
  expect(!!within(tabs).queryByRole("tab", { name: "인바운드 요청" })).toBe(logs);
});
