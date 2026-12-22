import { afterEach, describe, expect, it } from "vitest";

import { clearFailedLogins, loginClientKey, loginRateLimited, recordFailedLogin, resetLoginRateLimitForTests, verifyLoginAttempt } from "./rate-limit";

afterEach(resetLoginRateLimitForTests);

describe("로그인 rate limit", () => {
  it("10분 창에서 다섯 번 실패한 뒤 요청을 제한한다", () => {
    for (let index = 0; index < 5; index += 1) recordFailedLogin("client", 1000);
    expect(loginRateLimited("client", 1001)).toBe(true);
    expect(loginRateLimited("client", 1000 + 10 * 60 * 1000)).toBe(false);
  });
  it("성공하면 같은 client의 실패 횟수를 지운다", () => {
    recordFailedLogin("client"); clearFailedLogins("client");
    expect(loginRateLimited("client")).toBe(false);
  });
  it("성공으로 실패 기록을 지워도 다른 검증의 자리는 유지하며 예외 뒤에는 반환한다", async () => {
    let release!: (valid: boolean) => void;
    const gate = new Promise<boolean>(resolve => { release = resolve; });
    const pending = Array.from({ length: 4 }, () => verifyLoginAttempt("client", () => gate));
    expect(await verifyLoginAttempt("client", async () => true)).toBe(true);
    await expect(verifyLoginAttempt("client", async () => { throw new Error("검증 중단"); }))
      .rejects.toThrow("검증 중단");
    expect(loginRateLimited("client")).toBe(false);
    pending.push(verifyLoginAttempt("client", () => gate));
    expect(loginRateLimited("client")).toBe(true);
    expect(await verifyLoginAttempt("client", async () => true)).toBeNull();
    expect(await verifyLoginAttempt(null, async () => true)).toBe(true);
    release(true);
    await Promise.all(pending);
    expect(loginRateLimited("client")).toBe(false);
  });
  it("신뢰된 proxy가 없으면 전체 관리자가 공유하는 제한 키를 만들지 않는다", () => {
    expect(loginClientKey(new Headers())).toBeNull();
    recordFailedLogin(null);
    expect(loginRateLimited(null)).toBe(false);
  });
});
