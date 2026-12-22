// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import {
  createOpsActionStateStore, type FailureInboxProps, type FailureSignatureDetailProps,
  type UseOpsLiveOptions,
} from "@kor-travel/ui/ops";

import { Failure, Failures } from "./ops-console-pipeline";

let live: UseOpsLiveOptions;
let inbox: FailureInboxProps;
let detail: FailureSignatureDetailProps;
vi.mock("@kor-travel/ui/ops", async importOriginal => ({
  ...await importOriginal<typeof import("@kor-travel/ui/ops")>(),
  useOpsLive(options: UseOpsLiveOptions) {
    live = options;
    return { state: options.transport === "polling" ? "polling" : "live" };
  },
  FailureInbox(props: FailureInboxProps) { inbox = props; return null; },
  FailureSignatureDetail(props: FailureSignatureDetailProps) { detail = props; return null; },
}));

const props = {
  actions: { run: vi.fn(), checkStatus: vi.fn() }, actionStore: createOpsActionStateStore(),
  liveEnabled: true, liveUrl: "wss://example.test/live",
};
const requests: { url: string; signal: AbortSignal; fail: () => void; finish: (count: number) => void }[] = [];
beforeEach(() => {
  vi.useFakeTimers();
  vi.stubGlobal("fetch", (url: string, { signal }: RequestInit) => new Promise(resolve => {
    requests.push({ url, signal: signal!, fail: () => resolve(Response.json({}, { status: 500 })), finish(count) {
      const signature = { signature: "A:B", count_total: count };
      resolve(Response.json({
        data: { items: [signature], signature, occurrences: [] },
        meta: { live_cursor: String(count), ledger_id: "ledger" },
      }));
    } });
  }));
});
afterEach(() => {
  cleanup();
  requests.length = 0;
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

function event(key = "A:B") {
  live.onEvent("failures", {
    topic: "failure.signature", key, kind: "signature.recurred", seq: "42",
    data: { count_total: 1 }, sub_ids: [], ts: "2026-12-13T00:00:00Z",
  });
}
const tick = (ms = 200) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
const finish = (count: number) => act(async () => { requests.at(-1)!.finish(count); });

test("목록 이벤트를 모아 현재 필터와 페이지를 다시 읽고 늦은 이전 응답을 무시한다", async () => {
  render(<Failures {...props} />);
  const initial = requests[0];
  act(() => {
    inbox.onFiltersChange({ state: "open", include_canceled: true });
    inbox.onPageSize!(50);
    inbox.onNext("page+2");
  });
  expect(initial.signal.aborted).toBe(true);
  await finish(7);
  expect(live.subs).toEqual([{ name: "failures", topic: "failure.signature", since: "7", ledgerId: "ledger" }]);
  event(); event(); event();
  await tick();
  expect(requests).toHaveLength(3);
  expect(requests[2].url).toBe("/api/ops/failures?state=open&include_canceled=true&cursor=page%2B2&page_size=50");
  expect(inbox.items?.[0].count_total).toBe(7);
  await finish(9);
  await act(async () => initial.finish(2));
  expect(inbox.items?.[0].count_total).toBe(9);
});

test.each(["success", "error"])("상세 조회 도중 커서 만료 시 이전 응답(%s)을 버리고 새 조회에서 재개한다", async result => {
  render(<Failure {...props} id="A:B" />);
  await finish(7);
  event("other");
  await tick();
  expect(requests).toHaveLength(1);
  event();
  await tick();
  expect(requests[1].url).toBe("/api/ops/failures/A%3AB");
  const resume = vi.fn();
  event(); event();
  live.onReset("failures", "cursor_expired", resume);
  if (result === "error") await act(async () => { requests[1].fail(); });
  else await finish(3);
  expect(detail.data?.count_total).toBe(7);
  expect(live.subs[0].since).toBe("7");
  expect(resume).not.toHaveBeenCalled();
  await tick();
  expect(requests).toHaveLength(3);
  await finish(10);
  expect(detail.data?.count_total).toBe(10);
  expect(resume).toHaveBeenCalledWith("10", "ledger");
});

test.each([true, false])("실시간 연결 없이 REST 갱신 및 종료 정리 (토픽 %s)", async liveEnabled => {
  const view = render(<Failures {...props} liveEnabled={liveEnabled} liveUrl={null} />);
  await finish(4);
  expect(live.enabled).toBe(liveEnabled);
  expect(live.transport).toBe("polling");
  await tick(16_000);
  expect(requests).toHaveLength(2);
  await tick(16_000);
  expect(requests).toHaveLength(2);
  view.unmount();
  expect(requests[1].signal.aborted).toBe(true);
  await tick(32_000);
  expect(requests).toHaveLength(2);
});

test("거절된 구독은 재개하지 않고 상세를 주기적으로 다시 읽는다", async () => {
  render(<Failure {...props} id="A:B" />);
  await finish(4);
  const resume = vi.fn();
  act(() => live.onReset("failures", "error:FORBIDDEN", resume));
  expect(live.enabled).toBe(false);
  await tick(16_000);
  expect(requests[1].url).toBe("/api/ops/failures/A%3AB");
  await finish(8);
  expect(detail.data?.count_total).toBe(8);
  expect(resume).not.toHaveBeenCalled();
});

test("수동 취소만 있는 쪽은 자동으로 넘기지 않고 다음 커서와 포함 선택을 유지한다", async () => {
  const items = [{ signature: "CANCELED:manual:m" }];
  const page = { page_size: 25, next_cursor: "more", total: 11 };
  const fetch = vi.fn(async () => Response.json({ data: { items }, meta: { page } }));
  vi.stubGlobal("fetch", fetch);
  await act(async () => { render(<Failures {...props} />); });
  expect(fetch).toHaveBeenCalledWith("/api/ops/failures?include_canceled=true&page_size=25", expect.anything());
  expect(inbox.items).toEqual([]);
  expect(inbox.meta?.page?.next_cursor).toBe("more");
  expect(inbox.meta?.page?.total).toBeNull();
  expect(fetch).toHaveBeenCalledTimes(1);
  act(() => inbox.onFiltersChange({ include_canceled: true }));
  expect(inbox.items?.map(item => item.signature)).toEqual(["CANCELED:manual:m"]);
  expect(inbox.meta?.page?.total).toBe(11);
});

test("실패함 기본 목록에도 시간 초과 자동 취소가 남는다", async () => {
  const items = ["CANCELED:manual:job", "CANCELED:max_runtime:job", "normal"].map(signature => ({ signature }));
  vi.stubGlobal("fetch", vi.fn(async () => Response.json({ data: { items }, meta: {} })));
  await act(async () => { render(<Failures {...props} />); });
  expect(inbox.items?.map(item => item.signature)).toEqual(["CANCELED:max_runtime:job", "normal"]);
});

test.each([false, true])("권한 확인과 새 위치를 받은 뒤에만 실패 구독 재시작 (승인 %s)", async approved => {
  const verify = vi.fn(async () => approved ? "confirmed" : null);
  render(<Failures {...props} verify={verify} />);
  await finish(4);
  act(() => live.onReset("failures", "error:SUB_REJECTED", vi.fn()));
  expect(screen.getByText(/SUB_REJECTED/).textContent).toContain("15초");
  expect(live.enabled).toBe(false);
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "실시간 다시 연결" })); });
  expect(verify).toHaveBeenCalledOnce();
  expect(live.enabled).toBe(false);
  expect(requests).toHaveLength(approved ? 2 : 1);
  if (!approved) return;
  await finish(11);
  expect(live.enabled).toBe(true);
  expect(live.subs[0]).toMatchObject({ since: "11", ledgerId: "ledger" });
  expect(screen.queryByText(/SUB_REJECTED/)).toBeNull();
});

test("교통 실패함은 기본 25건이고 필터와 크기 변경 시 첫 쪽으로 돌아간다", () => {
  render(<Failures {...props} />);
  expect(inbox.pageSize).toBe(25);
  expect(inbox.pageSizes).toContain(25);
  expect(requests.at(-1)?.url).toContain("page_size=25");
  act(() => inbox.onNext("second"));
  expect(inbox.hasPrev).toBe(true);
  act(() => inbox.onFiltersChange({ state: "open" }));
  expect(inbox.hasPrev).toBe(false);
  expect(requests.at(-1)?.url).not.toContain("cursor=");
  act(() => inbox.onNext("third"));
  act(() => inbox.onPageSize!(50));
  expect(inbox.hasPrev).toBe(false);
  expect(requests.at(-1)?.url).toContain("state=open");
  expect(requests.at(-1)?.url).not.toContain("cursor=");
});
