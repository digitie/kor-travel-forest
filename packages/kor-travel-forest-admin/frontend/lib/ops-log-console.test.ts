import { afterEach, expect, test, vi } from "vitest";
import { createOpsLogAdapter } from "@kor-travel/ui/ops";
import { fetchForestSystemLogs, loadForestLogs as loadLogs, loadForestTimeline as loadTimeline } from "./ops-log-console";

// OpsLogWorkspace와 같은 검증 경계를 통과한 응답을 확인한다.
const { loadLogs: loadForestLogs, loadTimeline: loadForestTimeline } = createOpsLogAdapter(
  { loadLogs, loadTimeline }, { requireFirstCursor: true },
);

const id = "12e45678-1234-4234-9234-123456789012";
const trace = "22e45678-1234-4234-9234-123456789012";
const meta = { request_id: trace, duration_ms: 4, generated_at: "2026-12-14T01:00:00Z" };
const signal = new AbortController().signal;
const first = { source: "all", minutes: 60, page_size: 9 } as const;

function reply(data: object, extra = {}) {
  const body = { data, meta: { ...meta, ...extra } };
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(Response.json(body)));
  return body;
}

afterEach(() => vi.unstubAllGlobals());

test.each(["all", "system", "run", "audit", "request"] as const)("원천 %s와 원문 필터·커서·취소 신호를 보낸다", async source => {
  const cursor = "page.+/=&한글";
  const q = "IC / 진입 50% & _+/? #구간";
  const body = reply({ items: [], first_cursor: "first" }, {
    page: { page_size: 9, next_cursor: "next" },
    sources: [{ name: "forest", status: "stale", checked_at: meta.generated_at }],
  });
  const result = await loadForestLogs({ ...first, source, q, cursor, min_level: "WARNING", minutes: 1440 }, signal);
  const [path, init] = vi.mocked(fetch).mock.calls[0];
  const url = new URL(String(path), "http://localhost");
  expect(url.pathname).toBe("/api/ops/logs/console");
  expect(Object.fromEntries(url.searchParams)).toEqual({
    source, q, cursor, min_level: "WARNING", page_size: "9", minutes: "1440",
  });
  expect(init?.signal).toBe(signal);
  expect(init?.cache).toBe("no-store");
  expect(result).toEqual(body);
  expect(result.data.counts).toBeUndefined();
  expect(result.meta.page?.total).toBeUndefined();
});

test("동일 커서 반복과 원천 혼입은 정상 페이지로 표시하지 않는다", async () => {
  reply({ items: [], first_cursor: "first" }, { page: { page_size: 9, next_cursor: "same" } });
  await expect(loadForestLogs({ ...first, cursor: "same" }, signal)).rejects.toThrow();
  reply({ first_cursor: "first", items: [{ source: "audit", level: "INFO", log_id: "a1", at: meta.generated_at, message: "test" }] }, { page: { page_size: 9 } });
  await expect(loadForestLogs({ ...first, source: "run" }, signal)).rejects.toThrow();
});

test("조회 자체의 추적 ID와 대상 요청 ID를 구별하고 부분 조회를 유지한다", async () => {
  const body = reply({ request_id: id, items: [{ kind: "request", ref: id, at: meta.generated_at, app: "forest", summary: "GET /ops" }] }, {
    sources: [{ name: "forest", status: "stale", reason: "TIMELINE_TRUNCATED", checked_at: meta.generated_at }],
  });
  const result = await loadForestTimeline(id, signal);
  expect(fetch).toHaveBeenCalledWith("/api/ops/timeline/" + id, { signal, cache: "no-store" });
  expect(result).toEqual(body);
  expect(result.data.http).toBeUndefined();
});

test("유효하지 않은 경로, 타 요청 응답, 요청 참조 불일치를 거절한다", async () => {
  reply({ request_id: trace, items: [] });
  await expect(loadForestTimeline("../logs", signal)).rejects.toThrow();
  expect(fetch).not.toHaveBeenCalled();
  await expect(loadForestTimeline(id, signal)).rejects.toThrow();
  reply({ request_id: id, items: [{ kind: "request", ref: trace, at: meta.generated_at, app: "forest", summary: "GET /ops" }] });
  await expect(loadForestTimeline(id, signal)).rejects.toThrow();
});

test.each([
  [null, null], ["first", 123], ["first", "first"], [" ", "next"], [{}, null],
])("잘못된 첫 커서 %j 또는 다음 커서 %j를 재사용하지 않는다", async (first_cursor, next_cursor) => {
  reply({ items: [], first_cursor }, { page: { page_size: 9, next_cursor } });
  await expect(loadForestLogs(first, signal)).rejects.toThrow();
});

test("검색 상한을 공용 안내로 연결하고 미허용 부가 열은 제외한다", async () => {
  reply({ first_cursor: "first", items: [{ source: "request", log_id: "r1", at: meta.generated_at,
    level: "INFO", message: "GET /ops", actor: "private", detail: { other: "private" } }] }, {
    page: { page_size: 9 }, sources: [{ name: "forest", status: "stale", reason: "LOG_SEARCH_TRUNCATED", checked_at: meta.generated_at }],
  });
  const result = await loadForestLogs({ ...first, q: "GET" }, signal);
  expect(result.meta.sources?.[0].reason).toBe("LOG_SEARCH_LIMIT");
  expect(result.data.items[0]).not.toHaveProperty("detail");
  expect(result.data.items[0]).not.toHaveProperty("actor");
});

test("취소된 검색·상세 요청은 서버로 보내지 않는다", async () => {
  const aborted = AbortSignal.abort();
  reply({});
  await expect(loadForestLogs(first, aborted)).rejects.toThrow();
  await expect(loadForestTimeline(id, aborted)).rejects.toThrow();
  expect(fetch).not.toHaveBeenCalled();
});

test("같은 ID를 쓰는 다른 원천은 구분하되 같은 원천의 중복은 거부한다", async () => {
  const row = { log_id: "same", at: meta.generated_at, level: "INFO", message: "item" };
  const send = (source: string) => reply({ first_cursor: "first",
    items: [{ ...row, source: "request" }, { ...row, source }] }, { page: { page_size: 9 } });
  send("audit");
  const result = await loadForestLogs(first, signal);
  expect(result.data.items.map(item => item.log_id)).toEqual(["request:same", "audit:same"]);
  send("request");
  await expect(loadForestLogs(first, signal)).rejects.toThrow();
});


test("실시간 첫 목록은 기간 커서 없이 시스템 검색 조건과 원장 위치를 전달한다", async () => {
  reply({ items: [] }, { ...meta, live_cursor: "41", ledger_id: "log-ledger" });
  const page = await fetchForestSystemLogs({
    filters: { source: "system", min_level: "WARNING", q: "경로 +&" }, pageSize: 50, cursor: null,
  }, signal);
  expect(fetch).toHaveBeenCalledWith("/api/ops/logs?" + new URLSearchParams({
    source: "system", min_level: "WARNING", q: "경로 +&", page_size: "50",
  }), { signal, cache: "no-store" });
  expect(page).toMatchObject({ liveCursor: "41", ledgerId: "log-ledger" });
});
