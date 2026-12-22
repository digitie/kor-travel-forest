import type { Route } from "@playwright/test";

/** 정상 identity 응답(`GET /api/admin/me`, 공용 `role_labels` 모양). */
export const ADMIN_IDENTITY = { actor: "admin", roles: [{ key: "admin", label: "관리자" }] };

/**
 * `**\/api/**` 전부를 한 모양으로 모의하는 시험용. identity 응답까지 `{ items: [] }` 같은 다른 모양이면 공용 역할
 * 해석(common AC-17)이 형식 오류로 보고 본문 위에 권한 안내를 띄운다(시험이 보려던 화면 배치가 바뀐다). identity만 정상 응답으로 준다.
 */
export function withAdminIdentity(handler: (route: Route) => unknown) {
  return (route: Route) => new URL(route.request().url()).pathname === "/api/admin/me"
    ? route.fulfill({ json: ADMIN_IDENTITY })
    : handler(route);
}
