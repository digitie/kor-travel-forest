// 서버 전용. 세션과 계정 저장소. 서명, 만료, 폐기는 `@kor-travel/ui/admin-session`이 한다.
import { createAdminAccounts } from "@kor-travel/ui/admin-accounts";
import {
  type AdminSession,
  createAdminSession,
  createMemoryRevocationStore,
  isStrongSessionSecret,
} from "@kor-travel/ui/admin-session";

export const SESSION_COOKIE = "kor_travel_forest_admin_session";
export const SESSION_AUDIENCE = "kor-travel-forest-admin-ui";

export function adminUsername() {
  return process.env.FOREST_UI_USER?.trim() || "admin";
}

export function sessionSecret() {
  return process.env.FOREST_UI_SESSION_SECRET ?? "";
}

/** 운영과 계정 저장소 사용 시 강한 비밀(32자 이상, 예시·반복 값 아님)이 필요하다. 개발은 비어 있지 않은 비밀이면 된다. */
function usableSecret(): string | undefined {
  const secret = sessionSecret().trim();
  if (!secret) return undefined;
  if ((process.env.NODE_ENV === "production" || process.env.FOREST_UI_PASSWORD_DB !== undefined) && !isStrongSessionSecret(secret)) return undefined;
  return secret;
}

/**
 * 관리자 계정. 첫 계정은 `FOREST_UI_USER`이고 나머지는 저장소에 있다. 저장소 파일은 부를 때마다 열고 닫으므로
 * 요청마다 만들어도 된다. 저장소를 켜지 않으면 첫 계정 하나만 있다.
 */
export function adminAccounts() {
  return createAdminAccounts({
    path: process.env.FOREST_UI_PASSWORD_DB,
    username: adminUsername(),
    bootstrapHash: process.env.FOREST_UI_PASSWORD?.trim(),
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
    // 비밀번호를 바꾸거나 계정을 멈추면 그 전에 받은 세션을 끝낸다.
    validFrom: (username) => adminAccounts().session.validFrom(username),
    passwordChangeRequired: (username) => adminAccounts().session.passwordChangeRequired(username),
    // 컨테이너가 하나다. 번들 층(route·페이지·proxy)이 globalThis의 같은 폐기 표를 공유한다.
    revocations: createMemoryRevocationStore({ key: SESSION_AUDIENCE }),
    https: { forceSecure: process.env.NODE_ENV === "production" },
  });
  return session;
}
