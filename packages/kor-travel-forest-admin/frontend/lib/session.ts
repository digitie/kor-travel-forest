// 서버 전용. 서명·만료·계정 대조·폐기는 `@kor-travel/ui/admin-session`이 정본이다.
// 쿠키 형식이 예전(`{user, exp}`)과 달라 이 변경을 배포하면 한 번 다시 로그인해야 한다.
import {
  type AdminSession,
  createAdminSession,
  createMemoryRevocationStore,
  isStrongSessionSecret,
} from "@kor-travel/ui/admin-session";

export const SESSION_COOKIE = "kor_travel_forest_admin_session";
export const SESSION_MAX_AGE = 60 * 60 * 8;
const SESSION_AUDIENCE = "kor-travel-forest-admin-ui";

export function adminUsername() {
  return process.env.FOREST_UI_USER?.trim() || "admin";
}

export function configuredPassword() {
  return process.env.FOREST_UI_PASSWORD ?? "";
}

export function sessionSecret() {
  return process.env.FOREST_UI_SESSION_SECRET ?? "";
}

/** 운영과 비밀번호 저장소 사용 시 강한 비밀(32자 이상, 예시·반복 값 아님)이 필요하다. 개발은 비어 있지 않은 비밀이면 된다. */
function usableSecret(): string | undefined {
  const secret = sessionSecret().trim();
  if (!secret) return undefined;
  if ((process.env.NODE_ENV === "production" || process.env.FOREST_UI_PASSWORD_DB !== undefined) && !isStrongSessionSecret(secret)) return undefined;
  return secret;
}

export function loginIsConfigured() {
  return (process.env.FOREST_UI_PASSWORD_DB !== undefined || Boolean(configuredPassword())) && usableSecret() !== undefined;
}

let session: AdminSession | undefined;

/** 모듈 최상위가 아니라 첫 사용 때 만든다(클라이언트 번들 평가 때 서버 전용 검사를 피한다). */
export function adminSession(): AdminSession {
  session ??= createAdminSession({
    audience: SESSION_AUDIENCE,
    cookieName: SESSION_COOKIE,
    // 강도 판정은 usableSecret이 환경(운영·개발)에 맞춰 한다.
    secret: usableSecret,
    allowWeakSecret: true,
    ttlSeconds: SESSION_MAX_AGE,
    // 예전 쿠키처럼 User-Agent에 묶지 않는다(호출부가 요청 없이 값만 넘긴다).
    bindUserAgent: false,
    expectedSubject: adminUsername,
    // 단일 replica다. 번들 층(route·페이지·proxy)이 globalThis의 같은 폐기 표를 공유한다.
    revocations: createMemoryRevocationStore({ key: SESSION_AUDIENCE }),
    https: { forceSecure: process.env.NODE_ENV === "production" },
  });
  return session;
}

export async function createSessionValue(user: string) {
  return adminSession().issue(user);
}

export async function verifySessionValue(value: string | undefined) {
  return (await verifiedSessionUser(value)) !== null;
}

/** 서명·만료·계정·폐기를 검증한 세션의 사용자 이름. 검증 실패·저장소 장애는 null이다. */
export async function verifiedSessionUser(value: string | undefined): Promise<string | null> {
  if (!value || !loginIsConfigured()) return null;
  const result = await adminSession().verify(value);
  return result.status === "valid" ? result.subject : null;
}

/** 이 앱이 발급한 세션을 폐기한다. `unavailable`이면 쿠키를 지우지 말고 503으로 다시 시도하게 한다. */
export async function revokeSessionValue(value: string | undefined) {
  return adminSession().revoke(value);
}
