import { createHash, randomUUID } from "node:crypto";

import type { AdminActor } from "./auth";

/** 로그인한 계정의 권한을 싣는 헤더. 판정은 API(`backend/app/core/admin_roles.py`)가 한다. */
export const ADMIN_ROLES_HEADER = "x-forest-admin-roles";

export function opsAdminHeaders({ actor, roles }: AdminActor, token: string, requestId = randomUUID()) {
  return new Headers({
    accept: "application/json, application/problem+json",
    "x-request-id": requestId,
    "x-forest-admin-token": token,
    "x-forest-admin-actor": createHash("sha256").update("forest/ops/admin\0").update(actor).digest("hex"),
    // 바꾼 기록에 보일 이름. 권한과 소유 확인은 위의 해시로만 한다.
    "x-forest-admin-actor-name": encodeURIComponent(actor),
    [ADMIN_ROLES_HEADER]: roles,
  });
}

export function opsAdminToken() {
  const token = process.env.FOREST_ADMIN_WRITE_TOKEN ?? "";
  return /^[!-~]{32,512}$/.test(token) ? token : null;
}

export function opsApiOrigin() {
  try {
    const base = new URL(process.env.FOREST_API_INTERNAL_URL ?? "http://127.0.0.1:12402");
    return ["http:", "https:"].includes(base.protocol) && !base.username && !base.password ? base : null;
  } catch {
    return null;
  }
}

export function opsLiveUrl(raw = process.env.FOREST_OPS_LIVE_URL ?? "") {
  try {
    const url = new URL(raw);
    if (url.pathname !== "/v1/ops/live" || url.search || url.hash || url.username || url.password) return null;
    const loopback = ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname);
    return url.protocol === "wss:" || (url.protocol === "ws:" && loopback) ? url.href : null;
  } catch {
    return null;
  }
}
