// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { EvStations } from "./ev-stations";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const station = {
  station_id: "A01", provider_id: "A01", name: "시청", address: "중앙로 100%", operator: null,
  hours: null, latitude: null, longitude: 127.1, available: 0, total: 1, max_kw: null,
  chargers: [{ id: "01", kind: null, kw: null, status: null, updated: null }],
};
const page = {
  collected_at: "2026-11-18T15:00:00Z", items: [station], has_more: false, generation: "a".repeat(64),
};

test("미게시와 일시 실패, 잘못된 응답, 검색 0건을 구분한다", async () => {
  const fetch = vi.fn()
    .mockResolvedValueOnce(Response.json({ code: "EXPORT_NO_HISTORY" }, { status: 503 }))
    .mockResolvedValueOnce(Response.json({ detail: "내부 오류" }, { status: 503 }))
    .mockResolvedValueOnce(Response.json({ ...page, items: [{ ...station, chargers: [] }] }))
    .mockResolvedValueOnce(Response.json({ ...page, items: [] }));
  vi.stubGlobal("fetch", fetch);
  render(<EvStations />);
  for (const message of [/아직 공개된/, /일시적으로/, /불러오지 못했습니다/]) {
    expect(await screen.findByText(message)).toBeTruthy();
    expect(screen.queryByText(/검색 결과가 없습니다/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "다시 조회" }));
  }
  expect(await screen.findByText(/검색 결과가 없습니다/)).toBeTruthy();
  expect(screen.getByText(/한국 시각/).textContent).toContain("11. 19.");
});

test("검색과 페이지 이동에 같은 세대를 보내고 409 뒤 첫 쪽부터 다시 조회한다", async () => {
  const fetch = vi.fn()
    .mockResolvedValueOnce(Response.json(page))
    .mockResolvedValueOnce(Response.json({ ...page, has_more: true }))
    .mockResolvedValueOnce(Response.json({}, { status: 409 }))
    .mockResolvedValueOnce(Response.json({ ...page, generation: "b".repeat(64) }));
  vi.stubGlobal("fetch", fetch);
  render(<EvStations />);
  expect(await screen.findByText("대기 0대 / 총 1대")).toBeTruthy();
  expect(screen.getByText("최대 출력 미제공")).toBeTruthy();
  expect(screen.getByText("좌표 미제공")).toBeTruthy();
  expect(screen.queryByRole("link")).toBeNull();
  const input = screen.getByRole("searchbox");
  fireEvent.change(input, { target: { value: " 중앙로 100% " } });
  fireEvent.click(screen.getByRole("button", { name: "검색" }));
  const next = await screen.findByRole("button", { name: "다음" });
  fireEvent.change(input, { target: { value: "미제출" } });
  fireEvent.click(next);
  expect(await screen.findByText(/첫 페이지로 이동/)).toBeTruthy();
  expect(screen.getByDisplayValue("미제출")).toBe(input);
  expect(document.activeElement).toBe(screen.getByRole("heading", { name: "‘중앙로 100%’ 검색 결과 · 1페이지" }));
  expect(fetch.mock.calls.slice(1).map(([url]) => Object.fromEntries(new URL(url, "http://localhost").searchParams))).toEqual([
    { q: "중앙로 100%", limit: "10", offset: "0" },
    { q: "중앙로 100%", limit: "10", offset: "10", generation: page.generation },
    { q: "중앙로 100%", limit: "10", offset: "0" },
  ]);
});

test("취소한 첫 요청이 늦게 끝나도 검색 결과를 가리지 않는다", async () => {
  let finish!: (response: Response) => void;
  const delayed = new Promise<Response>(resolve => { finish = resolve; });
  const fetch = vi.fn().mockReturnValueOnce(delayed).mockResolvedValueOnce(Response.json(page));
  vi.stubGlobal("fetch", fetch);
  render(<EvStations />);
  fireEvent.change(screen.getByRole("searchbox"), { target: { value: "시청" } });
  fireEvent.click(screen.getByRole("button", { name: "검색" }));
  expect(await screen.findByText("시청")).toBeTruthy();
  expect(fetch.mock.calls[0][1].signal.aborted).toBe(true);
  await act(async () => finish(Response.json({}, { status: 503 })));
  expect(screen.getByText("시청")).toBeTruthy();
});

test.each([
  { items: [station, station] },
  { items: [{ ...station, total: 2, chargers: [...station.chargers, ...station.chargers] }] },
])("목록 내 충전소 또는 충전기 ID가 중복되면 잘못된 카드를 표시하지 않는다", async ({ items }) => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(Response.json({ ...page, items })));
  render(<EvStations />);
  expect(await screen.findByText(/불러오지 못했습니다/)).toBeTruthy();
  expect(screen.queryByRole("article")).toBeNull();
});
