// @vitest-environment jsdom
// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
import { act, type ComponentProps } from "react";
import { createRoot } from "react-dom/client";
import { waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

const navigation = vi.hoisted(() => ({ pathname: "/forests/recreation" }));
vi.mock("next/navigation", () => ({ usePathname: () => navigation.pathname }));
vi.mock("next/link", () => ({ default: ({ href, children, ...props }: ComponentProps<"a">) => <a href={href} {...props} onClick={(event) => { props.onClick?.(event); event.preventDefault(); }}>{children}</a> }));
import { AdminShell } from "./admin-shell";
import { PageHeader } from "./page-header";

// 공통 AdminShell: 데스크톱 세로 레일, 모바일 메뉴 버튼과 focus-trapped drawer.
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  navigation.pathname = "/forests/recreation";
  localStorage.clear();
  vi.stubGlobal("fetch", vi.fn(async () => Response.json({ data: { capabilities: ["overview"], topics: [] } })));
  vi.stubGlobal("matchMedia", (query: string) => ({ matches: false, media: query, addEventListener() {}, removeEventListener() {} }));
});
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); localStorage.clear(); });

async function mount() {
  const container = document.createElement("div");
  document.body.append(container);
  const root = createRoot(container);
  await act(async () => root.render(<AdminShell><PageHeader title="자연휴양림" description="현재 휴양림 자료" /><input aria-label="본문 입력" /></AdminShell>));
  const nav = () => container.querySelector<HTMLElement>('nav[aria-label="주요 메뉴"]')!;
  const menu = () => container.querySelector<HTMLElement>('[data-slot="admin-shell-rail"]')!;
  const button = (name: string) => [...container.querySelectorAll<HTMLButtonElement>("button")].find((item) => item.getAttribute("aria-label") === name || item.textContent?.trim() === name);
  const dispose = async () => { await act(async () => { root.unmount(); await new Promise((resolve) => setTimeout(resolve, 0)); }); container.remove(); };
  return { container, root, nav, menu, button, dispose };
}

function expectShellControls(root: HTMLElement, collapsed: boolean) {
  const home = root.querySelector<HTMLAnchorElement>('a[data-slot="admin-brand-link"]')!;
  expect(home.getAttribute("href")).toBe("/");
  expect(home.getAttribute("aria-label")).toBe("숲·산 홈");
  expect(home.textContent).toBe(collapsed ? "숲" : "숲·산");
  if (collapsed) expect(home.title).toBe("숲·산 홈");
  const logout = root.querySelector<HTMLButtonElement>('button[data-slot="admin-logout-button"]')!;
  expect(logout.getAttribute("aria-label")).toBe("로그아웃");
  expect(logout.getAttribute("aria-busy")).toBe("false");
  expect(logout.disabled).toBe(false);
  expect(logout.type).toBe("submit");
  expect(logout.form?.getAttribute("action")).toBe("/api/auth/logout");
  expect(logout.form?.method).toBe("post");
  if (collapsed) expect(logout.title).toBe("로그아웃");
  return logout;
}

test("닫힌 셸은 운영 콘솔과 기존 경로와 단일 공통 제목을 유지한다", async () => {
  const { nav, dispose } = await mount();
  try {
    // 운영 개요는 권한 조회가 끝난 뒤에만 메뉴에 추가된다.
    await waitFor(() => expect(nav().querySelector('a[href="/ops"]')).not.toBeNull());
    expect(nav().querySelectorAll('[data-slot="app-menu-link"]')).toHaveLength(13);
    for (const href of ["/forests/recreation", "/forests/points", "/forests/facilities", "/ops", "/settings"]) expect(nav().querySelector(`a[href="${href}"]`)).not.toBeNull();
    // 공용 buildAdminMenu 순서: 홈 → 도메인 → 수집 파이프라인·모니터링·앱 전용 링크 → 시스템(common AC-1).
    const labels = [...nav().querySelectorAll('[data-slot="app-menu-group-label"]')].map(label => label.textContent);
    expect(labels[0]).toBe("숲·산");
    expect(labels.at(-3)).toBe("숲·산 운영 도구");
    expect(labels.at(-2)).toBe("시스템");
    expect(labels).not.toContain("운영");
    const links = [...nav().querySelectorAll("a")];
    expect(links.slice(0, 6).map(link => link.getAttribute("href"))).toEqual(["/", "/forests/recreation", "/forests/courses", "/forests/points", "/forests/facilities", "/forests/lists"]);
    expect(links.slice(-7).map(link => link.getAttribute("href"))).toEqual(["/ops", "/ops/x/schedules", "/ops/x/collections", "/settings", "/api-test", "/settings/audit", "/settings/credentials"]);
    expect(links.slice(-4).map(link => link.textContent)).toEqual(["설정", "API 점검", "로그인·관리자 감사", "비밀번호·키"]);
    expect(document.querySelector('[role="dialog"]')).toBeNull();
    expect(document.querySelectorAll("h1")).toHaveLength(1);
    expect(document.querySelector("h1")?.textContent).toBe("숲·산 - 자연휴양림");
  } finally { await dispose(); }
});

test("로그아웃은 스크립트 없이도 동작하는 POST 폼이다", async () => {
  const { container, dispose } = await mount();
  try {
    expect(container.querySelector('a[href="/api/auth/logout"]')).toBeNull();
    const forms = [...container.querySelectorAll<HTMLFormElement>('form[action="/api/auth/logout"]')];
    expect(forms.length).toBeGreaterThan(0);
    for (const form of forms) {
      expect(form.method).toBe("post");
      expect(form.querySelector('button[type="submit"]')).not.toBeNull();
    }
  } finally { await dispose(); }
});

test("공통 버튼으로 폼을 제출하면 기본 이동을 막지 않고 세션 종료를 한 번 알린다", async () => {
  const { menu, dispose } = await mount();
  const eventName = "kor-travel-forest:admin-logout";
  const invalidate = vi.fn();
  window.addEventListener(eventName, invalidate);
  try {
    const submit = expectShellControls(menu(), false);
    const submitted = vi.fn((event: SubmitEvent) => {
      const allowed = !event.defaultPrevented && event.submitter === submit;
      event.preventDefault(); // 앱 처리 뒤 시험에서만 실제 이동을 차단한다.
      return allowed;
    });
    window.addEventListener("submit", submitted, { once: true });
    try {
      await act(async () => submit.click());
      expect(submitted).toHaveReturnedWith(true);
      expect(invalidate).toHaveBeenCalledTimes(1);
      expect(localStorage.getItem(eventName)).toMatch(/^\d+$/);
    } finally { window.removeEventListener("submit", submitted); }
  } finally {
    window.removeEventListener(eventName, invalidate);
    await dispose();
  }
});

test("레일 접힘 선택을 저장하고 다시 열 때 복구한다", async () => {
  const { menu, button, dispose } = await mount();
  try {
    expectShellControls(menu(), false);
    await act(async () => button("좌측 메뉴 접기")!.click());
    expect(menu().dataset.collapsed).toBe("true");
    expectShellControls(menu(), true);
    expect(["1", "true"]).toContain(localStorage.getItem("kor-travel-forest:sidebar-collapsed"));
    expect(button("좌측 메뉴 펼치기")).toBeDefined();
  } finally { await dispose(); }
  const restored = await mount();
  try { expect(restored.menu().dataset.collapsed).toBe("true"); }
  finally { await restored.dispose(); }
});

test("하위 경로에서는 해당 메뉴 하나만 활성화한다", async () => {
  navigation.pathname = "/forests/courses/variant";
  const { nav, dispose } = await mount();
  try {
    const selected = nav().querySelectorAll('[aria-current="page"]');
    expect(selected).toHaveLength(1);
    expect(selected[0].getAttribute("href")).toBe("/forests/courses");
  } finally { await dispose(); }
});

test("브라우저 저장소가 막혀도 레일 접기와 링크를 사용할 수 있다", async () => {
  vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => { throw new Error("저장소 차단"); });
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("저장소 차단"); });
  const { nav, menu, button, dispose } = await mount();
  try {
    await act(async () => button("좌측 메뉴 접기")!.click());
    expect(menu().dataset.collapsed).toBe("true");
    expect(nav().querySelectorAll('[data-slot="app-menu-link"]')).toHaveLength(13);
    await act(async () => button("좌측 메뉴 펼치기")!.click());
    expect(menu().dataset.collapsed).not.toBe("true");
  } finally { await dispose(); }
});

test("모바일 drawer는 모든 경로를 보이고 이동 뒤 닫으며 본문 입력을 보존한다", async () => {
  const { container, button, dispose } = await mount();
  try {
    const input = container.querySelector<HTMLInputElement>('input[aria-label="본문 입력"]')!;
    input.value = "진행 중 입력";
    await act(async () => button("메뉴 열기")!.click());
    const drawer = document.querySelector<HTMLElement>('[role="dialog"]')!;
    expect(drawer).not.toBeNull();
    expectShellControls(drawer, false);
    expect(drawer.querySelectorAll('[data-slot="app-menu-link"]')).toHaveLength(13);
    await act(async () => drawer.querySelector<HTMLAnchorElement>('a[href="/forests/courses"]')!.click());
    expect(document.querySelector('[role="dialog"]')).toBeNull();
    expect(container.querySelector('input[aria-label="본문 입력"]')).toBe(input);
    expect(input.value).toBe("진행 중 입력");
  } finally { await dispose(); }
});

test("모바일 drawer의 Escape는 메뉴를 닫고 여는 버튼으로 focus를 돌린다", async () => {
  const { button, dispose } = await mount();
  try {
    const trigger = button("메뉴 열기")!;
    trigger.focus();
    await act(async () => trigger.click());
    expect(document.querySelector('[role="dialog"]')).not.toBeNull();
    await act(async () => {
      document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    expect(document.querySelector('[role="dialog"]')).toBeNull();
    await waitFor(() => expect(document.activeElement).toBe(trigger));
  } finally { await dispose(); }
});
