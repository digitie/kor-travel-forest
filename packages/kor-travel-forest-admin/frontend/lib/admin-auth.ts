// 서버 전용. 공용 로그인(`@kor-travel/ui/admin-auth`)에 주는 forest의 설정.
import type { AdminAuthOptions } from "@kor-travel/ui/admin-auth";
import { createAuthAuditRecorder, createHttpAuthAuditSink } from "@kor-travel/ui/admin-auth-audit";
import { createAdminLoginLimit } from "@kor-travel/ui/admin-login-limit";
import { trustedProxyHopsSetting } from "@kor-travel/ui/admin-request";

import { adminHeaders, opsAdminToken } from "./ops-admin";
import { originOptions } from "./origin";
import { adminAccounts, adminSession, SESSION_AUDIENCE } from "./session";

const send = createHttpAuthAuditSink({
  url: () => new URL("/v1/admin/auth-events", process.env.FOREST_API_INTERNAL_URL ?? "http://127.0.0.1:12402"),
  headers: () => adminHeaders({ token: opsAdminToken() ?? "" }),
  format: "record",
  idempotencyKey: false,
});

export const adminAuth: AdminAuthOptions = {
  session: adminSession,
  username: (attempted) => adminAccounts().login.username(attempted),
  origin: originOptions,
  // 새 이름이 비었을 때만 옛 이름을 읽는다.
  trustedProxyHops: () => trustedProxyHopsSetting(process.env.FOREST_UI_TRUSTED_PROXY_HOPS, process.env.FOREST_UI_TRUST_PROXY),
  record: createAuthAuditRecorder({
    // 관리자 토큰이 없는 배포(개발·시험)는 관리 API가 닫혀 있어 기록하지 않는다.
    send: async (event, signal) => { if (opsAdminToken()) await send(event, signal); },
    onFailure: (event, cause) => console.warn(`[admin-auth-events] ${event.eventType}/${event.outcome} 기록 실패: ${cause}`),
  }),
};

/** 로그인과 계정 관리의 비밀번호 확인이 실패 횟수를 함께 센다. */
export const loginLimit = createAdminLoginLimit({ key: SESSION_AUDIENCE, perAccount: true });
