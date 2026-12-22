import { pbkdf2Sync, randomBytes } from "node:crypto";
import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { resetAuthEventLimitsForTests } from "@/lib/admin-auth-events";
import { resetLoginRateLimitForTests } from "@/lib/rate-limit";
import { POST } from "./route";

function request(body: object) { return new NextRequest("http://forest.test/api/auth/login", { method: "POST", headers: { origin: "http://forest.test", "content-type": "application/json" }, body: JSON.stringify(body) }); }

beforeEach(() => {
  vi.stubEnv("FOREST_UI_USER", "admin");
  vi.stubEnv("FOREST_UI_PASSWORD", "correct");
  vi.stubEnv("FOREST_UI_SESSION_SECRET", "s".repeat(32));
  vi.stubEnv("FOREST_UI_PUBLIC_ORIGINS", undefined);
  vi.stubEnv("FOREST_UI_PUBLIC_ORIGIN", "http://forest.test");
});
afterEach(() => {
  resetLoginRateLimitForTests();
  resetAuthEventLimitsForTests();
  vi.restoreAllMocks();
  vi.unstubAllEnvs();
});

describe("POST /api/auth/login", () => {
  it("상한 초과도 잘못된 로그인으로 집계하고 제한에 도달하면 본문을 읽지 않는다", async () => {
    vi.stubEnv("FOREST_UI_TRUST_PROXY", "true");
    const fromClient = (body: object) => {
      const attempt = request(body);
      attempt.headers.set("x-forwarded-for", "192.0.2.1");
      return attempt;
    };
    const credentials = { username: "admin", password: "correct" };
    const invalid = fromClient({ ...credentials, padding: "x".repeat(1_048_576) });
    expect((await POST(invalid)).status).toBe(401);
    for (let i = 0; i < 4; i++) expect((await POST(fromClient({}))).status).toBe(401);
    const blocked = fromClient(credentials);
    expect((await POST(blocked)).status).toBe(429);
    expect(blocked.bodyUsed).toBe(false);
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
    const fetchMock = vi.fn(async () => new Response("{}", { status: 503 }));
    vi.stubGlobal("fetch", fetchMock);
    expect((await POST(request({ username: "admin", password: "wrong" }))).status).toBe(401);
    expect((await POST(request({ username: "admin", password: "correct" }))).status).toBe(200);
    const bodies = fetchMock.mock.calls.map(call => JSON.parse(String((call as unknown as [URL, RequestInit])[1].body)));
    expect(bodies).toEqual([
      { type: "login", outcome: "failure", username: "admin", reason: "invalid_credentials", client: null },
      { type: "login", outcome: "success", username: "admin", reason: null, client: null },
    ]);
    expect(JSON.stringify(bodies)).not.toContain("correct");
    vi.unstubAllGlobals();
  });
  it("설정된 관리자 이름이 아닌 입력 아이디는 기록하지 않는다", async () => {
    vi.stubEnv("FOREST_ADMIN_WRITE_TOKEN", "t".repeat(40));
    const fetchMock = vi.fn(async () => new Response("{}", { status: 201 }));
    vi.stubGlobal("fetch", fetchMock);
    expect((await POST(request({ username: "s3cret-typed-in-id", password: "wrong" }))).status).toBe(401);
    const body = JSON.parse(String((fetchMock.mock.calls[0] as unknown as [URL, RequestInit])[1].body));
    expect(body).toMatchObject({ type: "login", outcome: "failure", username: null, reason: "invalid_credentials" });
    vi.unstubAllGlobals();
  });
  it("다른 origin과 잘못된 암호를 거부한다", async () => {
    expect((await POST(new NextRequest("http://forest.test/api/auth/login", { method: "POST", headers: { origin: "https://bad.example", "content-type": "application/json" }, body: "{}" }))).status).toBe(403);
    expect((await POST(request({ username: "admin", password: "wrong" }))).status).toBe(401);
  });
  it("공용 해시 설정에서는 원래 암호와 올바른 관리자 이름만 허용한다", async () => {
    const salt = randomBytes(16);
    const input = randomBytes(24).toString("base64url");
    const digest = pbkdf2Sync(input, salt, 100_000, 32, "sha256");
    const encoded = ["pbkdf2_sha256", 100_000, salt.toString("base64url"), digest.toString("base64url")].join("$");
    vi.stubEnv("FOREST_UI_PASSWORD", encoded);
    const response = await POST(request({ username: "admin", password: input }));
    expect(response.status).toBe(200);
    expect(response.headers.get("set-cookie")).toContain("HttpOnly");
    expect((await POST(request({ username: "other", password: input }))).status).toBe(401);
    expect((await POST(request({ username: "admin", password: encoded }))).status).toBe(401);
  });
  it("같은 주소의 동시 요청은 하나씩만 해시를 검증한다", async () => {
    vi.stubEnv("FOREST_UI_TRUST_PROXY", "true");
    const salt = randomBytes(16);
    const input = randomBytes(24).toString("base64url");
    const digest = pbkdf2Sync(input, salt, 100_000, 32, "sha256");
    vi.stubEnv("FOREST_UI_PASSWORD", ["pbkdf2_sha256", 100_000, salt.toString("base64url"), digest.toString("base64url")].join("$"));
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
  it("잘못된 해시를 평문으로 대조하지 않고 세션을 발급하지 않는다", async () => {
    const invalid = "pbkdf2_sha256$invalid";
    vi.stubEnv("FOREST_UI_PASSWORD", invalid);
    const response = await POST(request({ username: "admin", password: invalid }));
    expect(response.status).toBe(401);
    expect(response.headers.has("set-cookie")).toBe(false);
  });
});
