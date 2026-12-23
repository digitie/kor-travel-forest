"use client";

import { AppMenu, type AppMenuLinkProps } from "@kor-travel/ui/app-menu";
import {
  OPS_NAV_ITEMS, opsMenuGroups,
} from "@kor-travel/ui/ops";
import {
  BellIcon, CalendarClockIcon, ChartNoAxesCombinedIcon, HeartPulseIcon, LayoutDashboardIcon, ListTreeIcon,
  ListChecksIcon, NetworkIcon, WorkflowIcon,
} from "lucide-react";
import Link from "next/link";
import { createContext, useCallback, useContext, useEffect, useMemo, useReducer, useState, type ReactNode } from "react";

import { onAdminLogout } from "@/lib/admin-logout";
import { accessKey, opsHref, type ForestCapabilities } from "@/lib/ops-console-client";
import { COLLECTION_SCHEDULES, OPS_EXTENSIONS, OPS_EXTENSIONS_LABEL } from "./admin-nav";
import { useOpsResource } from "./ops-console-resource";
import { opsQuery } from "./ops-menu";
import { PageHeader } from "./page-header";

function useAccess(scope: string | null, consoleView: boolean) {
  const [denied, setDenied] = useState(false);
  const [revision, resetScope] = useReducer((n: number) => n + 1, 0);
  const result = useOpsResource<ForestCapabilities>(
    scope && !denied ? "capabilities" : null, JSON.stringify([scope, revision]),
  );
  const retry = result.onRetry;
  const onRetry = useCallback(() => {
    setDenied(false);
    retry();
  }, [retry]);
  useEffect(() => {
    if (!scope) return;
    return onAdminLogout(() => setDenied(true));
  }, [scope]);
  useEffect(() => {
    // 콘솔 안에서는 OpsSessionBoundary가 재검증한다. 홈·수집 상태의 진단과 메뉴도 복귀 시 갱신한다.
    if (!scope || (consoleView && !denied)) return;
    const resume = () => { if (document.visibilityState === "visible") onRetry(); };
    // 첫 pageshow는 이미 진행한 권한 조회와 겹친다. 뒤로 가기 캐시에서 복원될 때만 다시 확인한다.
    const restore = (event: PageTransitionEvent) => { if (event.persisted) resume(); };
    const hide = () => setDenied(true);
    const visibility = () => document.visibilityState === "visible" ? resume() : hide();
    window.addEventListener("focus", resume);
    window.addEventListener("pagehide", hide);
    window.addEventListener("pageshow", restore);
    document.addEventListener("visibilitychange", visibility);
    return () => {
      window.removeEventListener("focus", resume);
      window.removeEventListener("pagehide", hide);
      window.removeEventListener("pageshow", restore);
      document.removeEventListener("visibilitychange", visibility);
    };
  }, [scope, consoleView, denied, onRetry]);
  return { ...result, onRetry, scope, denied, resetScope, refresh: retry };
}

const Capabilities = createContext<ReturnType<typeof useAccess> | null>(null);

export function OpsMenuProvider({ children, scope }: { children: ReactNode; scope: string | null }) {
  const { data, error, loading, meta, onRetry, denied, resetScope, refresh } = useAccess(scope, scope?.split("?")[0] === "/ops");
  const state = useMemo(() => ({ data, error, loading, meta, onRetry, scope, denied, resetScope, refresh }),
    [data, error, loading, meta, onRetry, scope, denied, resetScope, refresh]);
  return <Capabilities.Provider value={state}>{children}</Capabilities.Provider>;
}

export function useOpsCapabilities(view: string, id: string) {
  const shared = useContext(Capabilities);
  const standalone = useAccess(shared ? null : JSON.stringify([view, id]), true);
  if (!shared) return standalone;
  // 쿼리가 바뀌면 셸과 서버 본문이 서로 다른 렌더에서 도착할 수 있다.
  const target = opsQuery(shared.scope?.split("?")[1]);
  const current = target.view === view && target.id === id;
  return current ? shared : { ...shared, data: null, loading: true, error: null };
}

const routes = Object.fromEntries(OPS_NAV_ITEMS.map(({ view }) => [view, view === "overview" ? "/ops" : opsHref(view)]));
const icons = {
  overview: <LayoutDashboardIcon aria-hidden="true" className="size-4" />,
  dagster: <WorkflowIcon aria-hidden="true" className="size-4" />,
  failures: <BellIcon aria-hidden="true" className="size-4" />,
  schedules: <CalendarClockIcon aria-hidden="true" className="size-4" />,
  datasets: <HeartPulseIcon aria-hidden="true" className="size-4" />,
  resources: <ChartNoAxesCombinedIcon aria-hidden="true" className="size-4" />,
  calls: <NetworkIcon aria-hidden="true" className="size-4" />,
  logs: <ListTreeIcon aria-hidden="true" className="size-4" />,
};
const extensionIcons = {
  collections: <ListChecksIcon aria-hidden="true" className="size-4" />,
};
const extensions = (Object.keys(OPS_EXTENSIONS) as (keyof typeof OPS_EXTENSIONS)[]).map(id => ({
  id, href: OPS_EXTENSIONS[id].href, label: OPS_EXTENSIONS[id].title, icon: extensionIcons[id],
}));

export function useOpsAccess() {
  const data = useContext(Capabilities)?.data;
  const capabilities = data?.capabilities ?? [];
  return {
    canDagster: capabilities.includes("dagster"), canFailures: capabilities.includes("failures"),
    canLogs: capabilities.includes("logs"), accessKey: data ? accessKey(data) : null,
  };
}

export function useOpsGroups() {
  const state = useContext(Capabilities);
  // 앱 전용 링크 그룹(id `ops-extensions`, common AC-2) 이름. 기본 "운영 도구" 대신 이 앱의 수집 상태 화면을 가리킨다.
  const groups = opsMenuGroups({
    capabilities: state?.data?.capabilities ?? [], routes, extensions, extensionsLabel: OPS_EXTENSIONS_LABEL, icons,
    collections: COLLECTION_SCHEDULES.href,
  });
  if (state?.error || state?.denied) {
    groups.unshift({ id: "menu-recovery", label: "운영 메뉴 조회 실패", items: [
      { id: "retry-capabilities", label: "운영 메뉴 다시 시도", onSelect: state.onRetry },
    ] });
  }
  return groups;
}

export function AdminMenuLink(props: AppMenuLinkProps) {
  return <Link {...props} />;
}

export function HomeOpsMenu() {
  const groups = useOpsGroups();
  return <AppMenu selection="solid" orientation="vertical" groups={groups} label="운영 바로가기" linkComponent={AdminMenuLink} />;
}

export function OpsExtensionHeader({ section }: { section: keyof typeof OPS_EXTENSIONS | "schedules" }) {
  const { title, description } = section === "schedules" ? COLLECTION_SCHEDULES : OPS_EXTENSIONS[section];
  return <PageHeader title={title} description={description} />;
}
