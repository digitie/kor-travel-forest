import { afterEach, expect, it, vi } from "vitest";

import { ApiError, read } from "./api";

afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers(); });
const answer = (status: number, headers = {}) => new Response(JSON.stringify({ status }), { status, headers });

it("몰려서 거절되면 서버가 말한 시간 뒤 한 번만 다시 묻는다", async () => {
  vi.useFakeTimers();
  const fetch = vi.fn().mockResolvedValueOnce(answer(429, { "Retry-After": "2" })).mockResolvedValueOnce(answer(200));
  vi.stubGlobal("fetch", fetch);
  const result = read("map", new AbortController().signal);
  await vi.advanceTimersByTimeAsync(1900);
  expect(fetch).toHaveBeenCalledTimes(1);
  await vi.advanceTimersByTimeAsync(200);
  await expect(result).resolves.toEqual({ status: 200 });
});

it("없는 장소는 다시 묻지 않는다", async () => {
  const fetch = vi.fn().mockImplementation(async () => answer(404));
  vi.stubGlobal("fetch", fetch);
  await expect(read("places/1", new AbortController().signal)).rejects.toEqual(new ApiError(404));
  expect(fetch).toHaveBeenCalledTimes(1);
});
