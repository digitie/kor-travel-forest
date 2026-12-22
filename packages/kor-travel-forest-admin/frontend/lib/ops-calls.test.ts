import { afterEach, expect, test, vi } from "vitest";
import { fetchCalls, fetchInbound, fetchOutbound, loadCall } from "./ops-calls";

const at = "2026-12-14T00:00:00Z";
const id = "f8cf702e-5749-43b1-9443-017711876402";
const signal = new AbortController().signal;
const query = { cursor: "page+/=", pageSize: 20, filters: {} };
const call = {
  call_id: "c_1", method: "GET", started_at: at, ended_at: at, target: "api.example",
  operation: "/public?q=private-query", duration_ms: 54, url: "https://private-url.example",
};
const request = { request_log_id: "r_1", request_id: id, method: "GET", at, status: 200, duration_ms: 1 };
const sources = [{ status: "stale", name: "forest", checked_at: at, reason: "PARTIAL" }];

function reply(data: unknown, page: unknown = { page_size: 20, next_cursor: "next" }) {
  const body = { data, meta: { request_id: id, duration_ms: 1, page, sources } };
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(Response.json(body)));
}

afterEach(() => vi.unstubAllGlobals());

test("대상 집계는 실제 마지막 호출과 원천 상태를 사용한다", async () => {
  reply({ window_from: at, window_to: "2026-12-15T00:00:00Z", items: [
    { target: "api.example", calls: 123, errors: 2, last_call_at: at, last_error_at: "2026-12-13T00:00:00Z" },
  ] });
  const result = await fetchOutbound(signal);
  expect(result.data.targets).toEqual([{ target: "api.example", calls: 123, errors: 2, last_call_at: at }]);
  expect(result.sources).toEqual(sources);
  expect(fetch).toHaveBeenCalledWith("/api/ops/calls/outbound", { signal, cache: "no-store" });
});

test("호출 필터·커서·취소 신호를 전달하고 상세와 목록 URL을 가린다", async () => {
  const data = { ...call, raw_responses: [{ id: 4, endpoint: "private-endpoint", source: "forest",
    received_at: at, parse_status: "received", payload: "private-body" }] };
  reply({ items: [data] });
  const result = await fetchCalls({ ...query, filters: { target: call.target } }, signal);
  const [path, init] = vi.mocked(fetch).mock.calls[0];
  expect(String(path)).toBe("/api/ops/calls/outbound/list?cursor=page%2B%2F%3D&page_size=20&target=api.example");
  expect(init?.signal).toBe(signal);
  expect(result.nextCursor).toBe("next");
  expect(result.items[0].operation).toBe("/public");
  expect(JSON.stringify(result.items)).not.toContain("private");
  reply(data);
  const detail = await loadCall("c_1", signal);
  expect(detail.data.call).toEqual(result.items[0]);
  expect(detail.data.receipts[0].source).toBe("forest");
  expect(JSON.stringify(detail)).not.toContain("private");
});

test.each([["/safe?private#hash", "/safe"], ["//private", "—"], ["https://private", "—"]])(
  "인바운드 경로 %s의 공개 열만 JSON에 포함한다", async (route, expected) => {
    reply({ items: [{ ...request, route, actor: "private", bytes_out: 42, client: "private", url: "private" }] });
    const result = await fetchInbound(query, signal);
    expect(result.items).toEqual([{ ...request, route: expected }]);
    expect(result.sources).toEqual(sources);
    expect(result.nextCursor).toBe("next");
  },
);

test("잘못된 응답과 반복 커서를 빈 목록으로 바꾸지 않는다", async () => {
  reply({ window_from: at, window_to: at });
  await expect(fetchOutbound(signal)).rejects.toThrow();
  for (const page of [null, { page_size: 21 }, { page_size: 20, next_cursor: query.cursor }]) {
    reply({ items: [] }, page);
    await expect(fetchInbound(query, signal)).rejects.toThrow();
  }
});

test("목록 경로와 다른 호출 ID로 상세를 열지 않는다", async () => {
  reply({ ...call, raw_responses: [] });
  for (const name of ["..", "inbound", "outbound", "../logs", "outbound/list"]) {
    await expect(loadCall(name, signal)).rejects.toThrow();
  }
  expect(fetch).not.toHaveBeenCalled();
  await expect(loadCall("c_other", signal)).rejects.toThrow();
});

test("확장 HTTP 메서드도 페이지와 상세에서 보존한다", async () => {
  const extended = { ...call, method: "M-SEARCH" };
  reply({ items: [call, { ...extended, call_id: "c_2" }] });
  expect((await fetchCalls({ ...query, filters: { target: null } }, signal)).items.map(row => row.method)).toEqual(["GET", "M-SEARCH"]);
  reply({ ...extended, raw_responses: [] });
  expect((await loadCall("c_1", signal)).data.call.method).toBe("M-SEARCH");
  reply({ items: [{ ...request, route: "/safe", method: "custom2_!+" }] });
  expect((await fetchInbound(query, signal)).items[0].method).toBe("custom2_!+");
});

test.each(["", "BAD METHOD", "GET/", "GET\n"])("잘못된 메서드 %j는 거부한다", async method => {
  reply({ items: [{ ...request, route: "/safe", method }] });
  await expect(fetchInbound(query, signal)).rejects.toThrow();
});

test("호출 원천의 중복 행과 요청 취소를 공용 경계에서 거부한다", async () => {
  const page = { ...query, filters: { target: call.target } };
  reply({ items: [call, call] });
  await expect(fetchCalls(page, signal)).rejects.toThrow();
  await expect(fetchCalls(page, AbortSignal.abort())).rejects.toThrow();
  expect(fetch).toHaveBeenCalledTimes(1);
});
