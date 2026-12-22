import { afterEach, describe, expect, it, vi } from "vitest";

import { recordAdminAuthEvent, resetAuthEventLimitsForTests, shouldRecordFailure } from "./admin-auth-events";

const TOKEN = "t".repeat(40);

afterEach(() => {
  resetAuthEventLimitsForTests();
  vi.restoreAllMocks();
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe("recordAdminAuthEvent", () => {
  it("관리자 토큰으로 API 내부 주소에 기록하고 제어 문자를 지운다", async () => {
    vi.stubEnv("FOREST_ADMIN_WRITE_TOKEN", TOKEN);
    vi.stubEnv("FOREST_API_INTERNAL_URL", "http://api.internal:12302");
    const fetchMock = vi.fn(async () => new Response("{}", { status: 201 }));
    vi.stubGlobal("fetch", fetchMock);
    await recordAdminAuthEvent({ type: "login", outcome: "failure", username: "ad\nmin", reason: "invalid_credentials", client: "192.0.2.1" });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [target, init] = fetchMock.mock.calls[0] as unknown as [URL, RequestInit];
    expect(String(target)).toBe("http://api.internal:12302/v1/admin/auth-events");
    expect(init.method).toBe("POST");
    expect(new Headers(init.headers).get("x-forest-admin-token")).toBe(TOKEN);
    expect(JSON.parse(String(init.body))).toEqual({ type: "login", outcome: "failure", username: "admin", reason: "invalid_credentials", client: "192.0.2.1" });
  });

  it("토큰이 없으면 호출하지 않고, API 실패·연결 오류는 삼킨다", async () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
    const fetchMock = vi.fn(async () => new Response("{}", { status: 500 }));
    vi.stubGlobal("fetch", fetchMock);
    vi.stubEnv("FOREST_ADMIN_WRITE_TOKEN", "");
    await expect(recordAdminAuthEvent({ type: "logout", outcome: "success" })).resolves.toBeUndefined();
    expect(fetchMock).not.toHaveBeenCalled();
    vi.stubEnv("FOREST_ADMIN_WRITE_TOKEN", TOKEN);
    await expect(recordAdminAuthEvent({ type: "logout", outcome: "success" })).resolves.toBeUndefined();
    fetchMock.mockRejectedValueOnce(new TypeError("fetch failed"));
    await expect(recordAdminAuthEvent({ type: "logout", outcome: "success" })).resolves.toBeUndefined();
    expect(warn).toHaveBeenCalledTimes(2);
    expect(warn.mock.calls.flat().join(" ")).not.toContain(TOKEN);
  });
});

describe("실패 기록 상한", () => {
  it("창마다 실패는 20건, 시도 초과는 1건만 남기고 성공은 늘 남긴다", async () => {
    const now = 1_000_000;
    expect(Array.from({ length: 25 }, () => shouldRecordFailure("invalid_credentials", now)).filter(Boolean)).toHaveLength(20);
    expect([shouldRecordFailure("rate_limited", now), shouldRecordFailure("rate_limited", now + 1)]).toEqual([true, false]);
    expect(shouldRecordFailure("invalid_credentials", now + 60_000)).toBe(true);
    vi.stubEnv("FOREST_ADMIN_WRITE_TOKEN", TOKEN);
    const fetchMock = vi.fn(async () => new Response("{}", { status: 201 }));
    vi.stubGlobal("fetch", fetchMock);
    resetAuthEventLimitsForTests();
    for (let i = 0; i < 3; i += 1) await recordAdminAuthEvent({ type: "login", outcome: "failure", reason: "rate_limited" });
    for (let i = 0; i < 3; i += 1) await recordAdminAuthEvent({ type: "login", outcome: "success", username: "admin" });
    expect(fetchMock).toHaveBeenCalledTimes(4);
  });
});
