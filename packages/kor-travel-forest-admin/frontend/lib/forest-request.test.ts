import { afterEach, describe, expect, it, vi } from "vitest";
import { dateTime, forestGet } from "./forest-request";
import { getDagsterOverview, runStalled, statusLabel } from "./dagster";

afterEach(() => vi.unstubAllGlobals());
describe("저장 API 읽기", () => {
  it("시각은 한국 시간으로 보이고 잘못된 값은 확인되지 않음으로 보인다", () => {
    expect(dateTime("2026-12-28T15:00:00Z")).toContain("26. 12. 29.");
    expect(dateTime("bad-date")).toBe("확인되지 않음");
    expect(dateTime(null)).toBe("확인되지 않음");
  });
  it("429 보호 시간을 보존한다", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: "제한" }), { status: 429, headers: { "retry-after": "30" } })));
    await expect(forestGet("forest/providers")).rejects.toMatchObject({ status: 429, retryAfter: 30 });
  });
  it("요청 번호를 본문에서, 없으면 헤더에서 읽어 문구 끝에 붙인다", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(Response.json({ request_id: "body" }, { status: 500, headers: { "x-request-id": "header" } }))
      .mockResolvedValueOnce(Response.json({}, { status: 500, headers: { "x-request-id": "header" } })));
    await expect(forestGet("forest/providers")).rejects.toMatchObject({ requestId: "body", message: expect.stringMatching(/ \(요청 번호 body\)$/) });
    await expect(forestGet("forest/providers")).rejects.toMatchObject({ requestId: "header" });
  });
  it("영문/구조화된 서버 오류는 안내 문구로 바꾼다", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: [{ msg: "invalid" }] }), { status: 422 })));
    await expect(forestGet("forest/providers")).rejects.toThrow("검색 조건을 다시 확인");
  });
  it("조회 취소 signal을 전달한다", async () => {
    const fetcher = vi.fn().mockResolvedValue(new Response("{}")); vi.stubGlobal("fetch", fetcher);
    const controller = new AbortController(); await forestGet("forest/providers", controller.signal);
    expect(fetcher).toHaveBeenCalledWith("/api/forest/forest/providers", { cache: "no-store", signal: controller.signal });
  });
});
describe("수집 상태 표시", () => {
  it("공동 작업 성공을 개별 provider 성공과 구별한다", () => expect(statusLabel("shared_job_success")).toBe("공동 작업 성공"));
  it("상한 태그가 없는 실행은 한 시간을 넘기면 정체로 본다", () => {
    const run = { runId: "1", status: "STARTED", jobName: "trail_point_collection_job", startTime: 100, endTime: null };
    expect(runStalled(run, 3600 * 1000)).toBe(false);
    expect(runStalled(run, 3700 * 1000)).toBe(true);
  });
  it("잘못된 Ops HTTP 200 응답를 정상으로 표시하지 않는다", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ errors: [{ message: "failed" }] }))));
    await expect(getDagsterOverview()).rejects.toThrow("Dagster 작업 목록");
  });
});
