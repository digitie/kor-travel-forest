"use client";

import { useEffect, useEffectEvent, useState } from "react";
import Link from "next/link";
import {
  KstTime, OpsDashboard, OpsScreenFallback, OpsStatusBadge, OpsToneBadge, opsActionLabel, rollupSources,
  type OpsDashboardProps, type OpsMeta,
} from "@kor-travel/ui/ops";
import { ErrorText } from "@kor-travel/ui/request-id-note";

import type { ConsoleDiagnostics } from "@/lib/dagster";
import { failurePagePath, opsHref } from "@/lib/ops-console-client";
import type { ForestDataset, ForestFailure, ForestOverview } from "@/lib/ops-console-model";
import { datasetNotices, failureSnapshot, pipelineSnapshot } from "@/lib/ops-dashboard";
import { useOpsResource } from "./ops-console-resource";
import { Button } from "./ui/button";

function useOverviewResources(capabilities: readonly string[]) {
  const overview = useOpsResource<ForestOverview>("overview");
  const pipeline = useOpsResource<ConsoleDiagnostics>(capabilities.includes("dagster") ? "dagster/diagnostics" : null);
  const failures = useOpsResource<{ items: ForestFailure[] }>(capabilities.includes("failures") ? failurePagePath(25) : null);
  const datasets = useOpsResource<{ items: ForestDataset[] }>(capabilities.includes("datasets") ? "datasets" : null);
  const resources = [overview, pipeline, failures, datasets];
  const loading = resources.some(resource => resource.loading);
  function refresh() {
    for (const resource of resources) resource.onRetry();
  }
  const poll = useEffectEvent(refresh);
  useEffect(() => {
    if (loading) return;
    const timer = window.setInterval(() => {
      if (!document.hidden) poll();
    }, 30_000);
    return () => window.clearInterval(timer);
  }, [loading]);

  const errors = resources.flatMap((resource, index) => resource.error ? [{ name: ["개요", "Dagster 진단", "실패 원인", "데이터셋"][index], message: resource.error }] : []);
  return { overview, pipeline, failures, datasets, loading, refresh, errors };
}

type Snapshot = ReturnType<typeof useOverviewResources>;

// 개요의 dagster 원천은 활성·정체 집계만 담당한다. 별도 조회의 원천은 응답별로 분리한다.
function dashboardMeta(meta: OpsMeta, { overview, pipeline, failures, datasets }: Snapshot) {
  const sources = [...(overview.meta?.sources ?? [])];
  function append(scope: string, response?: OpsMeta) {
    return response?.sources?.map(source => {
      const name = scope + " · " + source.name;
      sources.push({ ...source, name });
      return name;
    }) ?? [];
  }
  const runs = append("진단", pipeline.meta);
  const signatures = append("실패", failures.meta);
  const notices = append("신선도", datasets.meta);
  return {
    meta: { ...meta, sources },
    sources: {
      running: runs, queued: runs, delayed: runs, runs, app: runs, failures: signatures, failed24h: signatures,
      notices, stale: overview.meta?.sources?.filter(source => source.name !== "dagster").map(source => source.name) ?? [],
    },
  };
}

function dashboardData(state: Snapshot, capabilities: readonly string[], search: string) {
  const { overview, pipeline, failures, datasets } = state;
  const props: Partial<OpsDashboardProps> = {};
  const summary: OpsDashboardProps["summary"] = {};
  if (capabilities.includes("dagster")) {
    const { summary: counts, ...details } = pipelineSnapshot(pipeline.data, pipeline.meta, search);
    Object.assign(summary, counts);
    Object.assign(props, details);
  }
  if (capabilities.includes("failures")) {
    const { summary: counts, ...details } = failureSnapshot(failures.data?.items, failures.meta?.page);
    Object.assign(summary, counts);
    Object.assign(props, details);
  }
  if (capabilities.includes("datasets")) {
    if (!overview.data || overview.data.provided.includes("stale_datasets")) {
      const value = overview.data?.stale_datasets ?? null;
      summary.stale = { value, note: value == null ? "확인 불가" : "자료 지연·수집 실패 합계", href: opsHref("datasets"), warning: value != null && value > 0 };
    }
    props.notices = datasetNotices(datasets.data?.items);
  }
  return { ...props, summary };
}

export function Overview({ capabilities }: { capabilities: readonly string[] }) {
  const [search, setSearch] = useState("");
  const state = useOverviewResources(capabilities);
  const { overview, pipeline, failures, datasets, errors, loading, refresh } = state;
  const meta = overview.meta ?? pipeline.meta ?? failures.meta ?? datasets.meta;
  if (!meta) return <OpsScreenFallback slot="forest-overview" loading={loading}
    title="운영 개요를 확인할 수 없습니다." error={loading ? null : errors[0]?.message ?? "응답에 시각과 원천 정보가 없습니다."} onRetry={refresh} />;

  return <>
    <OpsDashboard {...dashboardMeta(meta, state)} {...dashboardData(state, capabilities, search)}
      live="polling" search={capabilities.includes("dagster") ? { label: "활성 실행에서 job · run ID 검색", submit: setSearch } : undefined} />
    {overview.data && <OverviewDetails data={overview.data} meta={overview.meta} capabilities={capabilities} />}
    <div className="flex flex-wrap items-center justify-end gap-2 text-xs text-text-secondary">
      {errors.length > 0 && <div role="status">{errors.map(({ name, message }) => <p key={name}>{name} · <ErrorText>{message}</ErrorText></p>)}</div>}
      <span>화면을 보는 동안 30초마다 조회</span>
      <Button variant="outline" size="sm" loading={loading} onClick={refresh}>개요 새로고침</Button>
    </div>
  </>;
}

function OverviewDetails({ data, meta, capabilities }: {
  data: ForestOverview; meta?: OpsMeta; capabilities: readonly string[];
}) {
  const pipeline = capabilities.includes("dagster");
  const status = rollupSources(meta?.sources, ["dagster"]).status;
  const count = (value: number | null) => status === "unavailable" ? "확인 불가" : value ?? "확인 불가";
  return <div className="grid gap-3 text-sm [overflow-wrap:anywhere]">
    <div className="flex flex-wrap gap-4">
      {capabilities.includes("failures") && data.provided.includes("open_signatures") &&
        <Link className="underline pointer-coarse:inline-flex pointer-coarse:min-h-11 pointer-coarse:items-center" href={opsHref("failures")}>미해결 원인(음소거 제외·수동 취소 포함) {data.open_signatures ?? "확인 불가"}</Link>}
      {pipeline && data.provided.includes("running_runs") && <span>활성 전체(대기 포함) {count(data.running_runs)}</span>}
      {pipeline && data.provided.includes("stalled_runs") && <span>정체 의심 {count(data.stalled_runs)}</span>}
    </div>
    {data.provided.includes("recent_actions") && <section>
      <h3 className="font-semibold">{data.recent_actions_scope === "all" ? "최근 동작" : "내 최근 동작"}</h3>
      {data.recent_actions?.length === 0 && <p>동작 기록이 없습니다.</p>}
      <ul>{data.recent_actions?.map(row => row.action_id && <li key={row.action_id} className="flex flex-wrap items-center gap-2">
        {row.result == null || row.result === "blocked"
          ? <OpsToneBadge entry={row.result == null ? { label: "처리 중", tone: "info" } : { label: "차단됨", tone: "warning" }} />
          : <OpsStatusBadge domain="action_result" value={row.result} />}
        {row.result === "blocked" ? <span>{opsActionLabel(row.action)}</span>
          : <Link className="underline pointer-coarse:inline-flex pointer-coarse:min-h-11 pointer-coarse:items-center" href={opsHref("action", row.action_id)}>{opsActionLabel(row.action)}</Link>}
        <span>{row.target_id}</span><span>{row.actor}</span><KstTime value={row.at} relative />
      </li>)}</ul>
    </section>}
  </div>;
}
