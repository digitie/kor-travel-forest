"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  CallExplorer, OpsJsonButton, OpsLogWorkspace, OpsRequestTimelineScreen, OpsScreenFallback,
  OutboundCallTable, RequestExplorer, isValidRequestId,
} from "@kor-travel/ui/ops";

import { discardAdminView } from "@/lib/admin-logout";
import { fetchCalls, fetchInbound, fetchOutbound, loadCall } from "@/lib/ops-calls";
import { getOpsTicket, opsHref, pollOps } from "@/lib/ops-console-client";
import { fetchForestSystemLogs, loadForestLogs, loadForestTimeline } from "@/lib/ops-log-console";
import { useOpsLinks } from "./ops-menu";
import { useOpsQuery } from "./ops-console-resource";

const requestHref = (id: string) => opsHref("request", id);
function useExplorerLinks() {
  const links = useOpsLinks();
  return { requestHref: links.request, runHref: links.run, callHref: links.call };
}

export function Calls() {
  const links = useExplorerLinks();
  return <>
    <p className="text-xs text-text-secondary">
      최근 24시간 동안 호출이 많았던 대상부터 최대 200개를 집계합니다.{links.requestHref && " 인바운드 요청은 저장된 표본으로, 전체 요청 수와 다를 수 있습니다."}
    </p>
    <CallExplorer {...links} fetchOutbound={fetchOutbound} fetchCalls={links.callHref ? fetchCalls : undefined}
      fetchInbound={links.requestHref ? fetchInbound : undefined} />
  </>;
}

export function Call({ id }: { id: string }) {
  const links = useExplorerLinks();
  const result = useOpsQuery(id, loadCall);
  if (!result.data) return <OpsScreenFallback {...result} slot="forest-call" />;
  return <>
    <h2>호출 상세</h2>
    <div className="forest-call-detail">
      <OutboundCallTable requestHref={links.requestHref} runHref={links.runHref} calls={[result.data.call]} />
    </div>
    <h3>원천 응답</h3>
    {result.data.receipts.length ? <ul>{result.data.receipts.map(row =>
      <li key={row.id}>{row.source} · #{row.id} · {row.parse_status} <OpsJsonButton value={row} /></li>)}</ul>
      : <p>연결된 원천 응답이 없습니다.</p>}
  </>;
}

export function Requests({ id }: { id: string }) {
  const links = useOpsLinks();
  const router = useRouter();
  const valid = isValidRequestId(id);
  return <>
    <RequestExplorer key={id} defaultValue={id} onOpen={value => router.push(requestHref(value))} />
    {id && !valid && <p role="alert">요청 번호 형식을 확인해 주세요.</p>}
    {valid && <OpsRequestTimelineScreen requestId={id} loadTimeline={loadForestTimeline}
      links={{ refHref: item => {
        if (item.kind === "call") return links.call?.(item.ref);
        if (item.kind === "run_event") return links.run?.(item.ref);
        if (item.kind === "log") return opsHref("logs", id);
        if (item.kind === "action") return links.action?.(item.ref);
        return null;
      } }} />}
  </>;
}

export function Logs({ id, liveUrl, liveEnabled }: { id: string; liveUrl: string | null; liveEnabled: boolean }) {
  const { requestHref: request, runHref } = useExplorerLinks();
  if (id && !isValidRequestId(id)) return <p role="alert">요청 번호 형식을 확인해 주세요.</p>;
  return <OpsLogWorkspace initialRequestId={id || undefined}
    loadLogs={loadForestLogs} loadTimeline={loadForestTimeline}
    live={liveEnabled && !id ? {
      url: liveUrl, onDenied: discardAdminView, getTicket: getOpsTicket, poll: pollOps, fetchPage: fetchForestSystemLogs,
      requestHref: request, runHref,
    } : undefined}
    actions={<Link className="underline pointer-coarse:inline-flex pointer-coarse:min-h-11 pointer-coarse:items-center" href={requestHref(id)}>요청 추적</Link>}
    scopeNote="관리자는 모든 계정의 감사 기록을, 운영자는 자기 기록만 봅니다."
    requestNote="요청 기록은 저장된 표본으로, 전체 요청 수와 다를 수 있습니다."
    searchLimitNote="검색 후보 1만 건을 확인했습니다. 기간을 줄이거나 원천이나 최소 수준을 선택해 주세요." />;
}
