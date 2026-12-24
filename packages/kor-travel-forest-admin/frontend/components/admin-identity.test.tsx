// SPDX-License-Identifier: GPL-3.0-or-later
import { renderToStaticMarkup } from "react-dom/server";
import { expect, test, vi } from "vitest";

import { metadata } from "@/app/page";
import PasswordPage from "@/app/password/page";
import { AdminShell } from "./admin-shell";
import { LoginForm } from "./login-form";

vi.mock("next/navigation", () => ({ usePathname: () => "/", useRouter: () => ({}) }));

test.each([
  ["로그인", <LoginForm key="login" nextPath="/" />],
  ["첫 비밀번호", <PasswordPage key="password" />],
  ["메뉴", <AdminShell key="shell"><p>본문</p></AdminShell>],
])("%s 화면은 숲의 색과 이름을 쓴다", (_, screen) => {
  const html = renderToStaticMarkup(screen);
  expect([...html.matchAll(/data-kt-service="([^"]*)"/g)].map(match => match[1])).toContain("forest");
  expect(html).toContain(">숲·산<");
  expect(html).not.toContain("kor-travel-forest");
});

test("첫 화면의 문서 제목은 홈으로 시작한다", () => {
  expect(JSON.stringify(metadata.title)).toContain("홈 · kor-travel-forest admin");
});
