// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import { CollectionSchedules } from "./collection-schedules";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

test("수집 목록과 시간표를 운영 API로 읽고 부하 화면으로 잇는다", async () => {
  const get = vi.fn(async (path: string) => Response.json(path.endsWith("timeline")
    ? { status: 503 } : { data: { items: [] }, meta: {} }, { status: path.endsWith("timeline") ? 503 : 200 }));
  vi.stubGlobal("fetch", get);
  render(<CollectionSchedules view={{ name: "list" }} />);
  expect(await screen.findByText("수집 0개")).not.toBeNull();
  expect(await screen.findByText("시간표를 읽지 못했습니다.")).not.toBeNull();
  expect(get.mock.calls.map(([path]) => path).sort()).toEqual(["/api/ops/collections", "/api/ops/collections/timeline"]);
  expect(screen.getByRole("link", { name: "부하" }).getAttribute("href")).toBe("/ops/x/schedules/load");
});
