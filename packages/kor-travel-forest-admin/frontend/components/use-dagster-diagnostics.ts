"use client";

import { useEffect, useState } from "react";

import { withRequestId } from "@kor-travel/ui/request-id";

import { getDagsterOverview, type DagsterOverview } from "@/lib/dagster";
import { useOpsAccess } from "./ops-navigation";

// 홈과 수집 상태가 동일한 조회 권한을 따른다. 수집 상태는 갱신 실패 시 직전 결과를 유지한다.
export function useDagsterDiagnostics(reload: number, keepPrevious = false) {
  const { canDagster, accessKey } = useOpsAccess();
  const [result, setResult] = useState<{ accessKey: string; reload: number; data?: DagsterOverview; error?: string }>();
  if (result && (!canDagster || result.accessKey !== accessKey)) setResult(undefined);
  useEffect(() => {
    if (!canDagster || !accessKey) return;
    const controller = new AbortController();
    const { signal } = controller;
    getDagsterOverview(signal).then(
      data => { if (!signal.aborted) setResult({ accessKey, reload, data }); },
      reason => {
        if (signal.aborted) return;
        const id = reason instanceof Error && "requestId" in reason ? String(reason.requestId ?? "") : null;
        const error = withRequestId("Dagster에서 실행 상태를 가져오지 못했습니다.", id);
        setResult(previous => ({ accessKey, reload, error, data: keepPrevious && previous?.accessKey === accessKey ? previous?.data : undefined }));
      },
    );
    return () => controller.abort();
  }, [canDagster, accessKey, keepPrevious, reload]);
  const loading = canDagster && result?.reload !== reload;
  return {
    canDagster, loading, error: canDagster && !loading ? result?.error : undefined,
    dagster: canDagster && (keepPrevious || !loading) ? result?.data ?? null : null,
  };
}
