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

test("다른 탭에서 역할이 바뀌면 점검 결과를 지우고 조회 역할의 요청 도구는 유지한다", async () => {
  let role = "admin";
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url === "/api/admin/me") return Response.json({ actor: "ops", roles: [{ key: role }] });
    return Response.json({ result: "이전 응답" });
  }));
  render(<ApiTestPage />);
  await screen.findByText("연결 검사");
  fireEvent.click(screen.getByText("GET /v1/forest/collector-status"));
  await screen.findByText(/이전 응답/);
  role = "viewer";
  await act(async () => { window.dispatchEvent(new Event("focus")); });
  await waitFor(() => expect(screen.queryByText("연결 검사")).toBeNull());
  expect(screen.queryByText(/이전 응답/)).toBeNull();
  expect(screen.getByText("GET /v1/forest/collector-status")).toBeTruthy();
  await act(async () => { window.dispatchEvent(new Event("kor-travel-forest:admin-logout")); });
  expect(screen.queryByText("GET /v1/forest/collector-status")).toBeNull();
});
