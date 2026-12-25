import { createHash, randomUUID } from "node:crypto";

import type { AdminActor } from "./auth";

/** 관리 API에 싣는 헤더의 새 이름과 옛 이름. 옛 API로 되돌려도 움직이게 같은 값을 두 이름으로 보낸다(`backend/app/core/admin_headers.py`). */
const NAMES = {
  token: ["x-kor-travel-forest-admin-proxy-secret", "x-forest-admin-token"],
  actor: ["x-kor-travel-forest-actor", "x-forest-admin-actor"],
  // 바꾼 기록에 보일 이름. 권한과 소유 확인은 `actor`로만 한다.
  actorName: ["x-kor-travel-forest-actor-name", "x-forest-admin-actor-name"],
  // 로그인한 계정의 권한. 판정은 API(`backend/app/core/admin_roles.py`)가 한다.
  roles: ["x-kor-travel-forest-roles", "x-forest-admin-roles"],
} as const;

export function adminHeaders(values: Partial<Record<keyof typeof NAMES, string>>): Record<string, string> {
  return Object.fromEntries((Object.keys(NAMES) as (keyof typeof NAMES)[]).flatMap(key => {
    const value = values[key];
    return value === undefined ? [] : NAMES[key].map(name => [name, value]);
  }));
}

export function opsAdminHeaders({ actor, roles }: AdminActor, token: string, requestId = randomUUID()) {
  return new Headers({
    accept: "application/json, application/problem+json",
    "x-request-id": requestId,
    ...adminHeaders({
      token, roles, actorName: encodeURIComponent(actor),
      actor: createHash("sha256").update("forest/ops/admin\0").update(actor).digest("hex"),
    }),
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
