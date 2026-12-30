// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { fireEvent, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { SettingsClient } from "./settings-client";

const keys = [
  { key: "data_go_kr_service_key", label: "공공데이터포털 공통 서비스 키", env_var: "DATA_GO_KR_SERVICE_KEY", source: "env",
    status: { configured: true, hint: "0001" }, updated_at: null, updated_by: null },
  { key: "second_api_key", label: "두 번째 키", env_var: "SECOND_API_KEY", source: "none",
    status: { configured: false, hint: null }, updated_at: null, updated_by: null },
];
const events = { items: [{ id: "2", at: "2026-12-17T01:00:00Z", type: "login", outcome: "failure", username: "admin", reason: "invalid_credentials", client: null }], next_before_id: null };

function stubApi(roles: string[], writable = true) {
  const calls: { url: string; init?: RequestInit }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, init });
    if (url.startsWith("/api/admin/me")) return Response.json({ actor: "admin", roles: roles.map(key => ({ key, label: key })) });
    if (url === "/api/admin/public-api-keys") return Response.json([]);
    if (url.startsWith("/api/admin/auth-events")) return Response.json(events);
    if (init?.method === "PATCH") return Response.json({ writable: true, provider_keys: keys.map(item => item.key === "second_api_key" ? { ...item, source: "db", status: { configured: true, hint: "5678" } } : item) });
    return Response.json({ writable, provider_keys: keys });
  }));
  return calls;
}

let mounted: ReturnType<typeof createRoot>;
beforeEach(() => { Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true }); });
afterEach(async () => {
  await act(async () => mounted.unmount());
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
});

async function mount(view?: "audit" | "credentials") {
  const container = document.createElement("div");
  document.body.append(container);
  mounted = createRoot(container);
  await act(async () => mounted.render(<SettingsClient view={view} />));
  return container;
}

test("관리자가 아니면 키 상태와 내 비밀번호만 보이고 로그인 기록은 요청하지 않는다", async () => {
  const calls = stubApi(["operator"]);
  const container = await mount();
  await waitFor(() => expect(calls.some(call => call.url === "/api/auth/password")).toBe(true));
  expect(calls.some(call => call.url.startsWith("/api/admin/auth-events"))).toBe(false);
  expect(calls.some(call => call.url.includes("public-api-keys"))).toBe(false);
  expect(container.textContent).toContain("내 비밀번호");
  await waitFor(() => expect(container.textContent).toContain("관리자만 변경할 수 있습니다."));
  // 관리자가 아니면 읽기 전용 상태 하나만 보인다(같은 목록을 두 번 그리지 않는다).
  const forms = [...container.querySelectorAll('[data-slot="secret-settings-form"]')];
  expect(forms).toHaveLength(1);
  expect(forms[0].getAttribute("data-readonly")).toBe("true");
  expect(forms[0].querySelectorAll('input[type="password"]')).toHaveLength(0);
  expect(container.textContent).toContain("환경 변수 DATA_GO_KR_SERVICE_KEY");
});

test("로그인 기록 전용 화면은 관리자가 아니면 이유를 알린다", async () => {
  const calls = stubApi(["operator"]);
  const container = await mount("audit");
  await waitFor(() => expect(container.textContent).toContain("로그인 기록은 관리자만 볼 수 있습니다."));
  expect(calls.some(call => call.url.startsWith("/api/admin/auth-events"))).toBe(false);
});

test("관리자는 입력한 키만 PATCH로 보낸다", async () => {
  const calls = stubApi(["viewer", "operator", "admin"]);
  const container = await mount();
  await waitFor(() => expect(container.querySelectorAll('input[type="password"]').length).toBe(2));
  await waitFor(() => expect(calls.some(call => call.url === "/api/auth/password")).toBe(true));
  const [, vworld] = [...container.querySelectorAll<HTMLInputElement>('input[type="password"]')];
  await act(async () => { fireEvent.change(vworld, { target: { value: "new-second-key-5678" } }); });
  const forms = container.querySelectorAll('[data-slot="secret-settings-form"]');
  expect(forms).toHaveLength(1);
  const form = forms[0];
  expect(form.closest("[data-section]")?.getAttribute("data-section")).toBe("providers");
  expect(form.textContent).toContain("환경 변수 DATA_GO_KR_SERVICE_KEY");
  expect(form.getAttribute("data-readonly")).toBeNull();
  const submit = [...form.querySelectorAll<HTMLButtonElement>("button")].find(button => button.textContent?.includes("저장"))!;
  await act(async () => { fireEvent.click(submit); });
  await waitFor(() => expect(calls.some(call => call.init?.method === "PATCH")).toBe(true));
  const patch = calls.find(call => call.init?.method === "PATCH")!;
  expect(patch.url).toBe("/api/admin/settings");
  expect(JSON.parse(String(patch.init?.body))).toEqual({ provider_keys: { second_api_key: "new-second-key-5678" } });
  // 저장 응답으로 상태가 바로 바뀌고 입력은 비워진다.
  await waitFor(() => expect(container.textContent).toContain("5678"));
  expect(container.textContent).toContain("관리 화면에서 저장");
  expect([...container.querySelectorAll<HTMLInputElement>('input[type="password"]')].every(input => input.value === "")).toBe(true);
});

test.each([
  [{ request_id: "req-save-1" }, "바꾸지 못했습니다. 다시 시도해 주세요."],
  [{}, "저장하지 못했습니다. 다시 시도해 주세요."],
])("키 저장이 실패하면 요청 번호가 있을 때만 함께 보인다", async (body, message) => {
  stubApi(["admin"]);
  const respond = fetch;
  vi.stubGlobal("fetch", vi.fn((url: string, init?: RequestInit) => init?.method === "PATCH" ? Promise.resolve(Response.json(body, { status: 502 })) : respond(url, init)));
  const container = await mount();
  await waitFor(() => expect(container.querySelectorAll('input[type="password"]').length).toBe(2));
  await act(async () => { fireEvent.change(container.querySelectorAll('input[type="password"]')[1], { target: { value: "new-second-key-5678" } }); });
  const form = container.querySelector('[data-slot="secret-settings-form"]')!;
  await act(async () => { fireEvent.click([...form.querySelectorAll("button")].find(button => button.textContent?.includes("저장"))!); });
  await waitFor(() => expect(form.textContent).toContain(message));
  expect(form.textContent?.includes("req-save-1")).toBe("request_id" in body);
});

test("권한 조회가 403이면 이유와 다시 시도를 보인다", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url.startsWith("/api/admin/me")) return new Response("{}", { status: 403, headers: { "x-request-id": "req-me-1" } });
    if (url === "/api/admin/public-api-keys") return Response.json([]);
    if (url.startsWith("/api/admin/auth-events")) return Response.json(events);
    return Response.json({ writable: true, provider_keys: keys });
  }));
  const container = await mount();
  await waitFor(() => expect(container.textContent).toContain("이 계정의 권한으로는 관리 권한을(를) 볼 수 없습니다."));
  expect([...container.querySelectorAll('[role="alert"]')].some(alert => alert.textContent?.includes("다시 시도"))).toBe(true);
  expect(container.textContent).toContain("req-me-1");
});

test("키 상태를 읽지 못하면 요청 번호와 다시 시도를 보인다", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url.startsWith("/api/admin/me")) return Response.json({ actor: "admin", roles: [{ key: "admin", label: "admin" }] });
    if (url === "/api/admin/public-api-keys") return Response.json([]);
    if (url.startsWith("/api/admin/auth-events")) return Response.json(events);
    return Response.json({ request_id: "req-keys-1" }, { status: 502 });
  }));
  const container = await mount();
  await waitFor(() => expect(container.textContent).toContain("req-keys-1"));
  expect(container.textContent).toContain("제공기관 키 상태을(를) 불러오지 못했습니다.");
});

test.each([
  ["역할 필드 없음", { actor: "admin" }],
  ["역할이 배열이 아님", { actor: "admin", roles: "admin" }],
  ["모르는 역할뿐", { actor: "admin", roles: [{ key: "superuser", label: "최고" }] }],
  ["key가 문자열이 아닌 항목", { actor: "admin", roles: [{ key: "admin", label: "관리자" }, { key: 1, label: "?" }] }],
])("identity 형식 오류(%s)면 관리자로 보지 않는다 — 키 입력이 없다(common AC-17)", async (_name, body) => {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url.startsWith("/api/admin/me")) return Response.json(body);
    if (url === "/api/admin/public-api-keys") return Response.json([]);
    if (url.startsWith("/api/admin/auth-events")) return Response.json(events);
    return Response.json({ writable: true, provider_keys: keys });
  }));
  const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
  const container = await mount();
  await waitFor(() => expect(container.textContent).toContain("관리자만 변경할 수 있습니다."));
  expect(container.querySelectorAll('[data-slot="secret-settings-form"] input[type="password"]')).toHaveLength(0);
  warn.mockRestore();
});

test("2xx인데 JSON이 아닌 identity 응답도 관리자로 보지 않는다", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url.startsWith("/api/admin/me")) return new Response("<html>", { status: 200 });
    if (url === "/api/admin/public-api-keys") return Response.json([]);
    if (url.startsWith("/api/admin/auth-events")) return Response.json(events);
    return Response.json({ writable: true, provider_keys: keys });
  }));
  const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
  const container = await mount();
  await waitFor(() => expect(container.textContent).toContain("관리자만 변경할 수 있습니다."));
  expect(container.querySelectorAll('[data-slot="secret-settings-form"] input[type="password"]')).toHaveLength(0);
  warn.mockRestore();
});

test("이전 기록 더 보기는 커서로 이어 붙이고 이미 본 행을 지우지 않는다", async () => {
  const urls: string[] = [];
  const row = (id: string, at: string) => ({ id, at, type: "login", outcome: "success", username: "admin", reason: null, client: null });
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    urls.push(url);
    if (url.startsWith("/api/admin/me")) return Response.json({ actor: "admin", roles: [{ key: "admin", label: "관리자" }] });
    if (url.includes("before_id=5")) return Response.json({ items: [row("4", "2026-12-16T01:00:00Z")], next_before_id: null });
    if (url.startsWith("/api/admin/auth-events")) return Response.json({ items: [row("5", "2026-12-17T01:00:00Z")], next_before_id: 5 });
    return Response.json({ writable: true, provider_keys: keys });
  }));
  const container = await mount();
  await waitFor(() => expect(container.querySelectorAll('[data-slot="auth-event-row"]')).toHaveLength(1));
  const more = [...container.querySelectorAll<HTMLButtonElement>("button")].find(button => button.textContent === "이전 기록 더 보기")!;
  await act(async () => { fireEvent.click(more); });
  await waitFor(() => expect(container.querySelectorAll('[data-slot="auth-event-row"]')).toHaveLength(2));
  expect(urls).toContain("/api/admin/auth-events?limit=50&before_id=5");
  expect([...container.querySelectorAll("button")].some(button => button.textContent === "이전 기록 더 보기")).toBe(false);
});

test("저장이 꺼져 있으면(암호화 키 없음) 관리자에게도 입력 없이 읽기 전용 상태와 안내만 보인다", async () => {
  stubApi(["viewer", "operator", "admin"], false);
  const container = await mount();
  await waitFor(() => expect(container.textContent).toContain("암호화 키(FOREST_CREDENTIAL_ENCRYPTION_KEY)가 없어"));
  const forms = [...container.querySelectorAll('[data-slot="secret-settings-form"]')];
  expect(forms).toHaveLength(1);
  expect(forms[0].getAttribute("data-readonly")).toBe("true");
  expect(forms[0].querySelectorAll('input[type="password"]')).toHaveLength(0);
});

test("관리자는 저장한 값을 지우고, 서버가 거절한 이유를 본다", async () => {
  const bodies: unknown[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    if (url.startsWith("/api/admin/me")) return Response.json({ actor: "admin", roles: [{ key: "admin", label: "관리자" }] });
    if (url.startsWith("/api/admin/auth-events")) return Response.json({
      ...events, items: [{ ...events.items[0], reason: "records_dropped.3" }] });
    if (init?.method === "PATCH") {
      bodies.push(JSON.parse(String(init.body)));
      return Response.json({ code: "PROVIDER_KEYS_BUSY", detail: "내부 문구" }, { status: 503 });
    }
    // 암호화 키가 없어도 저장한 값은 지울 수 있다.
    return Response.json({ writable: false, provider_keys: [{ ...keys[0], source: "db", status: { configured: true, hint: "0001", error: "SECRET_KEY_MISSING" } }] });
  }));
  const container = await mount();
  const button = (name: string) => [...document.querySelectorAll<HTMLButtonElement>("button")].find(item => item.textContent?.trim() === name);
  await waitFor(() => expect(button("저장한 값 지우기")).toBeDefined());
  await act(async () => { fireEvent.click(button("저장한 값 지우기")!); });
  const confirm = await waitFor(() => {
    const dialog = document.querySelector('[role="alertdialog"], [role="dialog"]');
    expect(dialog).not.toBeNull();
    return [...dialog!.querySelectorAll<HTMLButtonElement>("button")].find(item => item.textContent?.includes("지우기"))!;
  });
  await act(async () => { fireEvent.click(confirm); });
  await waitFor(() => expect(bodies).toEqual([{ provider_keys: { data_go_kr_service_key: null } }]));
  await waitFor(() => expect(document.body.textContent).toContain("다른 사람이 키를 바꾸는 중입니다."));
  expect(document.body.textContent).not.toContain("내부 문구");
  expect(container.textContent).toContain("기록 3건 생략");
  expect(container.textContent).not.toContain("records_dropped");
});

test("저장값을 읽지 못한 키는 공용 상태(읽을 수 없음·사유)로 보인다", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url.startsWith("/api/admin/me")) return Response.json({ actor: "admin", roles: [{ key: "viewer", label: "조회자" }] });
    if (url === "/api/admin/public-api-keys") return Response.json([]);
    if (url.startsWith("/api/admin/auth-events")) return Response.json(events);
    return Response.json({ writable: false, provider_keys: keys.map(item => item.key === "second_api_key"
      ? { ...item, source: "db", status: { configured: true, hint: "5678", error: "SECRET_KEY_MISSING" } } : item) });
  }));
  const container = await mount();
  await waitFor(() => expect(container.querySelector('[data-slot="secret-field"][data-state="error"]')).not.toBeNull());
  expect(container.textContent).toContain("읽을 수 없음");
  expect(container.textContent).toContain("관리 화면에서 저장");
});

test("세션 폐기 후 늦은 기록 응답이 설정과 이전 쪽을 복구하지 않는다", async () => {
  let finish!: (response: Response) => void;
  const pending = new Promise<Response>(resolve => { finish = resolve; });
  const read = vi.fn(() => pending);
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url.endsWith("/me")) return Response.json({ actor: "first", roles: [{ key: "admin" }] });
    if (url.includes("auth-events")) return read();
    return Response.json({ writable: false, provider_keys: keys });
  }));
  const container = await mount();
  await waitFor(() => expect(read).toHaveBeenCalledOnce());
  await act(async () => { window.dispatchEvent(new Event("kor-travel-forest:admin-logout")); });
  await act(async () => finish(Response.json({ ...events, next_before_id: 5 })));
  expect(container.querySelector('[data-slot="auth-event-row"]')).toBeNull();
  expect(container.querySelector('[data-slot="secret-settings-form"]')).toBeNull();
  expect(container.textContent).not.toContain("이전 기록 더 보기");
});

test.each(["focus", "pageshow"])("%s 이후 응답 전에는 기록과 편집을 숨기고 조회 역할만 복원한다", async event => {
  let finish!: (response: Response) => void;
  const pending = new Promise<Response>(resolve => { finish = resolve; });
  let checking = false;
  const request = vi.fn(async (url: string, init?: RequestInit) => {
    if (url.endsWith("/me")) return checking ? pending : Response.json({ actor: "first", roles: [{ key: "admin" }] });
    if (url.includes("auth-events")) return Response.json({ ...events, items: checking ? [] : events.items });
    return Response.json({ writable: init?.method !== "PATCH", provider_keys: keys });
  });
  vi.stubGlobal("fetch", request);
  const container = await mount();
  const form = () => container.querySelector('[data-slot="secret-settings-form"]');
  await waitFor(() => expect(form()).not.toBeNull());
  await waitFor(() => expect(container.querySelector('[data-slot="auth-event-row"]')).not.toBeNull());
  checking = true;
  await act(async () => {
    window.dispatchEvent(event === "focus" ? new Event("focus") : new PageTransitionEvent("pageshow", { persisted: true }));
  });
  expect(container.querySelector('[data-slot="auth-event-row"]')).toBeNull();
  expect(form()).toBeNull();
  await act(async () => finish(Response.json({ actor: "second", roles: [{ key: "viewer" }] })));
  await waitFor(() => expect(form()?.getAttribute("data-readonly")).toBe("true"));
  expect(container.querySelector('[data-slot="auth-event-row"]')).toBeNull();
  expect(request.mock.calls.some(([, init]) => init?.method === "PATCH")).toBe(false);
});

test.each(["active", "focus", "pageshow", "logout"])("비밀번호 제출 직전 세션 확인: %s", async event => {
  let checking = false;
  const writes: string[] = [];
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    if (init?.method === "POST" || init?.method === "PATCH") writes.push(init.method);
    if (url === "/api/auth/password") return Response.json({ version: init?.method === "POST" ? 2 : 1 });
    if (url.endsWith("/me")) return Response.json({ actor: "first", roles: [{ key: checking ? "viewer" : "admin" }] });
    if (url.includes("auth-events")) return Response.json(events);
    return Response.json({ writable: true, provider_keys: keys });
  });
  const container = await mount();
  const input = (name: string) => container.querySelector<HTMLInputElement>(`input[name="${name}"]`)!;
  await waitFor(() => expect(input("current")).not.toBeNull());
  input("current").value = "fixture-current";
  input("next").value = input("repeat").value = "fixture-replacement";
  const form = input("current").form!;
  expect(form.checkValidity()).toBe(true);
  await act(async () => {
    checking = true;
    if (event === "logout") window.dispatchEvent(new Event("kor-travel-forest:admin-logout"));
    if (event === "focus") window.dispatchEvent(new Event("focus"));
    if (event === "pageshow") window.dispatchEvent(new PageTransitionEvent("pageshow", { persisted: true }));
    // 다시 그리기 전에 같은 작업에서 제출한다. 뒤늦은 요청 취소는 전송 차단이 아니다.
    if (form.isConnected) form.requestSubmit();
  });
  expect(writes).toEqual(event === "active" ? ["POST"] : []);
  if (event !== "active") expect(input("current")).toBeNull();
});

test.each(["audit", "credentials"] as const)("전용 화면 %s은 다른 화면의 자료를 요청하지 않는다", async view => {
  const calls = stubApi(["admin"]);
  const container = await mount(view);
  const sections = () => [...container.querySelectorAll("[data-section]")].map(node => node.getAttribute("data-section"));
  await waitFor(() => expect(sections()).toEqual(view === "audit" ? ["audit"] : ["providers"]));
  await waitFor(() => expect(container.querySelector(view === "audit" ? '[data-slot="auth-event-row"]' : '[data-slot="secret-settings-form"]')).not.toBeNull());
  const urls = calls.map(call => call.url);
  expect(urls.some(url => url.startsWith("/api/admin/auth-events"))).toBe(view === "audit");
  expect(urls.includes("/api/admin/settings")).toBe(view === "credentials");
  expect(urls.includes("/api/auth/accounts")).toBe(view === "credentials");
});

test("관리자에게만 공용 외부 키 목록과 서버·브라우저 발급 선택을 보여 준다", async () => {
  const calls = stubApi(["admin"]);
  const container = await mount();
  await waitFor(() => expect(calls.some(call => call.url === "/api/admin/public-api-keys")).toBe(true));
  const section = container.querySelector('[data-slot="external-keys"]')!;
  const issue = [...section.querySelectorAll("button")].find(button => button.textContent?.includes("발급"))!;
  await act(async () => { fireEvent.click(issue); });
  await waitFor(() => expect(document.body.textContent).toContain("브라우저"));
  expect(document.body.textContent).toContain("서버");
});
