// SPDX-License-Identifier: GPL-3.0-or-later
"use client";

import { hasAdminRole } from "@kor-travel/ui/admin-identity";
import { useSettingsSessionGuard, type SettingsState } from "@kor-travel/ui/settings";

import { useAdminIdentity } from "@/components/admin-identity-query";
import { onAdminLogout } from "@/lib/admin-logout";

// 세션 폐기는 경로 전환과 별개로 처리한다. 이전 화면의 지연된 동작도 막는다.
export function useSettingsSession() {
  const identity = useAdminIdentity();
  const { roles, actor } = identity;
  const failed = identity.query.failed;
  const status: SettingsState = failed ? "error"
    : identity.query.loading ? "loading" : actor?.trim() ? "ready" : "denied";
  const readyKey = status === "ready" ? JSON.stringify([actor, roles.status, roles.roles]) : null;
  const { expired, isCurrent, guardPasswordSubmit } = useSettingsSessionGuard({
    sessionKey: readyKey,
    subscribe: onAdminLogout,
    recheck: identity.query.retry,
  });
  const state: SettingsState = expired ? "denied" : status;
  const sessionKey = expired ? null : readyKey;
  return {
    identity, sessionKey, state, retry: identity.query.retry,
    isAdmin: sessionKey !== null && hasAdminRole(roles, "admin"),
    isCurrent, guardPasswordSubmit,
  };
}
