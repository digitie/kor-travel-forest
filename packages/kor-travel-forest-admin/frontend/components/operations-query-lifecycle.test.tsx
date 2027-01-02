// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { OpsMenuProvider } from "./ops-navigation";
import { OperationsHome } from "./operations-home";
import { CollectionStatus } from "./collection-status";
import { forestGet } from "@/lib/forest-request";
import { getDagsterOverview, type DagsterOverview } from "@/lib/dagster";
vi.mock("@/lib/forest-request", async (original) => ({ ...await original<typeof import("@/lib/forest-request")>(), forestGet: vi.fn() }));
vi.mock("@/lib/dagster", async (original) => ({ ...await original<typeof import("@/lib/dagster")>(), getDagsterOverview: vi.fn() }));
function deferred<T>() { let resolve!: (value: T) => void; return { promise: new Promise<T>(done => { resolve = done; }), resolve: (value: T) => resolve(value) }; }
const provider = { source: "sample", name: "검증 수집원", enabled: true, mode: "scheduled", status: "ok", last_success_at: null, error_code: null, job_name: null, interval_seconds: null, last_started_at: null };
const providers = { generated_at: "2026-11-11T00:00:00Z", items: [provider] };
let host: HTMLDivElement, root: Root;
beforeEach(() => { Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true }); host = document.createElement("div"); document.body.append(host); root = createRoot(host); vi.mocked(forestGet).mockReset(); vi.mocked(getDagsterOverview).mockReset(); });
afterEach(async () => { vi.unstubAllGlobals(); await act(async () => root.unmount()); host.remove(); });

test("홈은 Dagster가 늦어도 먼저 완료된 제공기관 요약을 표시한다", async () => {
  const pipeline = deferred<DagsterOverview>();
  vi.mocked(forestGet).mockResolvedValue(providers); vi.mocked(getDagsterOverview).mockReturnValue(pipeline.promise);
  vi.stubGlobal("fetch", vi.fn(async () => Response.json({ data: { capabilities: ["dagster"] } })));
  await act(async () => root.render(<OpsMenuProvider scope="/"><OperationsHome /></OpsMenuProvider>));
  expect(getDagsterOverview).toHaveBeenCalledTimes(1);
  expect(host.querySelector('a[href="/ops?view=failures"]')).toBeNull();
  expect(host.querySelector('[data-testid="home-stat-sources"]')?.textContent).toContain("1");
  expect(host.querySelector('[data-testid="home-stat-pipeline"]')?.textContent).toContain("상태 확인 중");
});

test("홈은 Dagster 조회가 실패로 끝나면 확인 중이 아니라 확인 불가로 적는다", async () => {
  vi.mocked(forestGet).mockResolvedValue(providers); vi.mocked(getDagsterOverview).mockRejectedValue(new Error("unavailable"));
  vi.stubGlobal("fetch", vi.fn(async () => Response.json({ data: { capabilities: ["dagster"] } })));
  await act(async () => root.render(<OpsMenuProvider scope="/"><OperationsHome /></OpsMenuProvider>));
  expect(host.querySelector('[data-testid="home-stat-pipeline"]')?.textContent).toContain("파이프라인 상태 확인 불가");
  expect(host.querySelector('[data-testid="home-stat-failures"]')?.textContent).toContain("최근 실행 확인 불가");
  expect(host.querySelector('[data-testid="home-stat-sources"]')?.textContent).not.toContain("확인 불가");
});

test("수집 상태는 한 조회가 늦어도 성공한 조회를 표시하고 해제 시 두 요청을 취소한다", async () => {
  const pipeline = deferred<DagsterOverview>();
  vi.mocked(forestGet).mockResolvedValue(providers); vi.mocked(getDagsterOverview).mockReturnValue(pipeline.promise);
  vi.stubGlobal("fetch", vi.fn(async () => Response.json({ data: { capabilities: ["dagster"] } })));
  await act(async () => root.render(<OpsMenuProvider scope="/collections"><CollectionStatus /></OpsMenuProvider>));
  expect(host.querySelector('.provider-list')?.textContent).toContain("검증 수집원");
  const providerSignal = vi.mocked(forestGet).mock.calls[0][1];
  const dagsterSignal = vi.mocked(getDagsterOverview).mock.calls[0][0];
  await act(async () => root.render(null));
  expect(providerSignal?.aborted).toBe(true); expect(dagsterSignal?.aborted).toBe(true);
});

test("운영 개요만 허용한 홈은 Dagster 진단과 파이프라인·실패 링크를 생략한다", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => Response.json({ data: { capabilities: ["overview"] } })));
  vi.mocked(forestGet).mockResolvedValue(providers);
  await act(async () => root.render(<OpsMenuProvider scope="/"><OperationsHome /></OpsMenuProvider>));
  expect(getDagsterOverview).not.toHaveBeenCalled();
  expect(host.querySelector('a[href="/ops"]')).not.toBeNull();
  expect(host.querySelector('a[href*="dagster"], a[href*="view=failures"]')).toBeNull();
  expect(host.querySelector('[data-testid="home-stat-pipeline"]')).toBeNull();
  expect(host.querySelector('[data-testid="home-stat-sources"]')?.textContent).toContain("1");
});

test("홈은 아직 받지 않은 자료를 확인할 일과 따로 센다", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => Response.json({ data: { capabilities: ["overview"] } })));
  vi.mocked(forestGet).mockResolvedValue({ ...providers, items: [provider, { ...provider, source: "new", name: "새 자료", status: "not_collected" },
    { ...provider, source: "broken", name: "고장 난 자료", status: "failed", error_code: "PROVIDER_AUTH" }] });
  await act(async () => root.render(<OpsMenuProvider scope="/"><OperationsHome /></OpsMenuProvider>));
  expect(host.querySelector('[data-testid="home-stat-sources"]')?.textContent).toContain("확인 필요 1개 · 아직 받지 않음 1개");
  expect(host.textContent).toContain("고장 난 자료");
  expect(host.textContent).not.toContain("새 자료");
});

test("수집 상태도 Dagster 권한이 없으면 제공기관만 표시한다", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => Response.json({ data: { capabilities: ["overview"] } })));
  vi.mocked(forestGet).mockResolvedValue(providers);
  await act(async () => root.render(<OpsMenuProvider scope="/collections"><CollectionStatus /></OpsMenuProvider>));
  expect(getDagsterOverview).not.toHaveBeenCalled();
  expect(host.querySelector(".provider-list")?.textContent).toContain("검증 수집원");
  expect(host.querySelector('a[href*="dagster"], a[href*="view=run"]')).toBeNull();
});

test("홈은 실행 중과 대기열을 분리하고 시작·취소 중인 실행을 합산하지 않는다", async () => {
  const activeRuns = ["QUEUED", "QUEUED", "STARTED", "NOT_STARTED", "STARTING", "CANCELING"].map((status, index) => ({
    runId: String(index), jobName: "job", status, startTime: null, endTime: null,
  }));
  vi.stubGlobal("fetch", vi.fn(async () => Response.json({ data: { capabilities: ["dagster"] } })));
  vi.mocked(forestGet).mockResolvedValue(providers);
  vi.mocked(getDagsterOverview).mockResolvedValue({ runs: [], activeRuns, activeLimitReached: false, schedules: [] });
  await act(async () => root.render(<OpsMenuProvider scope="/"><OperationsHome /></OpsMenuProvider>));
  const metric = host.querySelector('[data-testid="home-stat-pipeline"]')?.textContent;
  expect(metric).toContain("실행 중");
  expect(metric).toContain("1건");
  expect(metric).toContain("대기열 2건");
});

test("홈과 수집 상태의 Dagster 오류는 코드 없이 설명과 요청 번호를 보인다", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => Response.json({ data: { capabilities: ["dagster"] } })));
  vi.mocked(forestGet).mockResolvedValue(providers);
  vi.mocked(getDagsterOverview).mockRejectedValue(Object.assign(new Error("조회 실패 (DAGSTER_UNAVAILABLE)"), { status: 503, requestId: "req-1" }));
  await act(async () => root.render(<OpsMenuProvider scope="/"><OperationsHome /></OpsMenuProvider>));
  const home = host.querySelector('[data-slot="alert"]')?.textContent;
  expect(home).toContain("Dagster에서 실행 상태를 가져오지 못했습니다.요청 번호req-1");
  expect(home).not.toContain("DAGSTER_UNAVAILABLE");
  await act(async () => root.render(<OpsMenuProvider scope="/collections"><CollectionStatus /></OpsMenuProvider>));
  const alert = host.querySelector('p[role="alert"]');
  expect(alert?.firstChild?.textContent).toBe("Dagster에서 실행 상태를 가져오지 못했습니다.요청 번호req-1");
  expect(alert?.querySelector("span.block")?.textContent).toContain("이전 결과가 있으면");
});
