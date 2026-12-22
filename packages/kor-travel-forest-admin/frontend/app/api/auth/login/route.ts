import { adminPasswordRotation } from "@/lib/password-rotation";
import { readBoundedJsonObject } from "@kor-travel/ui/admin-request";
import { verifyAdminPassword } from "@kor-travel/ui/admin-password";
import { NextRequest, NextResponse } from "next/server";

import { recordAdminAuthEvent } from "@/lib/admin-auth-events";
import { isAllowedOrigin } from "@/lib/origin";
import { sanitizeLocalPath } from "@/lib/navigation";
import { attemptLogin, loginClientKey, loginRetryAfter } from "@/lib/rate-limit";
import { SESSION_COOKIE, SESSION_MAX_AGE, adminUsername, configuredPassword, createSessionValue, loginIsConfigured } from "@/lib/session";

function equal(left: string, right: string) {
  const a = new TextEncoder().encode(left); const b = new TextEncoder().encode(right); let difference = a.length ^ b.length;
  for (let index = 0; index < Math.max(a.length, b.length); index += 1) difference |= (a[index % a.length] ?? 0) ^ (b[index % b.length] ?? 0);
  return difference === 0;
}

async function passwordMatches(password: string) {
  if (process.env.FOREST_UI_PASSWORD_DB !== undefined) {
    return adminPasswordRotation().verify(password);
  }
  const configured = configuredPassword();
  // 기존 필수 설정 안에서 해시 형식을 구분한다. 손상된 해시 자체를 암호로 허용하지 않는다.
  if (configured.startsWith("pbkdf2_sha256$")) {
    return password.length > 0 && verifyAdminPassword(password, configured);
  }
  return equal(password, configured);
}

export async function POST(request: NextRequest) {
  if (!isAllowedOrigin(request)) return NextResponse.json({ detail: "허용되지 않은 요청입니다." }, { status: 403 });
  const key = loginClientKey(request.headers);
  // 로그인 기록(설정 > 로그인 기록). 기록 실패는 로그만 남기고 로그인 결과를 바꾸지 않는다. 비밀번호는 보내지 않는다.
  const record = (outcome: "success" | "failure", username: string | null, reason?: string) =>
    recordAdminAuthEvent({ type: "login", outcome, username, reason: reason ?? null, client: key });
  if (!loginIsConfigured()) {
    await record("failure", null, "not_configured");
    return NextResponse.json({ detail: "로그인 환경변수가 안전하게 설정되지 않았습니다." }, { status: 503 });
  }
  const tooManyAttempts = async (username: string | null, retryAfter: number) => {
    await record("failure", username, "rate_limited");
    return NextResponse.json({ detail: "로그인 시도가 너무 많습니다. 잠시 후 다시 시도하세요." }, { status: 429, headers: { "Retry-After": String(retryAfter) } });
  };
  const blockedFor = await loginRetryAfter(key);
  if (blockedFor) return tooManyAttempts(null, blockedFor);
  // 본문 실패도 같은 검증·실패 횟수·감사 경로를 거친다.
  const parsed = await readBoundedJsonObject(request, 1_048_576);
  const body = parsed.ok ? parsed.value : null;
  const username = typeof body?.username === "string" ? body.username : ""; const password = typeof body?.password === "string" ? body.password : "";
  const result = await attemptLogin(key, async () => {
    const validPassword = await passwordMatches(password);
    return equal(username, adminUsername()) && validPassword ? "ok" : "invalid";
  });
  if (result.outcome === "misconfigured" || result.outcome === "unavailable") {
    await record("failure", null, "not_configured");
    return NextResponse.json({ detail: "인증 저장소를 확인할 수 없습니다." }, { status: 503 });
  }
  if (result.outcome === "limited") return tooManyAttempts(equal(username, adminUsername()) ? adminUsername() : null, result.retryAfterSeconds);
  if (result.outcome !== "ok") {
    // 입력한 아이디는 설정된 관리자 이름과 같을 때만 남긴다 — 아이디 칸에 잘못 넣은 비밀번호를 저장하지 않는다.
    await record("failure", equal(username, adminUsername()) ? adminUsername() : null, "invalid_credentials");
    return NextResponse.json({ detail: "아이디 또는 비밀번호가 올바르지 않습니다." }, { status: 401 });
  }
  await record("success", adminUsername());
  const next = sanitizeLocalPath(body?.next); const response = NextResponse.json({ next });
  response.cookies.set(SESSION_COOKIE, await createSessionValue(adminUsername()), { httpOnly: true, maxAge: SESSION_MAX_AGE, path: "/", sameSite: "strict", secure: process.env.NODE_ENV === "production" });
  return response;
}
