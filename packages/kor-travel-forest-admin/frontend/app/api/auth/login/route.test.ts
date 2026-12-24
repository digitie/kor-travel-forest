import { pbkdf2Sync, randomBytes } from "node:crypto";
import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { SESSION_AUDIENCE } from "@/lib/session";
import { POST } from "./route";

function hashOf(password: string, iterations = 100_000) {
  const salt = randomBytes(16);
  const digest = pbkdf2Sync(password, salt, iterations, 32, "sha256");
  return ["pbkdf2_sha256", iterations, salt.toString("base64url"), digest.toString("base64url")].join("$");
}

/** 시험끼리 실패 횟수가 섞이지 않게 공용 메모리 저장소를 비운다. */
function resetLoginLimit() {
  const root = globalThis as unknown as Record<symbol, Map<string, unknown> | undefined>;
  for (const scope of ["client", "shared"]) root[Symbol.for(`kor-travel.admin-login-limit:${SESSION_AUDIENCE}:${scope}`)]?.clear();
}

function request(body: object, client?: string) {
  const headers = { origin: "http://forest.test", "content-type": "application/json", ...(client ? { "x-forwarded-for": client } : {}) };
  return new NextRequest("http://forest.test/api/auth/login", { method: "POST", headers, body: JSON.stringify(body) });
}

beforeEach(() => {
  vi.stubEnv("FOREST_UI_USER", "admin");
  vi.stubEnv("FOREST_UI_PASSWORD", hashOf("correct"));
  vi.stubEnv("FOREST_UI_SESSION_SECRET", "s".repeat(32));
  vi.stubEnv("FOREST_UI_PUBLIC_ORIGINS", undefined);
  vi.stubEnv("FOREST_UI_PUBLIC_ORIGIN", "http://forest.test");
});
afterEach(() => {
  resetLoginLimit();
  vi.restoreAllMocks();
  vi.unstubAllEnvs();
});

describe("POST /api/auth/login", () => {
  it("너무 큰 본문은 실패로 세지 않고, 같은 주소의 실패가 쌓이면 막는다", async () => {
    vi.stubEnv("FOREST_UI_TRUSTED_PROXY_HOPS", "1");
    const fromClient = (body: object) => {
      const attempt = request(body);
      attempt.headers.set("x-forwarded-for", "192.0.2.1");
      return attempt;
    };
    const credentials = { username: "admin", password: "correct" };
    const invalid = fromClient({ ...credentials, padding: "x".repeat(1_048_576) });
    expect((await POST(invalid)).status).toBe(413);
    for (let i = 0; i < 5; i++) expect((await POST(fromClient({ ...credentials, password: "wrong" }))).status).toBe(401);
    expect((await POST(fromClient(credentials))).status).toBe(429);
    // 실패는 계정마다 세므로 다른 계정의 로그인을 막지 않는다.
    expect((await POST(fromClient({ username: "other", password: "wrong" }))).status).toBe(401);
  });
  it.each([undefined, "false"])("프록시 설정이 %s여도 반복된 실패를 제한하고 전달된 주소로 피할 수 없다", async trust => {
    vi.stubEnv("FOREST_UI_TRUST_PROXY", trust);
    const login = (password: string, index: number) => {
      const attempt = request({ username: "admin", password });
      attempt.headers.set("x-forwarded-for", `192.0.2.${index}`);
      return POST(attempt);
    };
    const statuses: number[] = [];
    for (let index = 0; index < 25; index += 1) statuses.push((await login("wrong", index)).status);
    expect(statuses.filter(status => status === 401)).toHaveLength(20);
    const blocked = await login("correct", 99);
    expect(blocked.status).toBe(429);
    expect(Number(blocked.headers.get("retry-after"))).toBeLessThanOrEqual(60);
  });
  it("origin, credentials, local redirect, HttpOnly session을 함께 확인한다", async () => {
    const response = await POST(request({ username: "admin", password: "correct", next: "https://bad.example" }));
    expect(response.status).toBe(200); expect((await response.json()).next).toBe("/");
    expect(response.headers.get("set-cookie")).toContain("HttpOnly");
  });
  it("성공·실패 로그인을 기록하고 기록 API 오류로 로그인을 막지 않는다", async () => {
    vi.stubEnv("FOREST_ADMIN_WRITE_TOKEN", "t".repeat(40));
    vi.spyOn(console, "warn").mockImplementation(() => undefined);
    // 실패 기록은 주소마다 1분에 20건까지다. 앞 시험과 섞이지 않게 다른 주소를 쓴다.
    vi.stubEnv("FOREST_UI_TRUSTED_PROXY_HOPS", "1");
    const fetchMock = vi.fn(async () => new Response("{}", { status: 503 }));
    vi.stubGlobal("fetch", fetchMock);
    expect((await POST(request({ username: "admin", password: "wrong" }, "192.0.2.50"))).status).toBe(401);
    expect((await POST(request({ username: "admin", password: "correct" }, "192.0.2.50"))).status).toBe(200);
    const bodies = fetchMock.mock.calls.map(call => JSON.parse(String((call as unknown as [URL, RequestInit])[1].body)));
    expect(bodies).toEqual([
      { type: "login", outcome: "failure", username: "admin", reason: "invalid_credentials", client: "192.0.2.50" },
      { type: "login", outcome: "success", username: "admin", reason: null, client: "192.0.2.50" },
    ]);
    expect(JSON.stringify(bodies)).not.toContain("correct");
    vi.unstubAllGlobals();
  });
  it("설정된 관리자 이름이 아닌 입력 아이디는 기록하지 않는다", async () => {
    vi.stubEnv("FOREST_ADMIN_WRITE_TOKEN", "t".repeat(40));
    vi.stubEnv("FOREST_UI_TRUSTED_PROXY_HOPS", "1");
    const fetchMock = vi.fn(async () => new Response("{}", { status: 201 }));
    vi.stubGlobal("fetch", fetchMock);
    expect((await POST(request({ username: "s3cret-typed-in-id", password: "wrong" }, "192.0.2.51"))).status).toBe(401);
    const body = JSON.parse(String((fetchMock.mock.calls[0] as unknown as [URL, RequestInit])[1].body));
    expect(body).toMatchObject({ type: "login", outcome: "failure", username: "다른 아이디", reason: "invalid_credentials" });
    vi.unstubAllGlobals();
  });
  it("다른 origin과 잘못된 암호를 거부한다", async () => {
    expect((await POST(new NextRequest("http://forest.test/api/auth/login", { method: "POST", headers: { origin: "https://bad.example", "content-type": "application/json" }, body: "{}" }))).status).toBe(403);
    expect((await POST(request({ username: "admin", password: "wrong" }))).status).toBe(401);
  });
  it("공용 해시 설정에서는 원래 암호와 올바른 관리자 이름만 허용한다", async () => {
    const input = randomBytes(24).toString("base64url");
    const encoded = hashOf(input);
    vi.stubEnv("FOREST_UI_PASSWORD", encoded);
    const response = await POST(request({ username: "admin", password: input }));
    expect(response.status).toBe(200);
    expect(response.headers.get("set-cookie")).toContain("HttpOnly");
    expect((await POST(request({ username: "other", password: input }))).status).toBe(401);
    expect((await POST(request({ username: "admin", password: encoded }))).status).toBe(401);
  });
  it("같은 주소의 동시 요청은 하나씩만 해시를 검증한다", async () => {
    vi.stubEnv("FOREST_UI_TRUST_PROXY", "true");
    const input = randomBytes(24).toString("base64url");
    vi.stubEnv("FOREST_UI_PASSWORD", hashOf(input));
    const derive = vi.spyOn(crypto.subtle, "deriveBits");
    const login = (client: string, password: string) => {
      const attempt = request({ username: "admin", password });
      attempt.headers.set("x-forwarded-for", client);
      return POST(attempt);
    };
    const client = "192.0.2.1";
    expect((await login(client, "wrong")).status).toBe(401);
    const burst = await Promise.all(Array.from({ length: 7 }, () => login(client, "wrong")));
    expect(burst.map(response => response.status).sort()).toEqual([401, 429, 429, 429, 429, 429, 429]);
    expect(burst.every(response => !response.headers.has("set-cookie"))).toBe(true);
    for (let index = 0; index < 3; index += 1) expect((await login(client, "wrong")).status).toBe(401);
    expect((await login(client, input)).status).toBe(429);
    expect(derive).toHaveBeenCalledTimes(5);
    const other = await login("192.0.2.2", input);
    expect(other.status).toBe(200);
    expect(other.headers.get("set-cookie")).toContain("HttpOnly");
  });
  it.each([["", "true"], ["0", "true"]])("새 프록시 설정이 비었을 때만 옛 이름을 읽는다(%s)", async (hops, legacy) => {
    vi.stubEnv("FOREST_UI_TRUSTED_PROXY_HOPS", hops);
    vi.stubEnv("FOREST_UI_TRUST_PROXY", legacy);
    vi.stubEnv("FOREST_ADMIN_WRITE_TOKEN", "t".repeat(40));
    const fetchMock = vi.fn(async () => new Response("{}", { status: 201 }));
    vi.stubGlobal("fetch", fetchMock);
    const attempt = request({ username: "admin", password: "correct" });
    attempt.headers.set("x-forwarded-for", "192.0.2.1");
    expect((await POST(attempt)).status).toBe(200);
    const [target, init] = fetchMock.mock.calls[0] as unknown as [URL, RequestInit];
    expect(target.pathname).toBe("/v1/admin/auth-events");
    expect(new Headers(init.headers).get("x-forest-admin-token")).toBe("t".repeat(40));
    expect(JSON.parse(String(init.body)).client).toBe(hops === "0" ? null : "192.0.2.1");
    vi.unstubAllGlobals();
  });
  it.each(["pbkdf2_sha256$invalid", "plain-password"])("해시가 아닌 설정(%s)을 원문으로 대조하지 않고 세션을 발급하지 않는다", async (invalid) => {
    vi.stubEnv("FOREST_UI_PASSWORD", invalid);
    const response = await POST(request({ username: "admin", password: invalid }));
    expect(response.status).toBe(503);
    expect(response.headers.has("set-cookie")).toBe(false);
  });
});
