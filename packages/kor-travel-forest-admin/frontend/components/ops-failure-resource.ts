"use client";

import { useOpsFailureResource } from "@kor-travel/ui/ops-failure-resource";

import { discardAdminView } from "@/lib/admin-logout";
import { getOpsTicket, pollOps, readOps } from "@/lib/ops-console-client";

export type FailureLive = { liveUrl: string | null; liveEnabled: boolean; verify?: (signal: AbortSignal) => Promise<string | null> };

export function useFailureResource<T>(path: string, { liveUrl, liveEnabled, verify }: FailureLive, signature?: string) {
  return useOpsFailureResource<T>({
    path, signature, read: readOps<T>, liveEnabled, url: liveUrl, getTicket: getOpsTicket, poll: pollOps,
    verify, onDenied: discardAdminView,
  });
}
