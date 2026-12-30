// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import {
  createOpsActionStateStore, type FailureInboxProps, type FailureSignatureDetailProps,
} from "@kor-travel/ui/ops";

import { Failure, Failures } from "./ops-console-pipeline";

const sockets: FailureSocket[] = [];
class FailureSocket {
  onmessage?: (event: { data: string }) => void;
  sent: { id: string; subs: { sub_id: string; since: string }[] }[] = [];
  close = vi.fn();
  constructor() { sockets.push(this); }
  send(frame: string) { this.sent.push(JSON.parse(frame)); }
  receive(frame: object) { act(() => this.onmessage?.({ data: JSON.stringify(frame) })); }
}
function subscribe() {
  const socket = sockets.at(-1)!;
  socket.receive({ type: "hello", ledger_id: "ledger" });
  return socket;
}

let inbox: FailureInboxProps;
let detail: FailureSignatureDetailProps;
vi.mock("@kor-travel/ui/ops", async importOriginal => ({
  ...await importOriginal<typeof import("@kor-travel/ui/ops")>(),
  FailureInbox(props: FailureInboxProps) { inbox = props; return null; },
  FailureSignatureDetail(props: FailureSignatureDetailProps) { detail = props; return null; },
}));

const props = {
  actions: { run: vi.fn(), checkStatus: vi.fn() }, actionStore: createOpsActionStateStore(),
  liveEnabled: true, liveUrl: "wss://example.test/live",
};
const requests: { url: string; signal: AbortSignal; finish: (count: number) => void }[] = [];
beforeEach(() => {
  vi.useFakeTimers();
  vi.stubGlobal("WebSocket", FailureSocket);
  vi.stubGlobal("fetch", (url: string, { signal }: RequestInit) => {
    if (url === "/api/ops/live-ticket") return Promise.resolve(Response.json({ ticket: "test" }));
    return new Promise(resolve => {
      requests.push({ url, signal: signal!, finish(count) {
        const signature = { signature: "A:B", count_total: count };
        resolve(Response.json({
          data: { items: [signature], signature, occurrences: [] },
          meta: { live_cursor: String(count), ledger_id: "ledger" },
        }));
      } });
    });
  });
});
afterEach(() => {
  sockets.length = 0;
  cleanup();
  requests.length = 0;
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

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
  const socket = subscribe();
  expect(socket.sent[0]).toMatchObject({ type: "subscribe", subs: [{ topic: "failure.signature", since: "7" }] });
  for (const seq of ["8", "9", "10"]) {
    socket.receive({ type: "event", sub_ids: [socket.sent[0].subs[0].sub_id], topic: "failure.signature", key: "A:B", seq });
  }
  await tick();
  expect(requests).toHaveLength(3);
  expect(requests[2].url).toBe("/api/ops/failures?state=open&include_canceled=true&cursor=page%2B2&page_size=50");
  expect(inbox.items?.[0].count_total).toBe(7);
  await finish(9);
  await act(async () => initial.finish(2));
  expect(inbox.items?.[0].count_total).toBe(9);
});

test("다른 서명을 무시하고 만료 뒤 새 상세 응답의 위치로 재구독한다", async () => {
  render(<Failure {...props} id="A:B" />);
  await finish(7);
  const socket = subscribe();
  const sub = socket.sent[0].subs[0].sub_id;
  const event = { type: "event", sub_ids: [sub], topic: "failure.signature" };
  socket.receive({ ...event, seq: "8", key: "other" });
  await tick();
  expect(requests).toHaveLength(1);
  socket.receive({ ...event, seq: "9", key: "A:B" });
  await tick();
  expect(requests[1].url).toBe("/api/ops/failures/A%3AB");
  socket.receive({ type: "reset", sub_id: sub, reason: "cursor_expired" });
  await finish(3);
  expect(detail.data?.count_total).toBe(7);
  expect(socket.sent).toHaveLength(1);
  await tick();
  await finish(10);
  expect(detail.data?.count_total).toBe(10);
  expect(socket.sent.at(-1)).toMatchObject({ type: "subscribe", subs: [{ since: "10" }] });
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
  const socket = subscribe();
  socket.receive({ type: "error", id: socket.sent[0].id, code: "SUB_REJECTED" });
  expect(screen.getByText(/SUB_REJECTED/).textContent).toContain("15초");
  expect(socket.close).toHaveBeenCalledOnce();
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "실시간 다시 연결" })); });
  expect(verify).toHaveBeenCalledOnce();
  expect(sockets).toHaveLength(1);
  expect(requests).toHaveLength(approved ? 2 : 1);
  if (!approved) return;
  await finish(11);
  expect(sockets).toHaveLength(2);
  expect(subscribe().sent[0]).toMatchObject({ type: "subscribe", subs: [{ since: "11" }] });
  expect(screen.queryByText(/SUB_REJECTED/)).toBeNull();
});

test("실패함은 기본 25건이고 필터와 크기 변경 시 첫 쪽으로 돌아간다", () => {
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
