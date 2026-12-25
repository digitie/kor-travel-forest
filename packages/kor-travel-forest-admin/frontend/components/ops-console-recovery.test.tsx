// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import { ActionRecovery } from "./ops-console-recovery";

const id = "f74553e4-b136-46f6-a731-42fad6543dfa";
const detail = (reason_code: string | null = null) => Response.json({ data: {
  action: "run.cancel", target: { kind: "run", id: "run" }, action_id: id, result: "unknown", reason_code,
} }, { status: 202 });
const overview = (result: string | null) => Response.json({ data: {
  provided: ["recent_actions"], recent_actions: [{ action_id: id, result }],
} });

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test.each([
  ["ACTION_BLOCKED", "차단됨"], ["IDEMPOTENCY_IN_PROGRESS", "처리 중"],
])("409 %s는 일반 오류나 복구 양식 대신 상태를 보여 준다", async (code, label) => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(Response.json({ code, result: "blocked" }, { status: 409 })));
  render(<ActionRecovery id={id} />);
  await screen.findByText(label);
  expect(screen.queryByRole("alert")).toBeNull();
  expect(screen.queryByLabelText("복구 사유")).toBeNull();
  expect(fetch).toHaveBeenCalledTimes(1);
});

test("최근 동작이 처리 중이면 복구를 숨기고 만료 후 다시 조회해 미확정으로 바뀌면 허용한다", async () => {
  const calls = vi.fn().mockResolvedValueOnce(detail()).mockResolvedValueOnce(overview(null))
    .mockResolvedValueOnce(detail()).mockResolvedValueOnce(overview("unknown"));
  vi.stubGlobal("fetch", calls);
  render(<ActionRecovery id={id} />);
  await screen.findByText("처리 중");
  expect(screen.queryByLabelText("복구 사유")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "상태 다시 조회" }));
  await screen.findByLabelText("복구 사유");
  expect(calls.mock.calls.map(([url]) => url)).toEqual([
    "/api/ops/actions/" + id, "/api/ops/overview", "/api/ops/actions/" + id, "/api/ops/overview",
  ]);
});

test.each([
  ["최근 열 건에 같은 ID가 없을 때", () => Response.json({ data: {
    recent_actions: Array.from({ length: 10 }, (_, i) => ({ action_id: "other-" + i, result: null })),
  } }), "IDEMPOTENCY_IN_PROGRESS"],
  ["보조 개요 조회가 실패할 때", () => new Response(null, { status: 503 }), "ACTION_COMPLETED"],
] as const)("%s 상세 미확정 동작의 수동 복구만 허용하고 409를 다시 시도하지 않는다", async (_, snapshot, code) => {
  const calls = vi.fn().mockResolvedValueOnce(detail()).mockResolvedValueOnce(snapshot())
    .mockResolvedValueOnce(Response.json({ result: "blocked", code }, { status: 409 }));
  vi.stubGlobal("fetch", calls);
  render(<ActionRecovery id={id} />);
  const reason = await screen.findByLabelText("복구 사유");
  expect(screen.getByText(/처리 중일 수 있습니다.*서버가 복구 가능 여부를 다시 확인합니다/)).toBeTruthy();
  expect(calls).toHaveBeenCalledTimes(2);
  fireEvent.change(reason, { target: { value: "중단된 동작의 상태를 확인했습니다" } });
  fireEvent.click(screen.getByRole("button", { name: "복구 요청" }));
  await screen.findByText(/복구 요청이 거부되었습니다/);
  expect(calls).toHaveBeenNthCalledWith(3, "/api/ops/actions/" + id + "/recover", expect.objectContaining({
    method: "POST", body: JSON.stringify({ reason: "중단된 동작의 상태를 확인했습니다" }),
  }));
  expect(calls).toHaveBeenCalledTimes(3);
});

test("복구 결과를 확인하지 못하면 요청 번호를 보인다", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(detail("DAGSTER_UNKNOWN"))
    .mockResolvedValueOnce(new Response(null, { status: 502, headers: { "x-request-id": "req-recover-1" } })));
  render(<ActionRecovery id={id} />);
  fireEvent.change(await screen.findByLabelText("복구 사유"), { target: { value: "중단된 동작의 상태를 확인했습니다" } });
  fireEvent.click(screen.getByRole("button", { name: "복구 요청" }));
  await screen.findByText("req-recover-1");
});

test("원인 코드가 있는 미확정 결과는 최근 표본 밖에서도 복구할 수 있다", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(detail("DAGSTER_UNKNOWN")));
  render(<ActionRecovery id={id} />);
  await screen.findByLabelText("복구 사유");
  expect(fetch).toHaveBeenCalledTimes(1);
});

test("관리자가 연 남의 동작은 누가 했는지 보이고 미확정이어도 복구 양식이 없다", async () => {
  const { data } = await detail().json();
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(Response.json({ data: { ...data, actor_name: "다른 관리자", read_only: true } })));
  render(<ActionRecovery id={id} />);
  await screen.findByText("다른 관리자 계정이 한 동작입니다. 읽기만 할 수 있습니다.");
  expect(screen.getByText(/결과 미확정/)).toBeTruthy();
  expect(screen.queryByLabelText("복구 사유")).toBeNull();
  expect(fetch).toHaveBeenCalledTimes(1);
});

test("끝나지 않은 남의 동작도 누가 했는지 보인다", async () => {
  const { data } = await detail("IDEMPOTENCY_IN_PROGRESS").json();
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(Response.json({ data: { ...data, actor_name: "다른 관리자", read_only: true } })));
  render(<ActionRecovery id={id} />);
  await screen.findByText("처리 중");
  expect(screen.getByText("다른 관리자 계정이 한 동작입니다. 읽기만 할 수 있습니다.")).toBeTruthy();
  expect(screen.queryByLabelText("복구 사유")).toBeNull();
});

test("운영자가 남의 번호를 열면 찾을 수 없다고만 보이고 개요로 돌아갈 수 있다", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(Response.json({ code: "ACTION_NOT_FOUND" }, { status: 404 })));
  render(<ActionRecovery id={id} />);
  await screen.findByText("동작을 찾을 수 없습니다.");
  expect(screen.getByRole("link", { name: "운영 개요로 돌아가기" }).getAttribute("href")).toBe("/ops?view=overview");
  expect(screen.queryByRole("button")).toBeNull();
});
