import { afterEach, describe, expect, it, vi } from "vitest";

import { attemptLogin, CLIENT_LIMIT, loginClientKey, loginRetryAfter, resetLoginRateLimitForTests, SHARED_LIMIT } from "./rate-limit";

afterEach(() => { resetLoginRateLimitForTests(); vi.unstubAllEnvs(); vi.useRealTimers(); });

const fail = async (client: string | null, times: number) => {
  for (let index = 0; index < times; index += 1) await attemptLogin(client, async () => "invalid");
};

describe("로그인 시도 제한", () => {
  it("주소를 믿으면 주소마다 따로 센다", async () => {
    vi.useFakeTimers();
    await fail("192.0.2.1", CLIENT_LIMIT.limit);
    expect(await loginRetryAfter("192.0.2.1")).toBe(600);
    expect(await loginRetryAfter("192.0.2.2")).toBeNull();
    expect(await loginRetryAfter(null)).toBeNull();
    vi.advanceTimersByTime(CLIENT_LIMIT.windowSeconds * 1000);
    expect(await loginRetryAfter("192.0.2.1")).toBeNull();
  });
  it("주소를 믿지 못하면 전체를 하나로 막고 1분 안에 풀린다", async () => {
    vi.useFakeTimers();
    await fail(null, SHARED_LIMIT.limit - 1);
    expect(await loginRetryAfter(null)).toBeNull();
    await fail(null, 1);
    const verify = vi.fn(async () => "ok" as const);
    expect(await attemptLogin(null, verify)).toMatchObject({ outcome: "limited" });
    expect(verify).not.toHaveBeenCalled();
    expect(await loginRetryAfter(null)).toBeLessThanOrEqual(60);
    vi.advanceTimersByTime(60_000);
    expect(await attemptLogin(null, verify)).toEqual({ outcome: "ok" });
  });
  it("성공하면 실패 횟수를 지운다", async () => {
    await fail("192.0.2.1", CLIENT_LIMIT.limit - 1);
    await attemptLogin("192.0.2.1", async () => "ok");
    await fail("192.0.2.1", CLIENT_LIMIT.limit - 1);
    expect(await loginRetryAfter("192.0.2.1")).toBeNull();
  });
  it.each([undefined, "", "false", "0", "typo"])("프록시 설정이 %s면 전달된 주소를 쓰지 않는다", value => {
    vi.stubEnv("FOREST_UI_TRUST_PROXY", value);
    expect(loginClientKey(new Headers({ "x-forwarded-for": "192.0.2.1", "x-real-ip": "192.0.2.1" }))).toBeNull();
  });
  it("프록시를 믿으면 프록시가 덧붙인 마지막 주소를 쓴다", () => {
    vi.stubEnv("FOREST_UI_TRUST_PROXY", "true");
    expect(loginClientKey(new Headers({ "x-forwarded-for": "198.51.100.9, 192.0.2.1" }))).toBe("192.0.2.1");
    expect(loginClientKey(new Headers())).toBeNull();
  });
});
