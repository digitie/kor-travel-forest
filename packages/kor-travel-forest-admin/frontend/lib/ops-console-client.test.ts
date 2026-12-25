import { afterEach, expect, test, vi } from "vitest";
import { discardAdminView } from "./admin-logout";
import { checkOpsAction, getOpsTicket, pollOps, readActionDetail, readOps, recoverOpsAction, submitOpsAction } from "./ops-console-client";

vi.mock("./admin-logout", () => ({ discardAdminView: vi.fn() }));

afterEach(() => {
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

test.each(["calls/c_1", "logs?source=request", "timeline/request", "live/events?subs=log.tail"])(
  "토큰 거부로 숨긴 404에서 보호 화면을 폐기한다 (%s)", async path => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(Response.json({ detail: "missing" }, { status: 404 })));
    await expect(readOps(path)).rejects.toThrow("404");
    expect(discardAdminView).toHaveBeenCalledOnce();
  },
);

test("조회 권한을 잃으면 화면을 폐기하고 없는 호출은 조회 오류만 표시한다", async () => {
  vi.stubGlobal("fetch", vi.fn()
    .mockResolvedValueOnce(Response.json({ code: "CALL_NOT_FOUND" }, { status: 404 }))
    .mockResolvedValueOnce(Response.json({ code: "OPS_UNAVAILABLE" }, { status: 404 })));
  await expect(readOps("calls/c_1")).rejects.toThrow("CALL_NOT_FOUND");
  expect(discardAdminView).not.toHaveBeenCalled();
  await expect(readOps("calls/inbound")).rejects.toThrow("OPS_UNAVAILABLE");
  expect(discardAdminView).toHaveBeenCalledOnce();
});

test("취소된 조회는 무시하고 실패 상세의 은폐 404도 세션을 폐기한다", async () => {
  vi.stubGlobal("fetch", vi.fn().mockImplementation(() => Response.json({}, { status: 404 })));
  await expect(readOps("calls/inbound", AbortSignal.abort())).rejects.toThrow("404");
  expect(discardAdminView).not.toHaveBeenCalled();
  await expect(readOps("failures/missing")).rejects.toThrow("404");
  expect(discardAdminView).toHaveBeenCalledOnce();
});

test("처리 중인 동작은 같은 키로 확인하고 실제 차단과 구별한다", async () => {
  const calls = vi.fn()
    .mockResolvedValueOnce(Response.json({ code: "IDEMPOTENCY_IN_PROGRESS", result: "blocked" }, { status: 409 }))
    .mockResolvedValueOnce(Response.json({ code: "IDEMPOTENCY_KEY_MISMATCH", result: "blocked" }, { status: 409 }));
  vi.stubGlobal("fetch", calls);
  const target = { kind: "job", id: "forest:refresh" };
  const intent = { actionId: "same-key", target, action: "job.launch", dry_run: false };
  expect(await submitOpsAction(intent)).toMatchObject({ result: "unknown", reason_code: "IDEMPOTENCY_IN_PROGRESS" });
  const [url, init] = calls.mock.calls[0];
  expect(url).toBe("/api/ops/actions");
  expect(new Headers(init.headers).get("idempotency-key")).toBe(intent.actionId);
  expect(JSON.parse(init.body)).toEqual({ action: intent.action, target: { kind: "job", id: "refresh" }, dry_run: false });
  expect(await checkOpsAction(intent.actionId)).toMatchObject({ result: "blocked", reason_code: "IDEMPOTENCY_KEY_MISMATCH" });
  expect(calls.mock.calls[1][0]).toBe("/api/ops/actions/same-key");
});

test("BFF의 거부는 확정하고 서버 장애는 미확정으로 남긴다", async () => {
  vi.stubGlobal("fetch", vi.fn()
    .mockResolvedValueOnce(Response.json({ code: "DENIED" }, { status: 403 }))
    .mockResolvedValueOnce(Response.json({ result: "blocked" }, { status: 503 })));
  expect(await checkOpsAction("key")).toMatchObject({ result: "rejected", reason_code: "DENIED" });
  await expect(checkOpsAction("key")).rejects.toThrow();
});

test("실시간 폴링은 중단 신호와 권한 거부 상태를 보존한다", async () => {
  const signal = new AbortController().signal;
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(Response.json({}, { status: 403 })));
  await expect(pollOps("sub+/=", signal)).rejects.toMatchObject({ status: 403 });
  expect(fetch).toHaveBeenCalledWith("/api/ops/live/events?subs=sub%2B%2F%3D", { signal, cache: "no-store" });
});

test.each(["failure.ack", "failure.mute", "failure.unmute"])("실패 동작 %s은 서명과 멱등 키를 보존한다", async action => {
  const calls = vi.fn().mockResolvedValue(Response.json({ data: { result: "accepted" } }));
  vi.stubGlobal("fetch", calls);
  const target = { kind: "failure_signature", id: "CANCELED:timeout:a" };
  const params = action === "failure.mute" ? { hours: 3 } : action === "failure.ack" ? { memo: "검토" } : {};
  await submitOpsAction({ actionId: "same-key", action, target, params, reason: "운영 점검" });
  const [url, init] = calls.mock.calls[0];
  expect(url).toBe("/api/ops/actions");
  expect(new Headers(init.headers).get("idempotency-key")).toBe("same-key");
  expect(JSON.parse(init.body)).toEqual({ action, target: { kind: "signature", id: target.id }, params, reason: "운영 점검" });
  expect(target.kind).toBe("failure_signature");
});

test("찾을 수 없는 동작은 화면을 폐기하지 않는다", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => Response.json({ code: "ACTION_NOT_FOUND" }, { status: 404 })));
  expect(await readActionDetail("a", new AbortController().signal)).toEqual({ data: { result: "missing" } });
  expect(await checkOpsAction("a")).toMatchObject({ result: "rejected", reason_code: "ACTION_NOT_FOUND" });
  expect(await recoverOpsAction("a", "검토")).toMatchObject({ result: "rejected", reason_code: "ACTION_NOT_FOUND" });
  expect(discardAdminView).not.toHaveBeenCalled();
});

test.each([
  [401, "ACTION_NOT_FOUND"], [403, "ACTION_NOT_FOUND"], [404, "OPS_UNAVAILABLE"], [404, "ROUTE_NOT_FOUND"], [404, undefined],
])("동작 제출·결과·상세·복구에서 권한 거부 %i(%s)는 화면을 폐기한다", async (status, code) => {
  vi.stubGlobal("fetch", vi.fn(async () => Response.json({ code }, { status })));
  await submitOpsAction({ actionId: "a", action: "failure.ack", target: { kind: "failure_signature", id: "sig" } });
  await checkOpsAction("a");
  await expect(readActionDetail("a", new AbortController().signal)).rejects.toThrow();
  await recoverOpsAction("a", "검토");
  expect(discardAdminView).toHaveBeenCalledTimes(4);
});

test.each(["overview", "dagster/schedules", "dagster/runs/r", "failures", "datasets"])(
  "읽기 거절 시 운영 화면 전체를 폐기한다 (%s)", async path => {
    vi.stubGlobal("fetch", vi.fn(async () => Response.json({ code: "SCOPE_DENIED" }, { status: 403 })));
    await expect(readOps(path)).rejects.toThrow();
    expect(discardAdminView).toHaveBeenCalledOnce();
  },
);

test("실시간 연결 미설정은 폴링을 유지하고 권한 거부만 화면을 폐기한다", async () => {
  vi.stubGlobal("fetch", vi.fn()
    .mockResolvedValueOnce(Response.json({ code: "LIVE_UNAVAILABLE" }, { status: 404 }))
    .mockResolvedValueOnce(Response.json({ code: "SESSION_REQUIRED" }, { status: 401 })));
  await expect(getOpsTicket()).rejects.toMatchObject({ status: 404 });
  expect(discardAdminView).not.toHaveBeenCalled();
  await expect(getOpsTicket()).rejects.toMatchObject({ status: 401 });
  expect(discardAdminView).toHaveBeenCalledOnce();
});
