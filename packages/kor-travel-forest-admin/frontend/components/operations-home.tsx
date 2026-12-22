"use client";

// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
// Derived-From: kor-travel-map@974e2d025 home-client.tsx 운영 요약·실행·상태 배치
import { OpsStatusBadge } from "@kor-travel/ui/ops";
import type { ColumnDef } from "@kor-travel/ui/virtual-table";
import { ExternalLink, RefreshCw } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { PAGE_HEADINGS } from "@/components/admin-nav";
import { PageHeader } from "@/components/admin-shell";
import { DetailList } from "@/components/detail-list";
import { EmptyState } from "@/components/empty-state";
import { SectionCard } from "@/components/section-card";
import { StatStrip } from "@/components/stat-strip";
import { StatusBadge } from "@/components/status-badge";
import { Alert, AlertActions, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { buttonVariants } from "@/components/ui/button-variants";
import { Card, CardContent } from "@/components/ui/card";
import { DataTable } from "@/components/ui/data-table";
import { activeRunCounts, JOB_LABELS, statusLabel, type DagsterOverview } from "@/lib/dagster";
import { dagsterLocationUrl, dagsterJobRunsUrl } from "@/lib/dagster-scope";
import { opsHref } from "@/lib/ops-console-client";
import { needsProviderAttention } from "@/lib/provider-status";
import { analyticsRefreshView, type AnalyticsRefreshStatus } from "@/lib/analytics-refresh";
import { dateTime, forestGet } from "@/lib/journey";
import { useDagsterDiagnostics } from "./use-dagster-diagnostics";
import { HomeOpsMenu, useOpsAccess } from "./ops-navigation";
import { cn } from "@/lib/utils";

type Provider = {
  source: string; name: string; enabled: boolean; mode: string; status: string;
  last_success_at: string | null; next_due_at: string | null; error_code: string | null;
};
type ProviderOverview = {
  generated_at: string; items: Provider[];
  kric_coverage?: { station_count: number; linked_station_count: number; expected_snapshots: number; stored_snapshots: number; fresh_snapshots: number } | null;
  airport_analytics_cache?: AnalyticsRefreshStatus | null;
};
type DagsterRun = DagsterOverview["runs"][number];

const HOME_STAT_COLUMNS = "grid-cols-1 sm:grid-cols-2 xl:grid-cols-4";
const RUN_COLUMNS: ColumnDef<DagsterRun, unknown>[] = [
  {
    id: "job",
    accessorKey: "jobName",
    header: "작업",
    enableSorting: false,
    cell: ({ row }) => (
      <Link className="text-brand underline-offset-4 hover:underline" href={opsHref("job", row.original.jobKey)}>
        {JOB_LABELS[row.original.jobName] ?? row.original.jobName}
      </Link>
    ),
  },
  {
    id: "status",
    accessorKey: "status",
    header: "상태",
    enableSorting: false,
    cell: ({ row }) => <OpsStatusBadge domain="run" value={row.original.status} />,
  },
  {
    id: "startedAt",
    accessorKey: "startTime",
    header: "시작 시각",
    enableSorting: false,
    cell: ({ row }) => (
      <span className="text-text-secondary tabular-nums">
        {dateTime(row.original.startTime ? new Date(row.original.startTime * 1000).toISOString() : null)}
      </span>
    ),
  },
  {
    id: "run",
    accessorKey: "runId",
    header: "실행",
    enableSorting: false,
    cell: ({ row }) => (
      <Link className="text-brand underline-offset-4 hover:underline" href={opsHref("run", row.original.runId)}>상세</Link>
    ),
  },
];
const TRAFFIC_LINKS = [
  ["/map", "교통 지도", "역·공항·터미널 위치"],
  ["/highways", "고속도로", "지도·소통·돌발"],
  ["/fuel/statistics", "유가 통계", "지역·고속도로 가격 비교"],
  ["/flights", "비행·공항", "주차 현황과 출도착"],
] as const;

export function OperationsHome() {
  const { canDagster } = useOpsAccess();
  const { loading, refresh, errors, activeProviders, providers, attention, activeRuns, dagster, runningSchedules, failedRuns, recentRuns, coverage } = useOperationsOverview();
  return <>
    <PageHeader {...PAGE_HEADINGS["/"]} actions={<>
      <Button type="button" variant="outline" loading={loading} onClick={refresh}><RefreshCw aria-hidden="true" data-icon="inline-start" />새로고침</Button>
      {canDagster && <a className={cn(buttonVariants({ variant: "outline" }))} href={dagsterLocationUrl()} rel="noreferrer" target="_blank"><ExternalLink aria-hidden="true" data-icon="inline-start" />Dagster</a>}
    </>} />
    <OperationsSummary errors={errors} activeProviders={activeProviders} providers={providers} attention={attention} activeRuns={activeRuns} dagster={dagster} runningSchedules={runningSchedules} failedRuns={failedRuns} recentRuns={recentRuns} coverage={coverage} loading={loading} refresh={refresh} />
  </>;
}


// 조회·선택·요청 수명은 이 도메인 훅이, 아래 컴포넌트는 표현을 소유한다.
function useOperationsOverview() {
  const [providers, setProviders] = useState<ProviderOverview | null>(null);
  const [providerErrors, setErrors] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(true);
  const [reload, setReload] = useState(0);
  // 저장된 수집 상태는 권한 확인과 독립적이다. 각 요청은 취소 후 결과를 버린다.
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    forestGet<ProviderOverview>("forest/providers", signal).then(
      value => { if (!signal.aborted) setProviders(value); },
      reason => {
        if (signal.aborted) return;
        setErrors(previous => ({ ...previous, "수집 상태": reason instanceof Error ? reason.message : "조회 실패" }));
      },
    ).finally(() => { if (!signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [reload]);
  const { dagster, loading: readingRuns, error } = useDagsterDiagnostics(reload);
  const errors = error ? { ...providerErrors, "파이프라인": error } : providerErrors;
  function refresh() {
    setProviders(null); setErrors({}); setLoading(true); setReload((value) => value + 1);
  }
  const activeProviders = providers?.items.filter((item) => item.enabled && item.mode === "scheduled");
  const attention = providers?.items.filter(needsProviderAttention);
  const coverage = providers?.kric_coverage;
  const activeRuns = activeRunCounts(dagster?.activeRuns, dagster?.activeLimitReached);
  const recentRuns = dagster?.runs ?? [];
  const failedRuns = dagster ? recentRuns.filter((run) => run.status === "FAILURE").length : null;
  const runningSchedules = dagster?.schedules.filter((schedule) => schedule.scheduleState.status === "RUNNING").length;

  return { loading: loading || readingRuns, refresh, errors, activeProviders, providers, attention, activeRuns, dagster, runningSchedules, failedRuns, recentRuns, coverage };
}


function OperationsSummary({ errors, activeProviders, providers, attention, activeRuns, dagster, runningSchedules, failedRuns, recentRuns, coverage, loading, refresh }: Pick<ReturnType<typeof useOperationsOverview>, "errors" | "activeProviders" | "providers" | "attention" | "activeRuns" | "dagster" | "runningSchedules" | "failedRuns" | "recentRuns" | "coverage" | "loading" | "refresh">) {
  const { canDagster } = useOpsAccess();
  return (<div className="operations-home space-y-6">
      {Object.keys(errors).length ? <Alert variant="destructive">
        <AlertTitle>운영 요약 확인 필요</AlertTitle>
        <AlertDescription>
          {Object.entries(errors).map(([name, message]) => <p key={name}>{name} · {message}</p>)}
          <p>확인하지 못한 값은 —로 표시됩니다.</p>
        </AlertDescription>
        <AlertActions>
          <Button size="sm" type="button" variant="outline" loading={loading} onClick={refresh}>다시 시도</Button>
        </AlertActions>
      </Alert> : null}
      <AnalyticsRefreshAlert providers={providers} />
      <OperationsMetrics activeProviders={activeProviders} providers={providers} attention={attention} activeRuns={activeRuns} dagster={dagster} runningSchedules={runningSchedules} failedRuns={failedRuns} recentRuns={recentRuns} coverage={coverage} />
      <div className="grid min-w-0 gap-6 xl:grid-cols-[minmax(0,1fr)_22rem]">
        <div className="min-w-0 space-y-6">
          {canDagster && <RecentOperations recentRuns={recentRuns} dagster={dagster} loading={loading} />}
          <ProviderAttention attention={attention} providers={providers} loading={loading} />
        </div>
        <div className="min-w-0 space-y-6">
          <OperationsHealth providers={providers} loading={loading} dagster={dagster} coverage={coverage} />
          <HomeOpsMenu />
          <SectionCard title="교통 정보">
            <nav aria-label="교통 정보 바로가기" className="flex flex-col divide-y divide-border">
              {TRAFFIC_LINKS.map(([href, label, caption]) => <Link className="flex flex-col gap-0.5 rounded-control py-2.5 text-sm font-medium text-text-primary first:pt-0 last:pb-0 hover:text-brand focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus" href={href} key={href}>
                {label}<span className="text-xs font-normal text-text-secondary">{caption}</span>
              </Link>)}
            </nav>
          </SectionCard>
        </div>
      </div>
    </div>);
}

type SummaryProps = NonNullable<Parameters<typeof OperationsSummary>[0]>;

function pipelineCaption(counts: SummaryProps["activeRuns"], dagster: SummaryProps["dagster"], schedules: SummaryProps["runningSchedules"]) {
  if (!dagster) return "파이프라인 상태 확인 중";
  const queued = counts.queued == null ? "확인 불가" : counts.queued + "건";
  return `대기열 ${queued} · 스케줄 ${schedules ?? 0} / ${dagster.schedules.length}개 사용`;
}

function OperationsMetrics({ activeProviders, providers, attention, activeRuns, dagster, runningSchedules, failedRuns, recentRuns, coverage }: Pick<SummaryProps, "activeProviders" | "providers" | "attention" | "activeRuns" | "dagster" | "runningSchedules" | "failedRuns" | "recentRuns" | "coverage">) {
  const { canDagster, canFailures } = useOpsAccess();
  return (<Card size="sm">
      <CardContent>
        <StatStrip size="lg" ariaLabel="운영 요약" className={HOME_STAT_COLUMNS} items={[
          { key: "sources", label: "활성 수집 소스", value: activeProviders?.length, unit: "개", href: "/collections", caption: providers ? `전체 ${providers.items.length}개 소스 · 확인 필요 ${attention?.length ?? 0}개` : "수집 상태 확인 중", testId: "home-stat-sources" },
          ...(canDagster ? [
            { key: "pipeline", label: "실행 중", value: activeRuns.running, unit: "건", href: opsHref("dagster"), caption: pipelineCaption(activeRuns, dagster, runningSchedules), testId: "home-stat-pipeline" },
            { key: "failures", label: "최근 실행 실패", value: failedRuns, unit: "건", href: canFailures ? opsHref("failures") : undefined, caption: dagster ? `조회한 최근 ${recentRuns.length}건 기준` : "최근 실행 확인 중", tone: failedRuns ? "destructive" as const : "neutral" as const, testId: "home-stat-failures" },
          ] : []),
          { key: "timetables", label: "도시철도 시간표", value: coverage?.fresh_snapshots, unit: "역·요일", href: "/rail/metro", caption: coverage ? `필요 ${coverage.expected_snapshots.toLocaleString()}개 · 저장 ${coverage.stored_snapshots.toLocaleString()}개` : "저장 범위 확인 중", testId: "home-stat-timetables" },
        ]} />
      </CardContent>
      </Card>);
}


function RecentOperations({ recentRuns, dagster, loading }: Pick<SummaryProps, "recentRuns" | "dagster" | "loading">) {
  const runsEmptyTitle = !dagster
    ? loading ? "최근 실행을 확인하는 중입니다…" : "최근 실행을 확인하지 못했습니다."
    : "최근 실행 기록이 없습니다.";
  return (<SectionCard title="최근 실행" ariaLabel="최근 실행" description="이 Forest 코드 위치의 최근 실행입니다." actions={<Link className={cn(buttonVariants({ variant: "ghost", size: "sm" }))} href={opsHref("dagster")}>전체 실행</Link>}>
            <DataTable
              ariaLabel="조회 결과"
              columns={RUN_COLUMNS}
              data={recentRuns.slice(0, 8)}
              emptyState={{ title: runsEmptyTitle }}
              getRowId={(run) => run.runId}
              isLoading={!dagster && loading}
              manualSorting={false}
            />
            {dagster?.warning ? <p className="text-xs text-text-secondary" role="status">{dagster.warning}</p> : null}
          </SectionCard>);
}


function ProviderAttention({ attention, providers, loading }: Pick<SummaryProps, "attention" | "providers" | "loading">) {
  return (<SectionCard title="확인이 필요한 수집" description="실패와 수집 이력 부재를 구분해 확인합니다.">
            {attention?.length ? <ul className="divide-y divide-border">{attention.map((item) => <li className="flex flex-col gap-1 py-3 first:pt-0 last:pb-0" key={item.source}>
              <div className="flex flex-wrap items-center gap-2">
                <strong className="text-sm font-medium text-text-primary">{item.name}</strong>
                <StatusBadge label={statusLabel(item.status)} status={item.status} tone="destructive" />
              </div>
              <p className="text-xs text-text-secondary">마지막 성공 {dateTime(item.last_success_at)}{item.next_due_at ? ` · 다음 평가 ${dateTime(item.next_due_at)}` : ""}</p>
            </li>)}</ul> : <EmptyState size="sm" title={providers ? "확인이 필요한 수집 오류가 없습니다." : loading ? "수집 상태를 확인하는 중입니다…" : "수집 상태를 확인하지 못했습니다."} />}
          </SectionCard>);
}


// 날짜까지(MM.DD HH:MM) — 갱신이 오래 멈췄으면 시각만으로는 오늘처럼 읽힌다.
function analyticsClock(iso: string | null) {
  return iso && Number.isFinite(Date.parse(iso))
    ? new Date(iso).toLocaleString("ko-KR", { timeZone: "Asia/Seoul", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false })
    : "확인되지 않음";
}

// 공항 통계 사전집계 갱신이 밀리면(갱신 실패·lock 경합 건너뜀이 이어짐) 운영 요약 맨 위에 알린다.
// 같은 판정으로 공항 수집 run에 `kortravel/analytics-refresh` 태그와 결과 metadata가 붙는다(run은 SUCCESS).
function AnalyticsRefreshAlert({ providers }: Pick<SummaryProps, "providers">) {
  const { canDagster } = useOpsAccess();
  const view = analyticsRefreshView(providers?.airport_analytics_cache, analyticsClock);
  if (!view?.alerting) return null;
  return (<Alert data-testid="analytics-refresh-alert" variant={view.tone === "destructive" ? "destructive" : "default"}>
      <AlertTitle>공항 통계 사전집계 {view.label}</AlertTitle>
      <AlertDescription>
        <p>{view.detail}</p>
        <p>공항 수집 실행의 사전집계 갱신 결과(갱신 오류·lock 경합 건너뜀)를 확인하세요.</p>
      </AlertDescription>
      {canDagster && <AlertActions>
        <a className={cn(buttonVariants({ variant: "outline", size: "sm" }))} href={dagsterJobRunsUrl("realtime_collection_job")} rel="noreferrer" target="_blank">
          <ExternalLink aria-hidden="true" data-icon="inline-start" />공항 수집 실행
        </a>
      </AlertActions>}
    </Alert>);
}

function OperationsHealth({ providers, loading, dagster, coverage }: Pick<SummaryProps, "providers" | "loading" | "dagster" | "coverage">) {
  const { canDagster } = useOpsAccess();
  const analytics = analyticsRefreshView(providers?.airport_analytics_cache, analyticsClock);
  return (<SectionCard title="운영 상태">
            <DetailList columns={1} layout="inline" items={[
              { label: "저장 API", value: providers ? "응답 정상" : loading ? "확인 중" : "확인 실패" },
              ...(canDagster ? [{ label: "Dagster", value: dagster ? "응답 정상" : loading ? "확인 중" : "확인 실패" }] : []),
              { label: "공항 통계 사전집계", value: analytics ? <span className="flex flex-col items-start gap-1" data-testid="analytics-refresh-status">
                <StatusBadge label={analytics.label} status={providers?.airport_analytics_cache?.status} tone={analytics.tone} />
                <span className="text-xs text-text-secondary">{analytics.detail}</span>
              </span> : null },
              { label: "시간표 역 연결", value: coverage ? `${coverage.linked_station_count.toLocaleString()} / ${coverage.station_count.toLocaleString()}역` : null },
              { label: "수집 상태 확인", value: dateTime(providers?.generated_at) },
            ]} />
          </SectionCard>);
}
