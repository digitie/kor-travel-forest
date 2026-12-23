// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { isAllowedForestPath } from "@/lib/forest";
import { PlaceLists } from "./place-lists";

const item = { place_id: "a", name: "국립수목원", place_name: "국립수목원", dataset_title: "수목원", address: "경기도 포천시", retired: false };
const lists = [{ key: "korean-tourism-100:2023-2024", title: "2023-2024 한국관광 100선", source_name: "한국관광공사", source_url: "https://example.test/",
  items: [item, { ...item, place_id: "b", name: "고인돌운곡습지마을", place_name: "고창 운곡습지", retired: true }] }];
const respond = (body: unknown, status = 200) => vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify(body), { status }));

beforeEach(() => vi.stubGlobal("fetch", vi.fn()));
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

test("명단마다 장소를 보이고 이름이 다르면 명단의 이름도 적는다", async () => {
  respond({ lists });
  render(<PlaceLists />);
  const [first, second] = within(await screen.findByRole("list", { name: "2023-2024 한국관광 100선 장소" })).getAllByRole("listitem");
  expect(first!.textContent).toBe("국립수목원수목원 · 경기도 포천시");
  expect(second!.textContent).toContain("명단에는 고인돌운곡습지마을");
  expect(second!.textContent).toContain("원천에서 사라짐");
  expect(isAllowedForestPath(["forest", "place-lists"])).toBe(true);
});

test("실패하면 다시 불러올 수 있고, 명단이 없으면 없다고 알린다", async () => {
  respond({}, 503);
  render(<PlaceLists />);
  expect(await screen.findByRole("alert")).toBeTruthy();
  respond({ lists: [] });
  fireEvent.click(screen.getByRole("button", { name: "다시 불러오기" }));
  expect(await screen.findByText("등록한 명단이 없습니다.")).toBeTruthy();
});
