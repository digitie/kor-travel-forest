// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import ApiTestPage from "./page";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("@/components/admin-shell", () => ({ PageHeader: () => null }));

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test("연결 검사가 실패하면 요청 번호를 보인다", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => url === "/api/admin/me"
    ? Response.json({ actor: "ops", roles: [{ key: "admin" }] })
    : new Response("{}", { status: 503, headers: { "x-request-id": "req-check-1" } })));
  render(<ApiTestPage />);
  fireEvent.click(await screen.findByRole("button", { name: /숲·산 데이터베이스/ }));
  expect(await screen.findByText("req-check-1")).toBeTruthy();
  expect(screen.getByText(/점검하지 못했습니다/)).toBeTruthy();
});

test("다른 탭에서 역할이 바뀌면 점검 결과를 지우고 조회 역할의 요청 도구는 유지한다", async () => {
  let role = "admin";
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url === "/api/admin/me") return Response.json({ actor: "ops", roles: [{ key: role }] });
    return Response.json({ result: "이전 응답" });
  }));
  render(<ApiTestPage />);
  await screen.findByText("연결 검사");
  fireEvent.click(screen.getByText("GET /v1/forest/providers"));
  await screen.findByText(/이전 응답/);
  role = "viewer";
  await act(async () => { window.dispatchEvent(new Event("focus")); });
  // 역할을 다시 묻는 동안에는 둘 다 없다. 조회 역할의 화면이 돌아온 것까지 기다린다.
  await waitFor(() => {
    expect(screen.queryByText("연결 검사")).toBeNull();
    expect(screen.getByText("GET /v1/forest/providers")).toBeTruthy();
  });
  expect(screen.queryByText(/이전 응답/)).toBeNull();
  await act(async () => { window.dispatchEvent(new Event("kor-travel-forest:admin-logout")); });
  expect(screen.queryByText("GET /v1/forest/providers")).toBeNull();
});
