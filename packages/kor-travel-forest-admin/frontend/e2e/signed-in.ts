import type { Page } from "@playwright/test";
import { loginPassword, requireLoginPassword } from "./login-password";

type Cookies = Awaited<ReturnType<ReturnType<Page["context"]>["cookies"]>>;
const sessions = new Map<string, Promise<Cookies>>();

async function login(page: Page, origin: string): Promise<Cookies> {
  // 화면이 아니라 context의 요청이라 시험이 건 page.route 모의를 지나지 않는다.
  const post = () => page.context().request.post(origin + "/api/auth/login", {
    headers: { origin }, maxRedirects: 0,
    data: { username: process.env.E2E_FOREST_UI_USER ?? "admin", password: loginPassword },
  });
  let response = await post();
  // 비밀번호 확인은 한 번에 하나씩 한다. 다른 worker가 로그인하는 중이면 "1초 뒤"라고 답한다.
  for (let left = 10; left > 0 && response.status() === 429 && response.headers()["retry-after"] === "1"; left -= 1) {
    await page.waitForTimeout(1000);
    response = await post();
  }
  const cookies = await page.context().cookies(origin);
  if (!cookies.length) throw new Error(`격리 시험의 로그인이 실패했습니다(${response.status()}).`);
  return cookies;
}

/** 실제로 로그인한 세션을 넣는다. 화면은 쿠키의 서명을 확인하므로 지어낸 값은 통하지 않는다. worker마다 한 번만 로그인한다. */
export async function signIn(page: Page, origin: string): Promise<void> {
  requireLoginPassword();
  const session = sessions.get(origin) ?? login(page, origin);
  sessions.set(origin, session);
  await page.context().addCookies(await session);
}
