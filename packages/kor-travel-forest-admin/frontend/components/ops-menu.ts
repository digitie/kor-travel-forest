import { createContext, useContext } from "react";
import { activeOpsMenuId, type OpsNavView, type opsMenuGroups } from "@kor-travel/ui/ops";

import { opsHref } from "@/lib/ops-console-client";
import { OPS_EXTENSIONS } from "./admin-nav";

export const detailParent = new Map<string, OpsNavView>([
  ["job", "dagster"], ["run", "dagster"], ["failure", "failures"], ["call", "calls"],
  ["action", "overview"], ["request", "logs"],
]);

// 서버 페이지와 마찬가지로 중복 매개변수는 기본값을 쓴다.
export function opsQuery(query: string | null | undefined) {
  const params = new URLSearchParams(query ?? "");
  const views = params.getAll("view");
  const ids = params.getAll("id");
  return { view: views.length === 1 ? views[0] : "overview", id: ids.length === 1 ? ids[0] : "" };
}

export function activeOpsItem(groups: ReturnType<typeof opsMenuGroups>, pathname: string, view?: string | null) {
  if (pathname === "/collections") return activeOpsMenuId(groups, OPS_EXTENSIONS.collections.href);
  if (pathname !== "/ops" || !view) return activeOpsMenuId(groups, pathname);
  const parent = detailParent.get(view) ?? view;
  // /ops 자체가 개요 경로라서 미허용 쿼리까지 개요로 선택되지 않게 한다.
  if (!groups.some(group => group.items.some(item => item.id === "ops-" + parent))) return null;
  return activeOpsMenuId(groups, opsHref(view), { [parent]: [opsHref(view)] });
}

// 본문에서도 링크를 만들기 전에 대상 화면의 권한을 확인한다.
export function detailLinks(capabilities: readonly string[]) {
  function href(view: string) {
    if (view === "call" && !capabilities.includes("logs")) return undefined;
    const parent = detailParent.get(view);
    return parent && capabilities.includes(parent) ? (id: string) => opsHref(view, id) : undefined;
  }
  return {
    job: href("job"), run: href("run"), signature: href("failure"),
    request: href("request"), call: href("call"), action: href("action"),
  };
}

export const OpsLinks = createContext(detailLinks([]));

export function useOpsLinks() {
  return useContext(OpsLinks);
}
