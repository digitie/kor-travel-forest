// SPDX-License-Identifier: GPL-3.0-or-later AND MIT
// SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
// SPDX-FileCopyrightText: 2026 Gurbinder
// Origin: kor-travel-weather@179e4a9efd454431a1532885b08e26353e594539 packages/kor-travel-weather-admin/frontend/components/evilcharts/ui/echarts-chart.tsx
// Derived-From: https://github.com/legions-developer/evilcharts (MIT, ../LICENSE)
// Modified: 2026-12-15 — 선 전용 그라데이션 계산은 공용 선 차트에서 담당한다.
"use client";

import { CanvasRenderer, SVGRenderer } from "echarts/renderers";

export {
  DEFAULT_ECHARTS_RENDERER, ECHARTS_RENDERERS, THEMES, THEME_KEYS,
  buildChartCss, distributeColors, flattenColor, getColorsCount, indicatorBackground,
  normalizeColor, resolveColors, withAlpha,
  type AtLeastOneThemeColor, type ChartConfig, type EChartsRenderer, type ResolvedColors, type ThemeKey,
} from "@kor-travel/ui/chart-runtime";

// 지연 적재되는 원형 차트와 히트맵이 각 계열과 함께 직접 등록한다.
export const chartRenderers = [CanvasRenderer, SVGRenderer];
