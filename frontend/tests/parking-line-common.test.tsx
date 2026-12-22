// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
import { render, screen, waitFor } from "@testing-library/react";
import { getInstanceByDom } from "echarts/core";
import type { EChartsLineChartProps } from "@kor-travel/ui/echarts-line-chart";
import { ParkingLineCanvas } from "@/components/evilcharts/parking-line-canvas";
import { historyLineOptions } from "@/components/evilcharts/parking-line-options";

// jsdom에서는 렌더러만 SVG로 바꿔 공용 차트와 앱의 ECharts 등록을 함께 검증한다.
vi.mock("@kor-travel/ui/echarts-line-chart", async importOriginal => {
  const { EChartsLineChart } = await importOriginal<typeof import("@kor-travel/ui/echarts-line-chart")>();
  const SvgChart = (props: EChartsLineChartProps<Record<string, unknown>>) =>
    <EChartsLineChart {...props} renderer="svg" />;
  return { EChartsLineChart: Object.assign(SvgChart, { Line: EChartsLineChart.Line }) };
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

test("공용 차트에서 관측 0·결측·공휴일과 테마 전환을 유지하고 해제한다", async () => {
  vi.stubGlobal("ResizeObserver", class { observe() {} disconnect() {} });
  vi.stubGlobal("matchMedia", () => ({ matches: false, addEventListener() {}, removeEventListener() {} }));
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(960);
  vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(280);
  const points = [0, null, 7].map((value, i) => ({
    bucket_at: `2026-12-15T0${i}:00:00Z`, available_spaces: value ?? 0, occupied_spaces: 0,
    total_spaces: 10, lot_observations: value === null ? 0 : 1, x: 18 + i * 462, y: 20,
  }));
  const options = historyLineOptions({
    points, width: 960, bands: [{ name: "공휴일", day_type: "holiday", x: 18, width: 462 }], activeIndex: 0,
  });
  const view = render(<ParkingLineCanvas options={options} height={280} label="잔여 주차면" />);
  const host = screen.getByRole("img", { name: "잔여 주차면" });
  const mount = host.querySelector<HTMLElement>("[_echarts_instance_]")!;
  const chart = getInstanceByDom(mount)!;
  expect(mount.querySelector("svg")).not.toBeNull();
  expect(chart.getOption()).toMatchObject({
    xAxis: [{ min: 18, max: 942 }],
    series: [{ id: "parking-history", step: "end", connectNulls: false, data: [[18, 0], [480, null], [942, 7]] }],
  });
  expect(mount.textContent).toContain("공휴일");
  for (const color of ["#007766", "#ffddee"]) {
    host.style.setProperty("--teal", color);
    await waitFor(() => expect(chart.getOption()).toMatchObject({ series: [{ lineStyle: { color } }] }));
  }
  expect(getInstanceByDom(mount)).toBe(chart);
  view.unmount();
  expect(chart.isDisposed()).toBe(true);
});
