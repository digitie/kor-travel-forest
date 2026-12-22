"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { CustomChart, type CustomSeriesOption } from "echarts/charts";
import * as echarts from "echarts/core";
import { EChartsLineChart, escapeTooltipHtml as escapeHtml } from "@kor-travel/ui/echarts-line-chart";
import Link from "next/link";
import { Button } from "./ui/button";
import { nextChartTime } from "@kor-travel/ui/chart-time-selector";
import { normalizeColor } from "@kor-travel/ui/chart-runtime";
import { fuelProductLabel } from "@/lib/forest-presentation";
import { FUEL_CHART_ORDER, fuelChartTime, fuelInstant, fuelLineValues, fuelSpanText, fuelStationHref, type FuelChartPoint, type FuelChartSeries } from "@/lib/fuel-chart-model";

echarts.use([CustomChart]);
const tokens = ["--brand", "--success", "--warning", "--danger", "--text-secondary"];
const amount = (value?: number | null) => value == null ? "미제공" : value.toLocaleString("ko-KR", { maximumFractionDigits: 2 });
const price = (value?: number | null) => value == null ? "미제공" : `${amount(value)}원/L`;
type TooltipParam = { seriesId?: string; value?: unknown };

export default function FuelPriceChart({ series, label, window, showExtremes = true, compact = false, maxGapDays = 1, longRange = false, rangeAsLines = false }: { showExtremes?: boolean; /** 낮은 차트: y축 눈금을 줄이고 여백을 좁힌다. */ compact?: boolean; series: FuelChartSeries[]; label: string; window?: { from_at: string; to_at: string };
  /** 이웃 점 사이가 이 일수보다 멀면 선을 끊는다(주 7·월 31). */ maxGapDays?: number;
  /** 몇 달 이상: x축 눈금을 연.월(26.10)로 쓴다. */ longRange?: boolean;
  /** 점이 많을 때: 최저·최고를 세로선 대신 가는 점선으로 그리고 평균 점 표시를 끈다(수백 개 세로선이 면처럼 겹치지 않게). */ rangeAsLines?: boolean }) {
  const host = useRef<HTMLDivElement>(null);
  const [palette, setPalette] = useState<string[]>([]);
  const [active, setActive] = useState<number | null>(null);
  useEffect(() => {
    const read = () => {
      if (!host.current) return;
      const style = getComputedStyle(host.current);
      const next = [...tokens, "--card", "--text-primary", "--control-line"].map(token => normalizeColor(style.getPropertyValue(token).trim()));
      setPalette(previous => previous.join("|") === next.join("|") ? previous : next);
    };
    read();
    const observer = new MutationObserver(read);
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ["class", "data-theme", "style"] });
    if (document.body) observer.observe(document.body, { attributes: true, attributeFilter: ["class", "data-theme", "style"] });
    return () => observer.disconnect();
  }, []);
  const times = useMemo(() => [...new Set(series.flatMap(row => row.points.map(point => fuelInstant(point.time)).filter(Number.isFinite)))].sort((a, b) => a - b), [series]);
  const chartData = useMemo(() => times.map(time => ({ time, value: 0 })), [times]);
  const options = useMemo(() => {
    const colorFor = (product: string, index: number) => palette[(FUEL_CHART_ORDER.indexOf(product) < 0 ? index : FUEL_CHART_ORDER.indexOf(product)) % tokens.length];
    const lookup = new Map<string, Map<number, FuelChartPoint>>();
    const charts = series.flatMap((row, index): Record<string, unknown>[] => {
      const color = colorFor(row.product, index);
      lookup.set(`${row.product}:average`, new Map(row.points.map(point => [fuelInstant(point.time), point])));
      const renderItem: NonNullable<CustomSeriesOption["renderItem"]> = (_params, api) => {
        const low = api.coord([api.value(0), api.value(1)]), high = api.coord([api.value(0), api.value(2)]);
        const offset = (index - (series.length - 1) / 2) * 4;
        const line = (x1: number, y1: number, x2: number, y2: number) => ({ type: "line" as const, shape: { x1, y1, x2, y2 }, style: { stroke: color, lineWidth: 1.4 } });
        return { type: "group", children: [line(low[0] + offset, low[1], high[0] + offset, high[1]), line(low[0] + offset - 3, low[1], low[0] + offset + 3, low[1]), line(high[0] + offset - 3, high[1], high[0] + offset + 3, high[1])] };
      };
      const average = { id: `${row.product}:average`, name: fuelProductLabel(row.product), type: "line", data: fuelLineValues(row.points, maxGapDays), connectNulls: false, showSymbol: true, symbolSize: rangeAsLines ? 2 : 5, lineStyle: { color, width: 2 }, itemStyle: { color }, animation: false };
      if (rangeAsLines) {
        const bound = (name: "minimum" | "maximum", text: string) => ({ id: `${row.product}:${name}`, name: `${fuelProductLabel(row.product)} ${text}`, type: "line", silent: true, tooltip: { show: false },
          data: fuelLineValues(row.points.flatMap(point => point[name] == null ? [] : [{ ...point, average: point[name]! }]), maxGapDays),
          connectNulls: false, showSymbol: false, lineStyle: { color, width: 1, type: "dashed", opacity: .55 }, itemStyle: { color }, animation: false });
        return [average, bound("minimum", "최저"), bound("maximum", "최고")];
      }
      return [
        average,
        { id: `${row.product}:range`, name: `${fuelProductLabel(row.product)} 최저·최고`, type: "custom", renderItem, silent: true, tooltip: { show: false }, data: row.points.filter(point => point.minimum != null && point.maximum != null && point.minimum <= point.maximum && Number.isFinite(fuelInstant(point.time))).map(point => [fuelInstant(point.time), point.minimum, point.maximum]), encode: { x: 0, y: [1, 2] }, animation: false },
      ];
    });
    const formatter = (parameters: TooltipParam | TooltipParam[]) => {
      const rows = (Array.isArray(parameters) ? parameters : [parameters]).flatMap(parameter => {
        if (!Array.isArray(parameter.value) || parameter.value[1] == null) return [];
        const point = lookup.get(parameter.seriesId ?? "")?.get(Number(parameter.value[0]));
        const product = series.find(row => `${row.product}:average` === parameter.seriesId)?.product;
        return point && product ? [{ point, product }] : [];
      });
      const first = rows[0]?.point;
      const commonTime = first && rows.every(({ point }) => point.time === first.time) ? first.time : null;
      const commonGeneration = first?.generated_at && rows.every(({ point }) => point.generated_at === first.generated_at) ? first.generated_at : null;
      // 주·월 버킷 점은 시작일 하루가 아니라 실제 기록 범위·일수를 보인다. 유종마다 범위가 다르면 행마다 적는다.
      const firstSpan = fuelSpanText(first?.span);
      const commonSpan = firstSpan && rows.every(({ point }) => fuelSpanText(point.span) === firstSpan) ? firstSpan : null;
      const when = (time: string) => `${escapeHtml(fuelChartTime(time))} KST`;
      const headTime = commonSpan ? escapeHtml(commonSpan) : commonTime && rows.every(({ point }) => !point.span) ? when(commonTime) : null;
      const collected = (time: string, span: boolean) => `${span ? "마지막 기록일 수집" : "수집"} ${when(time)}`;
      const header = `<header>${headTime ? `<strong>${headTime}</strong> · ` : ""}원/L${commonGeneration ? `<br/>${collected(commonGeneration, Boolean(firstSpan))}` : ""}</header>`;
      const values = rows.map(({ point, product }) => {
        const href = fuelStationHref(point.cheapest);
        const span = fuelSpanText(point.span);
        const rowTime = headTime ? "" : `<br/>${span ? escapeHtml(span) : when(point.time)}`;
        return `<div class="fuel-chart-tooltip-row"><strong>${escapeHtml(fuelProductLabel(product))}</strong> · ${showExtremes ? "평균" : "가격"} ${escapeHtml(amount(point.average))}${rowTime}${showExtremes ? `<br/>최저 ${escapeHtml(amount(point.minimum))} · 최고 ${escapeHtml(amount(point.maximum))}` : ""}${point.generated_at && !commonGeneration ? `<br/>${collected(point.generated_at, Boolean(span))}` : ""}${point.cheapest ? `<br/>${href ? `<a class="inline-link" href="${escapeHtml(href)}">${escapeHtml(point.cheapest.name)} · 지도</a>` : escapeHtml(point.cheapest.name)}` : ""}</div>`;
      });
      return `<div class="fuel-chart-tooltip">${header}${values.join("")}</div>`;
    };
    return {
      animation: false,
      xAxis: { type: "time", splitNumber: 5, minInterval: 86400000, min: window ? fuelInstant(window.from_at) : undefined, max: window ? fuelInstant(window.to_at) : undefined, axisLabel: { color: palette[4], hideOverlap: true, formatter: (value: number) => longRange ? fuelChartTime(value).slice(2, 7).replace("-", ".") : fuelChartTime(value).slice(5, 10) } },
      yAxis: { type: "value", scale: true, name: "원/L", splitNumber: compact ? 2 : undefined, axisLabel: { color: palette[4], hideOverlap: true }, nameTextStyle: { color: palette[4] } },
      grid: { left: 52, right: 18, top: compact ? 22 : 28, bottom: compact ? 24 : 28 },
      tooltip: { backgroundColor: palette[tokens.length], borderColor: palette[tokens.length + 2], textStyle: { color: palette[tokens.length + 1] }, show: true, trigger: "axis", triggerOn: "mousemove|click", enterable: true, confine: true, formatter },
      series: charts,
    };
  }, [series, palette, window, showExtremes, compact, maxGapDays, longRange, rangeAsLines]);
  const selected = active === null ? null : times[Math.min(active, times.length - 1)];
  return <div ref={host} className="fuel-echarts-block">
    <div className="fuel-echarts" role="group" aria-label={label}>
      {palette.length ? <EChartsLineChart data={chartData} config={{}} xDataKey="time" animation={false} className="h-full" chartOptions={options} /> : <p role="status">차트 준비 중…</p>}
    </div>
    <Button type="button" variant="outline" size="sm" className="sr-only fuel-chart-keyboard" aria-label={`${label} 날짜 선택`} onClick={() => setActive(Math.max(0, times.length - 1))} onKeyDown={event => {
      const { key } = event;
      if (key !== "ArrowLeft" && key !== "ArrowRight" && key !== "Home" && key !== "End" && key !== "Escape") return;
      event.preventDefault();
      if (key === "Escape") {
        setActive(null);
        return;
      }
      setActive(index => {
        // 목록이 줄어 선택 인덱스가 범위를 벗어나면 첫 왼쪽 이동은 마지막 점에 멈춘다.
        const move = key === "ArrowLeft" && index !== null && index >= times.length ? "End" : key;
        const next = nextChartTime(times, index === null ? null : times[index] ?? null, move);
        return next === null ? 0 : times.indexOf(next);
      });
    }}>날짜별 가격 확인 · 좌우 방향키 / Home / End</Button>
    <p className="sr-only">터치 또는 마우스로 날짜와 최저·최고·평균을 확인합니다. 좌우 방향키로 날짜를 선택할 수 있습니다.</p>
    <div className="fuel-chart-legend">{series.map((row, index) => <span key={row.product} style={{ borderLeft: `3px solid var(${tokens[(FUEL_CHART_ORDER.indexOf(row.product) < 0 ? index : FUEL_CHART_ORDER.indexOf(row.product)) % tokens.length]})`, paddingInlineStart: ".35rem" }}>{fuelProductLabel(row.product)}</span>)}</div>
    {selected !== null ? <div role="status">{series.flatMap(row => row.points.filter(point => fuelInstant(point.time) === selected).map(point => <p key={row.product}>{fuelProductLabel(row.product)} · {fuelSpanText(point.span) ?? fuelChartTime(point.time)} · {showExtremes ? "평균" : "가격"} {price(point.average)}{showExtremes ? <> · 최저 {price(point.minimum)} · 최고 {price(point.maximum)}</> : null} {fuelStationHref(point.cheapest) ? <Link className="inline-link" href={fuelStationHref(point.cheapest)!}>{point.cheapest!.name} · 지도</Link> : point.cheapest?.name}</p>))}</div> : null}
  </div>;
}
