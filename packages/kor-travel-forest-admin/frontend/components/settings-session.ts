// SPDX-License-Identifier: GPL-3.0-or-later
"use client";

import { useAdminSettingsSession } from "@kor-travel/ui/settings";

import { useAdminIdentity } from "@/components/admin-identity-query";
import { onAdminLogout } from "@/lib/admin-logout";

/** 설정 화면의 세션. 계정이나 역할이 바뀌거나 창에 돌아오면 이전 화면의 동작을 막는다. */
export function useSettingsSession() {
  const identity = useAdminIdentity();
  const { actor, roles, query } = identity;
  const session = useAdminSettingsSession({
    actor, roles, loading: query.loading, failed: query.failed, refetch: query.retry, subscribe: onAdminLogout,
  });
  return { identity, ...session };
}
