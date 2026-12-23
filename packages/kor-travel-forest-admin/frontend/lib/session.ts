// 서버 전용. 세션과 비밀번호 저장소. 서명, 만료, 계정 대조, 폐기는 `@kor-travel/ui/admin-session`이 한다.
import { createPasswordRotation } from "@kor-travel/ui/admin-password-rotation";
import {
  type AdminSession,
  createAdminSession,
  createMemoryRevocationStore,
  isStrongSessionSecret,
} from "@kor-travel/ui/admin-session";

export const SESSION_COOKIE = "kor_travel_forest_admin_session";
export const SESSION_AUDIENCE = "kor-travel-forest-admin-ui";
/** 비밀번호 해시의 반복 횟수 상한. 로그인과 저장소의 첫 해시에 함께 쓴다. */
export const PASSWORD_MAX_ITERATIONS = 2_000_000;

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

export function adminPasswordRotation() {
  const value = configuredPassword();
  const usable = value.startsWith("pbkdf2_sha256$") && Number(value.split("$")[1]) <= PASSWORD_MAX_ITERATIONS;
  return createPasswordRotation({
    path: process.env.FOREST_UI_PASSWORD_DB,
    actor: adminUsername(),
    bootstrapHash: usable ? value : undefined,
  });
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
    ttlSeconds: 60 * 60 * 8,
    bindUserAgent: false,
    expectedSubject: adminUsername,
    // 비밀번호를 바꾸면 그 전에 로그인한 다른 기기를 끊는다.
    validFrom: () => adminPasswordRotation().changedAt(),
    // 컨테이너가 하나다. 번들 층(route·페이지·proxy)이 globalThis의 같은 폐기 표를 공유한다.
    revocations: createMemoryRevocationStore({ key: SESSION_AUDIENCE }),
    https: { forceSecure: process.env.NODE_ENV === "production" },
  });
  return session;
}
