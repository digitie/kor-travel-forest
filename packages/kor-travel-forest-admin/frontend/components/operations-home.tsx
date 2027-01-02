"use client";

// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
// Derived-From: kor-travel-map@974e2d025 home-client.tsx 운영 요약·실행·상태 배치
import { OpsStatusBadge } from "@kor-travel/ui/ops";
import { ErrorText } from "@kor-travel/ui/request-id-note";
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
import { dagsterLocationUrl } from "@/lib/dagster-scope";
import { opsHref } from "@/lib/ops-console-client";
import { needsProviderAttention, neverCollected } from "@/lib/provider-status";
import { dateTime, forestGet } from "@/lib/forest-request";
import { useDagsterDiagnostics } from "./use-dagster-diagnostics";
import { HomeOpsMenu, useOpsAccess } from "./ops-navigation";
import { cn } from "@/lib/utils";

type Provider = {
  source: string; name: string; enabled: boolean; mode: string; status: string;
  last_success_at: string | null; error_code: string | null;
};
type ProviderOverview = {
  generated_at: string; items: Provider[];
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
const DOMAIN_LINKS = [
  ["/forests/recreation", "자연휴양림", "휴양림 위치·이용 정보"],
  ["/forests/courses", "숲길 코스", "등산·둘레길 코스의 선"],
  ["/forests/points", "숲길 지점", "전망·편의·안내 지점"],
  ["/forests/facilities", "휴양·공원 시설", "수목원·국립공원 시설 위치"],
  ["/forests/lists", "추천 명단", "명단에 든 숲·산 장소"],
] as const;

export function OperationsHome() {
  const { canDagster } = useOpsAccess();
  const { loading, refresh, errors, activeProviders, providers, attention, activeRuns, dagster, runningSchedules, failedRuns, recentRuns } = useOperationsOverview();
  return <>
    <PageHeader {...PAGE_HEADINGS["/"]} actions={<>
      <Button type="button" variant="outline" loading={loading} onClick={refresh}><RefreshCw aria-hidden="true" data-icon="inline-start" />새로고침</Button>
      {canDagster && <a className={cn(buttonVariants({ variant: "outline" }))} href={dagsterLocationUrl()} rel="noreferrer" target="_blank"><ExternalLink aria-hidden="true" data-icon="inline-start" />Dagster</a>}
    </>} />
    <OperationsSummary errors={errors} activeProviders={activeProviders} providers={providers} attention={attention} activeRuns={activeRuns} dagster={dagster} runningSchedules={runningSchedules} failedRuns={failedRuns} recentRuns={recentRuns} loading={loading} refresh={refresh} />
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
  const activeRuns = activeRunCounts(dagster?.activeRuns, dagster?.activeLimitReached);
  const recentRuns = dagster?.runs ?? [];
  const failedRuns = dagster ? recentRuns.filter((run) => run.status === "FAILURE").length : null;
  const runningSchedules = dagster?.schedules.filter((schedule) => schedule.scheduleState.status === "RUNNING").length;

  return { loading: loading || readingRuns, refresh, errors, activeProviders, providers, attention, activeRuns, dagster, runningSchedules, failedRuns, recentRuns };
}


function OperationsSummary({ errors, activeProviders, providers, attention, activeRuns, dagster, runningSchedules, failedRuns, recentRuns, loading, refresh }: Pick<ReturnType<typeof useOperationsOverview>, "errors" | "activeProviders" | "providers" | "attention" | "activeRuns" | "dagster" | "runningSchedules" | "failedRuns" | "recentRuns" | "loading" | "refresh">) {
  const { canDagster } = useOpsAccess();
  return (<div className="operations-home space-y-6">
      {Object.keys(errors).length ? <Alert variant="destructive">
        <AlertTitle>운영 요약 확인 필요</AlertTitle>
        <AlertDescription>
          {Object.entries(errors).map(([name, message]) => <p key={name}>{name} · <ErrorText>{message}</ErrorText></p>)}
          <p>확인하지 못한 값은 —로 표시됩니다.</p>
        </AlertDescription>
        <AlertActions>
          <Button size="sm" type="button" variant="outline" loading={loading} onClick={refresh}>다시 시도</Button>
        </AlertActions>
      </Alert> : null}
      <OperationsMetrics activeProviders={activeProviders} providers={providers} attention={attention} activeRuns={activeRuns} dagster={dagster} runningSchedules={runningSchedules} failedRuns={failedRuns} recentRuns={recentRuns} loading={loading} />
      <div className="grid min-w-0 gap-6 xl:grid-cols-[minmax(0,1fr)_22rem]">
        <div className="min-w-0 space-y-6">
          {canDagster && <RecentOperations recentRuns={recentRuns} dagster={dagster} loading={loading} />}
          <ProviderAttention attention={attention} providers={providers} loading={loading} />
        </div>
        <div className="min-w-0 space-y-6">
          <OperationsHealth providers={providers} loading={loading} dagster={dagster} />
          <HomeOpsMenu />
          <SectionCard title="숲·산 정보">
            <nav aria-label="숲·산 정보 바로가기" className="flex flex-col divide-y divide-border">
              {DOMAIN_LINKS.map(([href, label, caption]) => <Link className="flex flex-col gap-0.5 rounded-control py-2.5 text-sm font-medium text-text-primary first:pt-0 last:pb-0 hover:text-brand focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus" href={href} key={href}>
                {label}<span className="text-xs font-normal text-text-secondary">{caption}</span>
              </Link>)}
            </nav>
          </SectionCard>
        </div>
      </div>
    </div>);
}

type SummaryProps = NonNullable<Parameters<typeof OperationsSummary>[0]>;

/** 아직 받지 못한 값의 설명. 조회가 끝났는데 값이 없으면 받지 못한 것이다. */
const pendingCaption = (name: string, loading: boolean) => `${name} ${loading ? "확인 중" : "확인 불가"}`;

function pipelineCaption(counts: SummaryProps["activeRuns"], dagster: SummaryProps["dagster"], schedules: SummaryProps["runningSchedules"], loading: boolean) {
  if (!dagster) return pendingCaption("파이프라인 상태", loading);
  const queued = counts.queued == null ? "확인 불가" : counts.queued + "건";
  return `대기열 ${queued} · 스케줄 ${schedules ?? "확인 불가"} / ${dagster.schedules.length}개 사용`;
}

function OperationsMetrics({ activeProviders, providers, attention, activeRuns, dagster, runningSchedules, failedRuns, recentRuns, loading }: Pick<SummaryProps, "activeProviders" | "providers" | "attention" | "activeRuns" | "dagster" | "runningSchedules" | "failedRuns" | "recentRuns" | "loading">) {
  const { canDagster, canFailures } = useOpsAccess();
  return (<Card size="sm">
      <CardContent>
        <StatStrip size="lg" ariaLabel="운영 요약" className={HOME_STAT_COLUMNS} items={[
          { key: "sources", label: "활성 수집 소스", value: activeProviders?.length, unit: "개", href: "/collections", caption: providers ? `전체 ${providers.items.length}개 소스 · 확인 필요 ${attention?.length ?? 0}개 · 아직 받지 않음 ${providers.items.filter(neverCollected).length}개` : pendingCaption("수집 상태", loading), testId: "home-stat-sources" },
          ...(canDagster ? [
            { key: "pipeline", label: "실행 중", value: activeRuns.running, unit: "건", href: opsHref("dagster"), caption: pipelineCaption(activeRuns, dagster, runningSchedules, loading), testId: "home-stat-pipeline" },
            { key: "failures", label: "최근 실행 실패", value: failedRuns, unit: "건", href: canFailures ? opsHref("failures") : undefined, caption: dagster ? `조회한 최근 ${recentRuns.length}건 기준` : pendingCaption("최근 실행", loading), tone: failedRuns ? "destructive" as const : "neutral" as const, testId: "home-stat-failures" },
          ] : []),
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
  return (<SectionCard title="확인이 필요한 수집" description="수집에 실패했거나 값이 비어 들어온 자료입니다. 아직 받지 않은 자료는 위에 따로 셉니다.">
            {attention?.length ? <ul className="divide-y divide-border">{attention.map((item) => <li className="flex flex-col gap-1 py-3 first:pt-0 last:pb-0" key={item.source}>
              <div className="flex flex-wrap items-center gap-2">
                <strong className="text-sm font-medium text-text-primary">{item.name}</strong>
                <StatusBadge label={statusLabel(item.status)} status={item.status} tone="destructive" />
              </div>
              <p className="text-xs text-text-secondary">마지막 성공 {dateTime(item.last_success_at)}</p>
            </li>)}</ul> : <EmptyState size="sm" title={providers ? "확인이 필요한 수집 오류가 없습니다." : loading ? "수집 상태를 확인하는 중입니다…" : "수집 상태를 확인하지 못했습니다."} />}
          </SectionCard>);
}


function OperationsHealth({ providers, loading, dagster }: Pick<SummaryProps, "providers" | "loading" | "dagster">) {
  const { canDagster } = useOpsAccess();
  return (<SectionCard title="운영 상태">
            <DetailList columns={1} layout="inline" items={[
              { label: "저장 API", value: providers ? "응답 정상" : loading ? "확인 중" : "확인 실패" },
              ...(canDagster ? [{ label: "Dagster", value: dagster ? "응답 정상" : loading ? "확인 중" : "확인 실패" }] : []),
              { label: "수집 상태 확인", value: dateTime(providers?.generated_at) },
            ]} />
          </SectionCard>);
}
