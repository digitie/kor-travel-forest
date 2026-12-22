// @vitest-environment jsdom
import { act, type ComponentProps, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

vi.mock("next/navigation", () => ({ usePathname: () => "/settings", useSearchParams: () => new URLSearchParams() }));
// 메뉴 조회(`/api/ops/...`)는 이 시험과 무관하다 — identity 응답만 본다.
vi.mock("./ops-navigation", () => ({
  OpsMenuProvider: ({ children }: { children: ReactNode }) => <>{children}</>,
  useOpsGroups: () => [],
  AdminMenuLink: ({ children, ...props }: ComponentProps<"a">) => <a {...props}>{children}</a>,
}));

import { AdminShell } from "./admin-shell";

beforeEach(() => { Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true }); });
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); document.body.innerHTML = ""; });

async function mount(me: () => Response) {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => (url.startsWith("/api/admin/me") ? me() : Response.json({}))));
  const container = document.createElement("div");
  document.body.append(container);
  const root = createRoot(container);
  await act(async () => root.render(<AdminShell><p data-testid="page-body">본문</p></AdminShell>));
  return container;
}

test("역할 형식 오류면 셸·본문은 그대로 두고 공용 안내와 '권한 확인 불가'를 보인다(common AC-17)", async () => {
  const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
  const container = await mount(() => Response.json({ actor: "운영자", roles: [{ key: 7, label: "?" }] }));
  await waitFor(() => expect(container.querySelector('[data-testid="admin-roles-notice"]')).not.toBeNull());
  const notice = container.querySelector('[data-testid="admin-roles-notice"]')!;
  expect(notice.getAttribute("role")).toBe("alert");
  expect(notice.textContent).toContain("다시 시도");
  expect(container.querySelector('[data-testid="page-body"]')).not.toBeNull();
  expect(container.querySelector('[data-testid="admin-identity"]')?.textContent).toContain("권한 확인 불가");
  expect(container.querySelector('[data-testid="admin-identity"]')?.textContent).not.toContain("관리자");
  // 응답 내용(역할 값)은 경고에 싣지 않는다.
  expect(JSON.stringify(warn.mock.calls)).not.toContain("운영자");
});

test("정상 역할이면 안내 없이 공용 라벨로 표시한다", async () => {
  const container = await mount(() => Response.json({ actor: "운영자", roles: [{ key: "viewer", label: "조회자" }, { key: "admin", label: "관리자" }] }));
  await waitFor(() => expect(container.querySelector('[data-testid="admin-identity"]')?.textContent).toContain("관리자"));
  expect(container.querySelector('[data-testid="admin-roles-notice"]')).toBeNull();
});

test("응답 전·조회 실패면 계정·안내를 보이지 않는다(관리자를 미리 보이지 않는다)", async () => {
  let answered = false;
  const container = await mount(() => { answered = true; return new Response("{}", { status: 503 }); });
  await waitFor(() => expect(answered).toBe(true));
  // 503 응답이 조회 상태까지 반영되도록 몇 tick 더 흘린다.
  await act(async () => { await new Promise(resolve => setTimeout(resolve, 20)); });
  expect(container.querySelector('[data-testid="admin-identity"]')).toBeNull();
  expect(container.querySelector('[data-testid="admin-roles-notice"]')).toBeNull();
  expect(container.querySelector('[data-testid="page-body"]')).not.toBeNull();
});

test("다시 시도하는 동안 안내는 남고 버튼만 잠기며 초점이 버튼에 남는다", async () => {
  vi.spyOn(console, "warn").mockImplementation(() => undefined);
  let release: (() => void) | undefined;
  let calls = 0;
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (!url.startsWith("/api/admin/me")) return Response.json({});
    calls += 1;
    if (calls > 1) await new Promise<void>(resolve => { release = resolve; });
    return Response.json({ actor: "운영자", roles: "admin" });
  }));
  const container = document.createElement("div");
  document.body.append(container);
  const root = createRoot(container);
  await act(async () => root.render(<AdminShell><p data-testid="page-body">본문</p></AdminShell>));
  await waitFor(() => expect(container.querySelector('[data-testid="admin-roles-notice"] button')).not.toBeNull());
  const button = container.querySelector<HTMLButtonElement>('[data-testid="admin-roles-notice"] button')!;
  button.focus();
  await act(async () => { button.click(); });
  await waitFor(() => expect(calls).toBe(2));
  const during = container.querySelector<HTMLButtonElement>('[data-testid="admin-roles-notice"] button');
  expect(during).not.toBeNull();
  expect(during!.getAttribute("aria-disabled")).toBe("true");
  expect(document.activeElement).toBe(during);
  expect(container.querySelector('[data-testid="admin-identity"]')).not.toBeNull();
  await act(async () => { release?.(); });
  await waitFor(() => expect(container.querySelector('[data-testid="admin-roles-notice"] button')?.getAttribute("aria-disabled")).not.toBe("true"));
  expect(container.querySelector('[data-testid="admin-roles-notice"]')).not.toBeNull();
});
