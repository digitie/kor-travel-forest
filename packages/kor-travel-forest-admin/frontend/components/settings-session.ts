// SPDX-License-Identifier: GPL-3.0-or-later
"use client";

import { parseAdminRoles } from "@kor-travel/ui/admin-identity";
import { useAdminSettingsSession } from "@kor-travel/ui/settings";

import { useAdminIdentity } from "@/components/admin-identity-query";
import { onAdminLogout } from "@/lib/admin-logout";

/** 공용 1.10.0 후보 우회(다음 후보에서 지운다). 응답을 기다리는 동안의 역할. 공용 훅의 타입이 `pending`을 받지 않는다. 이때는 `loading`이나 `failed`라 쓰이지 않는다. */
const NO_ROLES = parseAdminRoles([]);

/** 설정 화면의 세션. 계정이나 역할이 바뀌거나 창에 돌아오면 이전 화면의 동작을 막는다. */
export function useSettingsSession() {
  const identity = useAdminIdentity();
  const { actor, roles, query } = identity;
  const session = useAdminSettingsSession({
    actor, roles: roles.status === "pending" ? NO_ROLES : roles, loading: query.loading, failed: query.failed, refetch: query.retry, subscribe: onAdminLogout,
  });
  return { identity, ...session };
}
