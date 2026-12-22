import { afterEach, describe, expect, it, vi } from "vitest";

import { adminRolesHeaderValue, adminSessionRoles, hasAdminRole } from "./admin-roles";
import { opsAdminHeaders } from "./ops-admin";

afterEach(() => { vi.unstubAllEnvs(); });

describe("관리 세션 역할", () => {
  it("설정이 없으면 예전 단일 관리자(admin)다", () => {
    vi.stubEnv("FOREST_ADMIN_SESSION_ROLES", undefined);
    expect(adminSessionRoles()).toEqual(["admin"]);
    expect(adminRolesHeaderValue()).toBe("admin");
  });

  it("쉼표 목록을 위계 순서로 정리하고 위계로 판정한다", () => {
    vi.stubEnv("FOREST_ADMIN_SESSION_ROLES", " Operator , viewer ");
    expect(adminSessionRoles()).toEqual(["viewer", "operator"]);
    expect(adminRolesHeaderValue()).toBe("viewer,operator");
    expect(hasAdminRole("viewer")).toBe(true);
    expect(hasAdminRole("operator")).toBe(true);
    expect(hasAdminRole("admin")).toBe(false);
  });

  it("모르는 역할이나 빈 값은 fail-closed(빈 헤더 → API 403)다", () => {
    for (const raw of ["root", "viewer,root", " , ", ""]) {
      vi.stubEnv("FOREST_ADMIN_SESSION_ROLES", raw);
      expect(adminSessionRoles()).toBeNull();
      expect(adminRolesHeaderValue()).toBe("");
      expect(hasAdminRole("viewer")).toBe(false);
    }
  });

  it("운영 콘솔 호출에도 역할 헤더를 싣는다", () => {
    vi.stubEnv("FOREST_ADMIN_SESSION_ROLES", "viewer");
    expect(opsAdminHeaders("admin", "t".repeat(40)).get("x-forest-admin-roles")).toBe("viewer");
  });
});
