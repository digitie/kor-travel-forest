"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import {
  createOpsActionStateStore, OPS_NAV_ITEMS, opsNavLabel, OpsScreenFallback, OpsSessionBoundary, OpsResourceScreen,
  type OpsActionHandlers, type OpsResources,
} from "@kor-travel/ui/ops";

import { discardAdminView, onAdminLogout } from "@/lib/admin-logout";
import { accessKey, checkOpsAction, opsHref, readOps, submitOpsAction, type ForestCapabilities } from "@/lib/ops-console-client";
import { PAGE_HEADINGS } from "./admin-nav";
import { PageHeader } from "./admin-shell";
import { Call, Calls, Logs, Requests } from "./ops-console-explorers";
import { Overview } from "./ops-dashboard";
import { ActionRecovery } from "./ops-console-recovery";
import { Catalog, Datasets, Failure, Failures, Job, Run, Schedules, type ActionProps } from "./ops-console-pipeline";
import { detailLinks, detailParent, OpsLinks } from "./ops-menu";
import { useOpsCapabilities } from "./ops-navigation";
import { Button } from "./ui/button";

function resolveScreen(view: string, id: string, capabilities: readonly string[]) {
  const parent = detailParent.get(view);
  const item = OPS_NAV_ITEMS.find(entry => entry.view === (parent ?? view));
  if (!item) return { available: false, title: PAGE_HEADINGS["/ops"].title };
  return {
    available: capabilities.includes(item.capability) && (view !== "call" || capabilities.includes("logs")) &&
      (!parent || view === "request" || !!id),
    title: opsNavLabel(item.view),
  };
}

type ConsoleProps = { view: string; id: string; liveUrl: string | null };

export function OpsConsole({ view, id, liveUrl }: ConsoleProps) {
  const capabilities = useOpsCapabilities(view, id);
  const { data: access, onRetry, resetScope } = capabilities;
  const key = access ? accessKey(access) : null;
  const { available, title } = resolveScreen(view, id, access?.capabilities ?? []);
  // 첫 조회는 셸과 공유한다. 요청 ID·배열 순서만 바뀐 경우 기존 동작과 선택을 유지한다.
  const verify = useMemo(() => {
    let initial = true;
    return async (signal: AbortSignal) => {
      if (initial) {
        initial = false;
        return key;
      }
      try {
        const { data } = await readOps<ForestCapabilities>("capabilities", signal);
        if (signal.aborted) return null;
        if (accessKey(data) === key) return key;
        resetScope();
      } catch {
        if (!signal.aborted) discardAdminView();
      }
      return null;
    };
  }, [key, resetScope]);

  return <>
    <PageHeader {...PAGE_HEADINGS["/ops"]} title={title} />
    <div className="min-w-0 space-y-4">
      {capabilities.denied ? <div className="flex flex-wrap items-center gap-2">
        <p role="alert">세션 또는 권한을 확인할 수 없습니다.</p>
        <Button variant="outline" type="button" onClick={onRetry}>세션 다시 확인</Button>
      </div> : !access || capabilities.error ? <OpsScreenFallback {...capabilities} slot="forest-ops" />
        : <OpsSessionBoundary scopeKey={JSON.stringify([view, id, key])} verify={verify} subscribe={onAdminLogout}>
          <SessionPanel view={view} id={id} liveUrl={liveUrl} access={access} available={available}
            verify={verify} onRetry={capabilities.refresh} />
        </OpsSessionBoundary>}
    </div>
  </>;
}

type Verify = (signal: AbortSignal) => Promise<string | null>;

function SessionPanel({ view, id, liveUrl, access, available, verify, onRetry }: ConsoleProps & {
  access: ForestCapabilities; available: boolean; verify: Verify; onRetry: () => void;
}) {
  const [actionStore] = useState(createOpsActionStateStore);
  const [unknown, setUnknown] = useState<string | null>(null);
  const actions: OpsActionHandlers = {
    run: submitOpsAction,
    checkStatus: checkOpsAction,
    onResult: (response, intent) => {
      if (response.result === "unknown" && response.reason_code !== "IDEMPOTENCY_IN_PROGRESS") setUnknown(intent.actionId);
      else setUnknown(current => current === intent.actionId ? null : current);
      if (response.result === "accepted" || response.result === "unchanged") onRetry();
    },
  };
  const advertised = access.capabilities;
  const topics = advertised.includes("live") ? access.topics ?? [] : [];
  return <>
    {unknown && advertised.includes("overview") && view !== "action" && <p role="status" className="mb-4">
      동작 결과 확인 필요 · <Link className="underline" href={opsHref("action", unknown)}>동작 복구</Link>
    </p>}
    <ConsolePanel view={view} id={id} advertised={advertised} available={available}
      actionProps={{ actions, actionStore }} liveUrl={liveUrl} topics={topics} verify={verify} />
  </>;
}

function Resources() {
  return <OpsResourceScreen
    loadResources={signal => readOps<OpsResources>("resources", signal)}
    intervalMs={false}
    errorMessage={error => error instanceof Error && "status" in error ? error.message : null}
    renderRefresh={(refresh, loading) => <div className="flex justify-end">
      <Button type="button" variant="outline" size="sm" loading={loading} onClick={refresh}>
        자원 새로고침
      </Button>
    </div>}
  />;
}

function ConsolePanel({ view, id, available, advertised, actionProps, liveUrl, topics, verify }: {
  view: string; id: string; available: boolean; advertised: readonly string[]; actionProps: ActionProps; liveUrl: string | null; topics: string[]; verify: Verify;
}) {
  if (!available) return <p role="status">이 운영 화면을 사용할 수 없습니다.</p>;
  const failureLive = { liveUrl, verify, liveEnabled: topics.includes("failure.signature") };
  const screens = {
    overview: <Overview capabilities={advertised} />, dagster: <Catalog />, schedules: <Schedules {...actionProps} />,
    failures: <Failures {...actionProps} {...failureLive} />, datasets: <Datasets {...actionProps} />,
    resources: <Resources />, calls: <Calls />,
    job: <Job key={id} id={id} {...actionProps} />, run: <Run key={id} id={id} {...actionProps} />,
    failure: <Failure key={id} id={id} {...failureLive} {...actionProps} />, call: <Call id={id} />,
    logs: <Logs key={id} id={id} liveUrl={liveUrl} liveEnabled={topics.includes("log.tail")} />, request: <Requests id={id} />,
    action: <ActionRecovery key={id} id={id} />,
  };
  return <OpsLinks.Provider value={detailLinks(advertised)}>{screens[view as keyof typeof screens]}</OpsLinks.Provider>;
}
