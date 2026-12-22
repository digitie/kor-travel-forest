import { NextRequest } from "next/server";
import { describe, expect, it } from "vitest";
import { isAllowedOrigin } from "./origin";

function request(origin = "https://forest.test") {
  return new NextRequest("https://forest.test/api/auth/login", { headers: { origin } });
}

describe("관리자 요청의 허용 출처", () => {
  it("명시한 기본 포트와 경로 없는 출처만 대조한다", () => {
    expect(isAllowedOrigin(request(), "https://other.test, https://FOREST.test:443/")).toBe(true);
    expect(isAllowedOrigin(request("https://forest.test:8443"), "https://forest.test")).toBe(false);
    expect(isAllowedOrigin(request("http://[::1]:3000"), "http://[::1]:3000")).toBe(true);
  });
  it.each([
    "https://forest.test?", "https://forest.test#", "https://forest.test/auth/..",
    "https://@forest.test", "https://forest.test:0", "https://*.test", "https://bad..test",
    "https://127.1", "https://forest.test:", "file:///", "null",
  ])("잘못된 출처 %s를 설정해도 개발용 동일 출처로 우회하지 않는다", origin => {
    expect(isAllowedOrigin(request(), origin)).toBe(false);
    expect(isAllowedOrigin(request(origin), "https://forest.test")).toBe(false);
  });
});
