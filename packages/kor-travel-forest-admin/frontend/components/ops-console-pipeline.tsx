"use client";

import Link from "next/link";
import { useState } from "react";
import { useOpsFailurePaging } from "@kor-travel/ui/ops-failure-paging";
import {
  OpsLiveBadge, DagsterCatalog, DatasetFreshness, FailureInbox, FailureSignatureDetail, JobDetail,
  RunDetail, ScheduleBoard, isOpsLogLevel, projectOpsRunDetail, useOpsRunEvents, type OpsGet,
  type OpsActionHandlers, type OpsActionStateStore, type OpsRunEvent,
} from "@kor-travel/ui/ops";

import { describeCollectionEvent, type CollectionEvent } from "@/lib/dagster-failure-diagnostics";
import { failurePagePath, query, readOps } from "@/lib/ops-console-client";
import {
  catalog, dataset, failure, jobDetail, runDetail, runItems, schedules, visibleFailures,
  type RunList, type ForestCatalog, type ForestDataset, type ForestFailure, type ForestJob,
  type ForestRun, type ForestSchedule,
} from "@/lib/ops-console-model";
import { useFailureResource, type FailureLive } from "./ops-failure-resource";
import { useOpsLinks } from "./ops-menu";
import { Button } from "./ui/button";
import { useOpsResource } from "./ops-console-resource";

export type ActionProps = { actions: OpsActionHandlers; actionStore: OpsActionStateStore };
const dagster = ["dagster"];

function refreshAfterAction(props: ActionProps, refresh: () => void): ActionProps {
  return { ...props, actions: { ...props.actions, onResult: (response, intent) => {
    props.actions.onResult?.(response, intent);
    if (response.result === "accepted" || response.result === "unchanged") refresh();
  } } };
}

export function Catalog() {
  const links = useOpsLinks();
  const { data, ...state } = useOpsResource<ForestCatalog>("dagster/catalog");
  return <DagsterCatalog {...state} data={data && catalog(data)} links={links} listSources={dagster} />;
}

export function Job({ id, ...actions }: ActionProps & { id: string }) {
  const links = useOpsLinks();
  const { data, ...state } = useOpsResource<ForestJob>(`dagster/jobs/${encodeURIComponent(id)}`);
  const [cursor, setCursor] = useState<string | null>(null);
  const [pageSize, setPageSize] = useState(25);
  const runs = useOpsResource<RunList>(`dagster/runs${query({ job_key: id, cursor, page_size: pageSize })}`);
  return <JobDetail {...state} {...refreshAfterAction(actions, state.onRetry)} data={data && jobDetail(data)} links={links} runs={{
    items: runItems(runs.data?.items ?? []), nextCursor: runs.meta?.page?.next_cursor, hasPrev: cursor !== null,
    onFirst: () => setCursor(null), onNext: setCursor, pageSize,
    onPageSize: size => { setPageSize(size); setCursor(null); }, ...pickStatus(runs),
  }} />;
}

function pickStatus({ loading, error, onRetry }: ReturnType<typeof useOpsResource>) {
  return { loading, error, onRetry };
}

type Events = { items: (CollectionEvent & { at: string | null; level: string; event_type: string | null; step_key: string | null })[] };
type Stall = { stalled: boolean | null };
async function readRunEvents(path: string, params: Parameters<OpsGet>[1], signal?: AbortSignal) {
  const { data, meta } = await readOps<Events>(path.slice(1) + query(params ?? {}), signal);
  const items = data.items.flatMap((row, index): OpsRunEvent[] => row.at && isOpsLogLevel(row.level) ? [{
    ...row, at: row.at, level: row.level, event: row.event_type ?? row.event_kind ?? "",
    message: describeCollectionEvent(row) ?? row.message,
    log_id: `${row.at}:${row.step_key ?? ""}:${index}`,
  }] : []);
  return { data: { items }, meta };
}

export function Run({ id, ...actions }: ActionProps & { id: string }) {
  const links = useOpsLinks();
  const path = `dagster/runs/${encodeURIComponent(id)}`;
  const { data, ...state } = useOpsResource<ForestRun>(path);
  const stall = useOpsResource<Stall>(`${path}/stall`);
  const [revoked, setRevoked] = useState(false);
  const allowed = !!links.request && !revoked && !!data;
  const { events, denied } = useOpsRunEvents({
    get: readRunEvents as OpsGet, runId: id, initialPageSize: 25, status: data?.run.status, allowed,
    errorText: error => error instanceof Error ? error.message : null,
  });
  if (denied && !revoked) setRevoked(true);
  const detail = data && runDetail(data);
  return <RunDetail {...state} {...refreshAfterAction(actions, state.onRetry)}
    data={projectOpsRunDetail(detail ?? undefined, allowed && !denied) ?? null}
    error={data && !detail ? "이 실행 상태의 상세를 표시할 수 없습니다." : state.error}
    links={links}
    stall={{
      estimate: stall.data?.stalled == null ? null : {
        suspected: stall.data.stalled, estimate: stall.data.stalled ? "UNKNOWN" : null, confidence: null, evidence: [],
      },
      loading: stall.loading, error: stall.error, onRefresh: stall.onRetry,
    }}
    events={events} />;
}

export function Schedules(actions: ActionProps) {
  const links = useOpsLinks();
  const { data, ...state } = useOpsResource<{ items: ForestSchedule[] }>("dagster/schedules");
  const items = data && schedules(data.items);
  return <>
    {data && items && items.length < data.items.length && <p role="status">일부 스케줄 상태를 확인할 수 없습니다.</p>}
    <ScheduleBoard {...state} {...refreshAfterAction(actions, state.onRetry)} items={items} links={links} listSources={dagster} />
  </>;
}

function FailureConnection({ connection }: Pick<ReturnType<typeof useFailureResource>, "connection">) {
  if (!connection) return null;
  const { state, rejected, updated, checking, reconnect } = connection;
  return <div className="flex flex-wrap items-center gap-2 text-xs text-text-secondary" role="status">
    <OpsLiveBadge state={state} lastUpdatedAt={updated} />
    {rejected && <>
      <span>실시간 구독 거절 · 15초마다 갱신합니다.
        {/^error:[A-Z0-9_]{1,48}$/.test(rejected) && " (" + rejected.slice(6) + ")"}
      </span>
      {reconnect && <Button type="button" size="sm" variant="outline" loading={checking}
        onClick={reconnect}>실시간 다시 연결</Button>}
    </>}
  </div>;
}

export function Failures({ liveUrl, liveEnabled, verify, ...actions }: ActionProps & FailureLive) {
  const links = useOpsLinks();
  const { cursor, ...paging } = useOpsFailurePaging({ initialPageSize: 25 });
  const { filters, pageSize } = paging;
  const { data, meta, connection, ...state } = useFailureResource<{ items: ForestFailure[] }>(
    failurePagePath(pageSize, cursor, filters.state), { liveUrl, liveEnabled, verify });
  const items = data && visibleFailures(data.items, filters.include_canceled);
  // 커서는 서버 원본 쪽 기준이다. 표시할 행이 없어도 다음 쪽은 사용자가 직접 연다.
  const pageMeta = !filters.include_canceled && meta?.page
    ? { ...meta, page: { ...meta.page, total: null } } : meta;
  return <>
    <FailureConnection connection={connection} />
    {data && items && items.length < data.items.length && <p role="status" className="text-sm text-text-secondary">
      현재 페이지에서 수동 취소 {data.items.length - items.length}개를 제외했습니다.
      {meta?.page?.next_cursor && " 다음 페이지에 다른 실패가 있을 수 있습니다."}
    </p>}
    <FailureInbox
      className={data?.items.length && items?.length === 0 ? "[&_[data-slot=table-container]]:hidden" : undefined}
      {...state} meta={pageMeta} {...refreshAfterAction(actions, state.onRetry)} items={items && items.map(failure)} links={links}
      {...paging} />
  </>;
}

export function Failure({ id, liveUrl, liveEnabled, verify, ...actions }: ActionProps & FailureLive & { id: string }) {
  const links = useOpsLinks();
  const { data, connection, ...state } = useFailureResource<{
    signature: ForestFailure; occurrences: { run_id: string; job_key: string; at: string }[];
  }>(`failures/${encodeURIComponent(id)}`, { liveUrl, liveEnabled, verify }, id);
  return <>
    <FailureConnection connection={connection} />
    <FailureSignatureDetail {...state} {...refreshAfterAction(actions, state.onRetry)} data={data && failure(data.signature)} links={links}>
    {!!data?.occurrences.length && <section><h3>최근 발생</h3><ul>
      {data.occurrences.map(item => <li key={item.run_id}>{links.run
        ? <Link href={links.run(item.run_id)}>{item.job_key} · {item.run_id}</Link>
        : <span>{item.job_key} · {item.run_id}</span>}</li>)}
    </ul></section>}
    </FailureSignatureDetail>
  </>;
}

export function Datasets(actions: ActionProps) {
  const { data, ...state } = useOpsResource<{ items: ForestDataset[] }>("datasets");
  return <DatasetFreshness {...state} {...refreshAfterAction(actions, state.onRetry)} items={data && data.items.map(dataset)}
    links={{ dataset: () => "/ops/x/collections" }} />;
}
