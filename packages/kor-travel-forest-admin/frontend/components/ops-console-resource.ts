"use client";

import { useState } from "react";

import { useOpsQuery as useSharedQuery, type OpsMeta } from "@kor-travel/ui/ops";
import { readOps } from "@/lib/ops-console-client";

export function useOpsResource<T>(path: string | null, scope = path) {
  return useOpsQuery(path, readOps<T>, scope);
}

type QueryValue<T> = { data: T; meta?: OpsMeta };

export function useOpsQuery<T>(path: string | null, read: (path: string, signal: AbortSignal) => Promise<QueryValue<T>>, scope = path) {
  const result = useSharedQuery([path, scope], signal => read(path!, signal), { enabled: !!path });
  // 같은 조회의 수동 갱신 동안만 화면을 유지한다. 권한 범위 변경과 실패 시에는 즉시 비운다.
  const [last, setLast] = useState<{ path: string | null; scope: string | null; value: QueryValue<T> }>();
  const same = last?.path === path && last.scope === scope;
  if (result.data && (!same || last.value !== result.data)) setLast({ path, scope, value: result.data });
  else if (last && (!same || result.failed)) setLast(undefined);
  const current = result.data ?? (same && result.loading ? last.value : undefined);
  const error = result.error;
  return {
    data: current?.data ?? null, meta: current?.meta,
    loading: result.loading,
    error: result.failed ? (error instanceof Error ? error.message : String(error)) : null,
    onRetry: result.retry,
  };
}
