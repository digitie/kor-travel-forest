/**
 * 관리 세션 역할(소유자 결정 2026-12-17). 공용 모델(kor-travel-common, 미배포)과 같은 셋이다 — 배포 뒤 import만 바꾼다.
 * 위계: admin ⊇ operator ⊇ viewer. viewer = 조회, operator = 수집 실행·운영 조작, admin = 설정·키·파괴적 작업.
 *
 * 세션 역할은 env `FOREST_ADMIN_SESSION_ROLES`(쉼표 구분, 기본 `admin` — 예전 단일 관리자)다. 관리 API 호출마다
 * `x-forest-admin-roles`로 싣고, 판정은 API(`backend/app/core/admin_roles.py`)가 한다.
 */
export const ADMIN_ROLES = ["viewer", "operator", "admin"] as const;
export type AdminRole = (typeof ADMIN_ROLES)[number];
export const ADMIN_ROLES_HEADER = "x-forest-admin-roles";

/** 설정된 세션 역할. 모르는 값이 섞이거나 비면 null(관리 API가 403으로 닫는다 — fail-closed). */
export function adminSessionRoles(raw = process.env.FOREST_ADMIN_SESSION_ROLES): AdminRole[] | null {
  const parts = (raw ?? "admin").split(",").map(part => part.trim().toLowerCase()).filter(Boolean);
  if (!parts.length || parts.some(part => !(ADMIN_ROLES as readonly string[]).includes(part))) return null;
  return ADMIN_ROLES.filter(role => parts.includes(role));
}

/** API에 싣는 역할 헤더 값. 설정이 틀렸으면 빈 문자열을 실어 API가 403으로 닫게 한다. */
export function adminRolesHeaderValue() {
  return adminSessionRoles()?.join(",") ?? "";
}

export function hasAdminRole(required: AdminRole, roles = adminSessionRoles()) {
  if (!roles) return false;
  const level = Math.max(...roles.map(role => ADMIN_ROLES.indexOf(role)));
  return level >= ADMIN_ROLES.indexOf(required);
}
