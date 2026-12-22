import { NextRequest } from "next/server";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { POST } from "./route";
import { proxy } from "@/proxy";
import { refreshPublicFuel } from "@/lib/public-fuel";

const origin = "https://fuel.example";
const endpoint = `${origin}/api/public/forest/refresh`;
const fetchUpstream = vi.fn();

function post({ from = origin, body = '{"station_id":12}', contentType = "application/json" } = {}) {
  return new NextRequest(endpoint, {
    method: "POST",
    headers: { origin: from, "content-type": contentType, authorization: "Bearer untrusted", cookie: "browser=untrusted" },
    body,
  });
}

beforeEach(() => {
  vi.stubEnv("FOREST_UI_MODE", "public");
  vi.stubEnv("FUEL_REFRESH_INTERNAL_URL", "http://fuel-internal.test:9999/alternate-path");
  vi.stubEnv("FUEL_REFRESH_INTERNAL_TOKEN", "fixture-only-fuel-manual-refresh-token");
  vi.stubEnv("FUEL_REFRESH_PUBLIC_ORIGIN", origin);
  fetchUpstream.mockReset();
  vi.stubGlobal("fetch", fetchUpstream);
});

afterEach(() => { vi.unstubAllEnvs(); vi.unstubAllGlobals(); });

it("공개 Fuel에서 수동 갱신 경로만 POST를 허용한다", () => {
  expect(proxy(post()).headers.get("x-middleware-next")).toBe("1");
  expect(proxy(new NextRequest(`${origin}/api/public/forest/places`, { method: "POST" })).status).toBe(405);
});

it("지정한 내부 경로에 서버 전용 토큰과 JSON만 전달한다", async () => {
  const output = { results: [{ station_id: 12, status: "updated" }] };
  fetchUpstream.mockResolvedValue(Response.json(output));
  const response = await POST(post());
  expect(response.status).toBe(200);
  expect(await response.json()).toEqual(output);
  expect(fetchUpstream).toHaveBeenCalledTimes(1);
  const [target, config] = fetchUpstream.mock.calls[0];
  expect(String(target)).toBe("http://fuel-internal.test:9999/v1/internal/fuel/refresh");
  expect(config).toMatchObject({ method: "POST", body: '{"station_id":12}', credentials: "omit", redirect: "error" });
  expect(config.headers).toEqual({
    authorization: "Bearer fixture-only-fuel-manual-refresh-token", "content-type": "application/json", accept: "application/json",
  });
});

it("시 단위 브라우저 조회가 끝난 뒤 내부 정리까지 기다린다", async () => {
  vi.useFakeTimers();
  const timeout = vi.spyOn(AbortSignal, "timeout").mockImplementation((milliseconds) => {
    const controller = new AbortController();
    setTimeout(() => controller.abort(), milliseconds);
    return controller.signal;
  });
  try {
    fetchUpstream.mockImplementation((_target, { signal }: { signal: AbortSignal }) =>
      new Promise<Response>((resolve, reject) => {
        const timer = setTimeout(() => resolve(Response.json({ results: [{ station_id: 12, status: "updated" }] })), 55_000);
        signal.addEventListener("abort", () => {
          clearTimeout(timer);
          reject(signal.reason);
        }, { once: true });
      }));
    const result = POST(post());
    await vi.advanceTimersByTimeAsync(15_000);
    const response = await result;
    expect(response.status).toBe(200);
    expect(response.headers.get("content-encoding")).toBe("identity");
    expect(response.headers.get("cache-control")).toBe("no-store, no-transform");
    const reader = response.body!.getReader();
    const decoder = new TextDecoder();
    expect(decoder.decode((await reader.read()).value)).toMatch(/^ +$/);
    await vi.advanceTimersByTimeAsync(10_000);
    expect(decoder.decode((await reader.read()).value)).toMatch(/^ +$/);
    await vi.advanceTimersByTimeAsync(30_000);
    let body = "";
    for (;;) {
      const chunk = await reader.read();
      if (chunk.done) break;
      body += decoder.decode(chunk.value);
    }
    expect(JSON.parse(body)).toEqual({ results: [{ station_id: 12, status: "updated" }] });
  } finally {
    timeout.mockRestore();
    vi.useRealTimers();
  }
});

it("응답을 스트리밍하는 동안 연결이 닫히면 업스트림을 취소한다", async () => {
  vi.useFakeTimers();
  try {
    let upstreamSignal: AbortSignal | undefined;
    fetchUpstream.mockImplementation((_target, { signal }: { signal: AbortSignal }) => {
      upstreamSignal = signal;
      return new Promise((_resolve, reject) => signal.addEventListener("abort", () => reject(signal.reason), { once: true }));
    });
    const pending = POST(post());
    await vi.advanceTimersByTimeAsync(15_000);
    await (await pending).body?.cancel();
    expect(upstreamSignal?.aborted).toBe(true);
  } finally {
    vi.useRealTimers();
  }
});

it("연결 유지 이후의 업스트림 오류를 화면에서 해석한다", async () => {
  vi.useFakeTimers();
  try {
    fetchUpstream.mockImplementation(() =>
      new Promise(resolve => setTimeout(() => resolve(Response.json({}, { status: 429 })), 31_000)));
    const pending = POST(post());
    await vi.advanceTimersByTimeAsync(15_000);
    const response = await pending;
    const body = response.text();
    await vi.advanceTimersByTimeAsync(16_000);
    expect(response.status).toBe(200);
    const raw = await body;
    expect(JSON.parse(raw)).toEqual({ error_status: 429 });
    fetchUpstream.mockResolvedValue(new Response(raw));
    await expect(refreshPublicFuel({ station_id: 12 })).rejects.toMatchObject({
      status: 429, message: "잠시 뒤 다시 시도해 주세요.",
    });
  } finally {
    vi.useRealTimers();
  }
});

it("다른 출처, 큰 본문과 설정하지 않은 기능은 업스트림을 호출하지 않는다", async () => {
  expect((await POST(post({ from: "https://other.example" }))).status).toBe(403);
  expect((await POST(post({ body: JSON.stringify({ value: "a".repeat(4097) }) }))).status).toBe(400);
  expect((await POST(post({ contentType: "text/plain" }))).status).toBe(415);
  vi.stubEnv("FUEL_REFRESH_INTERNAL_TOKEN", "");
  expect((await POST(post())).status).toBe(503);
  expect(fetchUpstream).not.toHaveBeenCalled();
});

it("호출 한도 응답에서는 재시도 시각을 전달하고 공급자 메시지를 숨긴다", async () => {
  fetchUpstream.mockResolvedValue(Response.json({ detail: "upstream private" }, { status: 429, headers: { "retry-after": "30" } }));
  const response = await POST(post());
  expect(response.status).toBe(429);
  expect(response.headers.get("retry-after")).toBe("30");
  expect(await response.json()).toEqual({ detail: "잠시 뒤 다시 시도해 주세요." });
});
