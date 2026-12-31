// @vitest-environment jsdom
import { createHash, webcrypto } from "node:crypto";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { checkSession, startLogin } from "./map-auth";

const ticket = "c".repeat(43);
const slot = "forest.map-login";
const target = "https://accounts.google.com/o/oauth2/v2/auth?state=example";
const data = { authenticated: true, remember_me: false };
const pending = { verifier: "v".repeat(43), path: "/?trail=forest&course=1", at: Date.now() };
const send = vi.hoisted(() => {
  const stub = vi.fn();
  vi.stubGlobal("fetch", stub);
  return stub;
});

beforeEach(() => {
  vi.stubGlobal("crypto", webcrypto);
  history.replaceState({}, "", "/?trail=forest&course=1");
});
afterEach(() => {
  sessionStorage.clear();
  send.mockReset();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

it.each([true, false])("Google 시작 요청과 탭 저장소를 분리하고 S256을 사용한다 (유지 %s)", async remember => {
  send.mockResolvedValue(Response.json({ authorize_url: target }));
  expect(await startLogin(remember)).toBe(target);
  const saved = JSON.parse(sessionStorage.getItem(slot)!);
  expect(saved.verifier).toMatch(/^[\w-]{43}$/);
  expect(saved.path).toBe(pending.path);
  const [url, init] = send.mock.calls[0];
  expect(url).toBe("/map-auth/forest/start");
  expect(init).toMatchObject({ method: "POST", mode: "same-origin", credentials: "same-origin", cache: "no-store", redirect: "error" });
  expect(JSON.parse(init.body)).toEqual({
    code_challenge: createHash("sha256").update(saved.verifier).digest("base64url"), remember_me: remember,
  });
  expect(localStorage.length).toBe(0);
});

it.each(["https://accounts.google.com.example.test/", "http://accounts.google.com/", "https://a@accounts.google.com/",
  "https://accounts.google.com:444/", "javascript:alert(1)", "/"])("Google 외 로그인 주소 거절 %s", async url => {
  send.mockResolvedValue(Response.json({ authorize_url: url }));
  await expect(startLogin(true)).rejects.toThrow();
  expect(sessionStorage.getItem(slot)).toBeNull();
});

it("콜백을 즉시 지우고 한 번만 교환하며 쿠키를 다시 확인한다", async () => {
  history.replaceState({}, "", "/#map_code=" + ticket);
  sessionStorage.setItem(slot, JSON.stringify(pending));
  send.mockImplementationOnce(async () => {
    expect(location.hash).toBe("");
    expect(sessionStorage.getItem(slot)).toBeNull();
    return Response.json(data);
  }).mockResolvedValueOnce(Response.json(data));
  await expect(checkSession()).resolves.toBe("active");
  expect(location.pathname + location.search).toBe(pending.path);
  const [path, init] = send.mock.calls[0];
  expect(path).toBe("/map-auth/forest/exchange");
  expect(JSON.parse(init.body)).toEqual({ code: ticket, code_verifier: pending.verifier });
  expect(send.mock.calls[1][0]).toBe("/map-auth/forest/session");
  history.replaceState({}, "", "/#map_code=" + ticket);
  await expect(checkSession()).resolves.toBe("denied");
  expect(send).toHaveBeenCalledTimes(2);
});

it.each(["#map_code=short", "#map_error=denied", "#map_code=", "#map_code=a&map_code=b", "#map_error=denied&map_code=a"])(
  "거절·모호한 콜백을 버리고 자동 재시작하지 않는다 %s", async hash => {
    history.replaceState({}, "", "/" + hash);
    sessionStorage.setItem(slot, JSON.stringify(pending));
    await expect(checkSession()).resolves.toBe("denied");
    expect(location.hash).toBe("");
    expect(sessionStorage.getItem(slot)).toBeNull();
    expect(send).not.toHaveBeenCalled();
  });

it.each(["//example.test/", "/\\example.test/", "https://example.test/", "/map-auth/forest/start", "/#map_code=repeat"])(
  "조작한 복귀 주소를 사용하지 않는다 %s", async path => {
    history.replaceState({}, "", "/#map_code=" + ticket);
    sessionStorage.setItem(slot, JSON.stringify({ ...pending, path }));
    send.mockResolvedValueOnce(Response.json(data)).mockResolvedValueOnce(new Response(null, { status: 401 }));
    await expect(checkSession()).resolves.toBe("guest");
    expect(location.href).toBe(location.origin + "/");
  });

it("만료된 콜백은 교환하지 않는다", async () => {
  history.replaceState({}, "", "/#map_code=" + ticket);
  sessionStorage.setItem(slot, JSON.stringify({ ...pending, at: 0 }));
  await expect(checkSession()).resolves.toBe("denied");
  expect(send).not.toHaveBeenCalled();
});

it("세션 응답의 실패나 불완전한 성공은 지도를 열지 않는다", async () => {
  send.mockResolvedValueOnce(new Response(null, { status: 503 })).mockResolvedValueOnce(Response.json({ authenticated: true }));
  await expect(checkSession()).resolves.toBe("unavailable");
  await expect(checkSession()).resolves.toBe("unavailable");
});
