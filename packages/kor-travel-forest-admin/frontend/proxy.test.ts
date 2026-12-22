import { NextRequest } from "next/server";
import { expect, it } from "vitest";
import { proxy } from "./proxy";

it("쿠키가 없는 화면 요청은 원래 주소를 담아 로그인으로 보낸다", () => {
  const result = proxy(new NextRequest("https://forest.test/forests/recreation?q=숲"));
  expect(result.status).toBe(307);
  const location = new URL(result.headers.get("location")!);
  expect(location.pathname).toBe("/login");
  expect(location.searchParams.get("next")).toBe("/forests/recreation?q=%EC%88%B2");
});

it("세션 쿠키가 있거나 로그인·API·정적 파일이면 그대로 넘긴다", () => {
  const cookie = "kor_travel_forest_admin_session=value";
  expect(proxy(new NextRequest("https://forest.test/", { headers: { cookie } })).headers.get("x-middleware-next")).toBe("1");
  for (const path of ["/login", "/api/auth/login", "/_next/static/test.js"])
    expect(proxy(new NextRequest(`https://forest.test${path}`)).headers.get("x-middleware-next")).toBe("1");
});
