// @vitest-environment jsdom
// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
import { EChartsLineChart } from "@kor-travel/ui/echarts-line-chart";
import { getInstanceByDom } from "echarts/core";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, test, vi } from "vitest";

test("공용 선 차트가 앱의 실제 ECharts에 SVG 렌더러와 유가 시간축을 등록한다", async () => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.stubGlobal("ResizeObserver", class { observe() {} disconnect() {} });
  vi.stubGlobal("matchMedia", () => ({ matches: false, addEventListener() {}, removeEventListener() {} }));
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(600);
  vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(300);
  const host = document.createElement("div");
  const root = createRoot(host);
  const options = {
    xAxis: { type: "time" }, yAxis: { type: "value" },
    series: [{ id: "average", type: "line", data: [[1, 1500], [2, 1600]] }],
  };
  let chart: ReturnType<typeof getInstanceByDom>;
  try {
    await act(async () => root.render(
      <EChartsLineChart renderer="svg" data={[]} config={{}} animation={false} chartOptions={options} />,
    ));
    const mount = host.querySelector<HTMLElement>("[_echarts_instance_]")!;
    expect(mount.querySelector("svg")).not.toBeNull();
    chart = getInstanceByDom(mount)!;
    expect(chart.getOption()).toMatchObject({ xAxis: [{ type: "time" }], series: [{ id: "average" }] });
  } finally {
    await act(async () => root.unmount());
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  }
  expect(chart.isDisposed()).toBe(true);
});
