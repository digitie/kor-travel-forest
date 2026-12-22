// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { renderToString } from "react-dom/server";
import { afterEach, expect, test, vi } from "vitest";
import * as journey from "@/lib/journey";
import { MobilityPanel } from "./mobility-panel";

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

async function openPanel(dataset: "parking-live" | "specs" | "ferry" | "forecast") {
  const { container } = render(<MobilityPanel dataset={dataset} />);
  const details = container.querySelector("details")!;
  details.open = true;
  await act(async () => { fireEvent(details, new Event("toggle")); });
}

test("hydration 전에 이미 열린 충전소는 다시 누르지 않아도 한 번 조회한다", async () => {
  const fetch = vi.fn(async () => Response.json({
    items: [{ name: "시험 충전소" }], collected_at: "2026-12-20T00:00:00Z", has_more: false,
  }));
  vi.stubGlobal("fetch", fetch);
  const panel = <MobilityPanel dataset="ev" />;
  const container = document.body.appendChild(document.createElement("div"));
  container.innerHTML = renderToString(panel);
  const details = container.querySelector("details")!;
  const summary = details.querySelector("summary")!;
  async function toggle() {
    const toggled = new Promise(resolve => details.addEventListener("toggle", resolve, { once: true }));
    summary.click();
    await toggled;
  }
  await toggle();
  expect(details.open).toBe(true);
  expect(fetch).not.toHaveBeenCalled();

  render(panel, { container, hydrate: true });
  expect(await screen.findByText("시험 충전소")).toBeTruthy();
  expect(fetch).toHaveBeenCalledTimes(1);
  await act(toggle);
  expect(details.open).toBe(false);
  expect(screen.queryByText("시험 충전소")).toBeNull();
});

test.each(["ferry", "forecast"] as const)("KOMSA %s 출항 시각은 유효한 세 자리와 네 자리만 바꾼다", async dataset => {
  const cases = [
    ["710", "07:10"], ["0810", "08:10"], [710, "07:10"], ["000", "00:00"], ["2359", "23:59"],
    [" 710 ", "07:10"], ["1260", "1260"], ["2401", "2401"], [1260, "1260"], [2401, "2401"],
    ["2400", "2400"], ["760", "760"], [0, "0"], ["08:10:30", "08:10:30"], ["협의 후 출항", "협의 후 출항"], [null, ""],
  ] as const;
  vi.stubGlobal("fetch", async () => Response.json({
    items: cases.map(([departure_time]) => ({ vessel_name: "시험호", departure_time })),
    collected_at: "2026-12-20T00:00:00Z", has_more: false,
  }));
  await openPanel(dataset);
  const fallback = dataset === "ferry" ? "상태 미상" : "예보 미상";
  expect(screen.getAllByRole("article").map(row => row.querySelector("p")?.textContent))
    .toEqual(cases.map(([, time]) => time ? `${time} · ${fallback}` : fallback));
});

test("새 수집본의 중간 페이지는 표시하지 않고 검색 결과 처음부터 읽는다", async () => {
  const offsets: string[] = [];
  vi.stubGlobal("fetch", async (input: string) => {
    offsets.push(new URL(input, "http://test").searchParams.get("offset")!);
    return Response.json({
      items: [{ name: ["기존", "중간", "새 첫 행"][offsets.length - 1] }],
      collected_at: offsets.length === 1 ? "2026-12-20T00:00:00Z" : "2026-12-20T00:01:00Z",
      has_more: true,
    });
  });
  await openPanel("specs");
  await act(async () => { fireEvent.click(screen.getByText("다음")); });
  expect(offsets).toEqual(["0", "5", "0"]);
  expect(screen.getByRole("status").textContent).toContain("첫 페이지");
  expect(screen.getByText("새 첫 행")).toBeTruthy();
});

test("잔여면은 10분에 만료하고 포커스 복귀 때 다시 조회한다", async () => {
  vi.useFakeTimers();
  let calls = 0;
  vi.stubGlobal("fetch", async () => Response.json({
    items: [{ name: "청사", available_spaces: ++calls }],
    collected_at: new Date(Date.now() - 599000).toISOString(), has_more: false,
  }));
  await openPanel("parking-live");
  expect(screen.getByText(/잔여 1면/)).toBeTruthy();
  await act(async () => { vi.advanceTimersByTime(1000); });
  expect(screen.getByText(/잔여 미제공/)).toBeTruthy();
  await act(async () => { fireEvent.focus(window); });
  expect(screen.getByText(/잔여 2면/)).toBeTruthy();
});

test("검색은 앞뒤 공백을 빼고 첫 페이지에서 시작하며 입력값은 유지한다", async () => {
  const requests: URLSearchParams[] = [];
  vi.stubGlobal("fetch", async (input: string) => {
    requests.push(new URL(input, "http://test").searchParams);
    return Response.json({ items: [{ name: "부산" }], collected_at: "2026-12-20T00:00:00Z", has_more: true });
  });
  await openPanel("specs");
  await act(async () => { fireEvent.click(screen.getByText("다음")); });
  const input = screen.getByRole<HTMLInputElement>("textbox");
  fireEvent.change(input, { target: { value: " 부산 " } });
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "검색" })); });
  expect(requests.map(params => [params.get("offset"), params.get("q")])).toEqual([
    ["0", ""], ["5", ""], ["0", "부산"],
  ]);
  expect(input.value).toBe(" 부산 ");
});

test("검색 제출 직후 이전 페이지의 수집본이 바뀌어도 새 검색만 요청한다", async () => {
  const requests: string[] = [];
  let reply!: (page: unknown) => void;
  const pending = new Promise(resolve => { reply = resolve; });
  vi.spyOn(journey, "forestGet").mockImplementation(input => {
    const params = new URL(input, "http://test").searchParams;
    requests.push(params.toString());
    if (params.get("offset") === "5") return pending;
    return Promise.resolve({
      items: [{ name: "결과-" + params.get("q") }], collected_at: "2026-12-20T00:00:00Z", has_more: true,
    });
  });
  await openPanel("specs");
  const input = screen.getByRole("textbox");
  const submit = screen.getByRole("button", { name: "검색" });
  fireEvent.change(input, { target: { value: "bravo" } });
  await act(async () => { submit.click(); });
  await act(async () => { screen.getByText("다음").click(); });
  fireEvent.change(input, { target: { value: "delta" } });
  await act(async () => {
    submit.click();
    queueMicrotask(() => reply({ items: [], collected_at: "2026-12-20T00:01:00Z" }));
  });
  expect(requests).toEqual([
    "limit=5&offset=0&q=", "limit=5&offset=0&q=bravo", "limit=5&offset=5&q=bravo", "limit=5&offset=0&q=delta",
  ]);
  expect(screen.getByText("결과-delta")).toBeTruthy();
  expect(screen.getByRole("status").textContent).not.toContain("첫 페이지");
});

test.each(["유지", "사라짐", "이동"])("잔여면 갱신 중 다음 버튼 포커스: %s", async mode => {
  let reply!: (response: Response) => void;
  const page = (count: number, hasMore: boolean) => Response.json({
    items: [{ name: "청사", available_spaces: count }], collected_at: new Date().toISOString(), has_more: hasMore,
  });
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(page(7, true))
    .mockImplementationOnce(() => new Promise<Response>(resolve => { reply = resolve; })));
  await openPanel("parking-live");
  const next = screen.getByRole("button", { name: "다음" });
  const input = screen.getByRole("textbox");
  next.focus();
  await act(async () => { fireEvent.focus(window); });
  expect(document.activeElement).toBe(next);
  expect(next.closest('[aria-busy="true"]')).toBeTruthy();
  expect(screen.queryByText(/잔여 7면/)).toBeNull();
  if (mode === "이동") input.focus();
  await act(async () => { reply(page(3, mode === "유지")); });
  expect(document.activeElement).toBe(mode === "유지" ? next : input);
  expect(screen.getByText(/잔여 3면/)).toBeTruthy();
});
