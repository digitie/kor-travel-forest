"use client";

import { useAdminRoles } from "@kor-travel/ui/admin-roles-notice";
import { useOpsQuery } from "@kor-travel/ui/ops";
import { readRequestId } from "@kor-travel/ui/request-id";
import { useMemo, useState } from "react";

/** `GET /api/admin/me` 실패(401·403·5xx). 본문은 담지 않는다. */
export class AdminIdentityHttpError extends Error {
  constructor(readonly status: number, readonly requestId?: string | null) { super(String(status)); }
}

async function readIdentity(signal: AbortSignal): Promise<unknown> {
  const response = await fetch("/api/admin/me", { cache: "no-store", signal });
  if (!response.ok) throw new AdminIdentityHttpError(response.status, readRequestId(null, response.headers));
  try {
    return await response.json();
  } catch (error) {
    // 2xx인데 JSON이 아니면 역할 형식 오류(최소 권한)로 본다(common AC-17). 취소·연결 끊김은 실패 그대로다.
    if (error instanceof SyntaxError) return null;
    throw error;
  }
}

/**
 * 서버 응답은 공용 `kortravelcommon.admin_roles.role_labels` 모양(`roles: {key, label}[]`)이다. 공용 해석기
 * (`parseAdminIdentity`)가 읽는 역할 키 배열로만 바꾼다. 형식 검사는 공용이 한다 — `key`가 문자열인 객체가 아닌 값은
 * 그대로 넘겨 형식 오류(`invalid-entry`)가 되고, 배열이 아니면 본문 그대로라 `missing`·`not-array`가 된다.
 */
export function identityRoleKeys(body: unknown): unknown {
  if (!body || typeof body !== "object") return body;
  const roles = (body as { roles?: unknown }).roles;
  if (!Array.isArray(roles)) return body;
  return {
    roles: Array.from(roles, role =>
      role && typeof role === "object" && typeof (role as { key?: unknown }).key === "string"
        ? (role as { key: string }).key : role),
  };
}

function actorOf(body: unknown): string | null {
  const actor = body && typeof body === "object" ? (body as { actor?: unknown }).actor : undefined;
  return typeof actor === "string" && actor ? actor : null;
}

/**
 * 관리 세션 계정과 역할(common AC-6·AC-17). 역할은 공용 `useAdminRoles` 해석 결과만 쓴다 — 권한 판정은
 * `hasAdminRole(identity.roles, …)`, 표시는 `adminIdentityRoles(identity.roles)`. 응답을 기다리는 동안·조회가 실패한
 * 동안은 `pending`(역할 없음, 안내 없음)이고 관리자 역할을 미리 보이지 않는다.
 */
export function useAdminIdentity(enabled = true) {
  const query = useOpsQuery(["admin-me"], readIdentity, { enabled });
  // 다시 시도하는 동안 `useOpsQuery`는 이전 결과를 숨긴다. 마지막으로 받은 응답을 쥐고 있어야 안내가 사라지지 않고
  // `retrying`으로 버튼만 잠긴다(초점은 버튼에 남는다 — 공용 `AdminRolesNotice` 계약).
  const [last, setLast] = useState<{ data: unknown } | null>(null);
  if (query.data !== undefined && last?.data !== query.data) setLast({ data: query.data });
  const current = query.data !== undefined ? { data: query.data } : last;
  const received = current !== null;
  const data = current?.data;
  const body = useMemo(() => (received ? identityRoleKeys(data) : undefined), [received, data]);
  const roles = useAdminRoles(body, { pending: !received });
  return { received, actor: received ? actorOf(data) : null, roles, query };
}

export type AdminIdentityState = ReturnType<typeof useAdminIdentity>;
