// @vitest-environment jsdom
import { renderToStaticMarkup } from "react-dom/server";
import { act, useState } from "react";
import { createRoot } from "react-dom/client";
import { expect, test, vi } from "vitest";
import { FuelLongTrend, FuelPriceTrend, FuelStatisticsCard, FuelStatisticsPage, FuelViewportSummary, TREND_TABLE_PAGE_SIZE, type FuelViewportStatistics } from "./fuel-statistics";
import * as journey from "@/lib/journey";

vi.mock("./fuel-price-chart-loader", async () => ({ default: (await import("./fuel-price-chart")).default }));
vi.mock("@kor-travel/ui/echarts-line-chart", async importOriginal => ({
  ...await importOriginal<typeof import("@kor-travel/ui/echarts-line-chart")>(),
  EChartsLineChart: () => <div data-official-chart="true" />,
}));

const metrics: FuelViewportStatistics = { product_code: "B027", station_count: 1000, average_price: 1700,
  minimum_price: 1600, maximum_price: 1800, price_spread: 200, standard_deviation: 50,
  saving_50l: 5000, cheapest_station_count: 2, generated_at: "2026-10-21T01:00:00Z",
  cheapest_station: { name: "최저가 주유소", address: "서울" } };

async function withSummaryInfo(props: Parameters<typeof FuelViewportSummary>[0], check: (summary: HTMLElement, popup: HTMLElement) => void) {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  const container = document.createElement("div"); document.body.append(container); const root = createRoot(container);
  try {
    await act(async () => root.render(<FuelViewportSummary {...props} />));
    await act(async () => container.querySelector<HTMLButtonElement>('button[aria-label="지도 범위 유가 통계 안내"]')!.click());
    check(container, document.querySelector<HTMLElement>('[role="dialog"]')!);
  } finally { await act(async () => root.unmount()); container.remove(); }
}

test("평균·최저·편차·절감액과 동률 주유소를 표시한다", () => {
  const html = renderToStaticMarkup(<FuelStatisticsCard title="휘발유" metrics={metrics} />);
  for (const value of ["1,700", "1,600", "5,000", "최저가 주유소", "외 1곳", "가격 표준편차"]) expect(html).toContain(value);
  expect(html).toContain("최고−최저");
  expect(html).not.toContain("전일 평균 차이");
});

const historyRow = (day: string, average_price: number, station_count = 1000) => ({
  day, average_price, station_count, generated_at: `${day}T01:00:00Z`,
});
function comparisonCard(history: ReturnType<typeof historyRow>[]) {
  const element = document.createElement("div");
  element.innerHTML = renderToStaticMarkup(<FuelStatisticsCard title="전국 · 휘발유" metrics={metrics} history={history} />);
  return element;
}
function displayedMetric(element: Element, label: string) {
  return [...element.querySelectorAll(".fuel-stat-values > div")].find((node) => node.querySelector("dt")?.textContent?.startsWith(label))?.querySelector("dd")?.textContent;
}

test("페이지용 5칸은 마지막 실제 날짜의 정확 전일·6일 전 평균 차이를 보여준다", () => {
  const element = comparisonCard([historyRow("2026-10-26", 1600), historyRow("2026-10-21", 1650), historyRow("2026-10-27", 1701.25)]);
  expect(element.querySelectorAll(".fuel-stat-values > div")).toHaveLength(5);
  expect(displayedMetric(element, "평균")).toBe("1,700원/L");
  expect(displayedMetric(element, "최저")).toBe("1,600원/L");
  expect(displayedMetric(element, "전일 평균 차이")).toBe("+101.25원/L");
  expect(displayedMetric(element, "7일 구간 변화")).toBe("+51.25원/L");
  expect(displayedMetric(element, "50L 평균 대비 절감")).toBe("5,000원");
  expect(element.textContent).toContain("10.21 → 10.27");
  const period = element.querySelector('[aria-label="2026-10-21 → 2026-10-27"]');
  expect(period?.getAttribute("title")).toBe("2026-10-21 → 2026-10-27");
  expect(period?.textContent).toBe("10.21 → 10.27");
  expect(element.textContent).not.toContain("전주");
});

test("비교일이 없으면 가까운 날짜·D-7·0으로 대체하지 않는다", () => {
  const element = comparisonCard([historyRow("2026-10-20", 1500), historyRow("2026-10-22", 1600), historyRow("2026-10-25", 1650), historyRow("2026-10-27", 1700)]);
  expect(displayedMetric(element, "전일 평균 차이")).toBe("비교 관측 없음");
  expect(displayedMetric(element, "7일 구간 변화")).toBe("비교 관측 없음");
  expect(comparisonCard([]).textContent?.match(/비교 관측 없음/g)).toHaveLength(2);
});

test.each([[1700, "0원/L"], [1698.5, "-1.5원/L"]])("평균 차이 %s의 0·음수 부호를 보존한다", (average, expected) => {
  const element = comparisonCard([historyRow("2026-10-21", 1700), historyRow("2026-10-26", 1700), historyRow("2026-10-27", Number(average))]);
  expect(displayedMetric(element, "전일 평균 차이")).toBe(expected);
  expect(displayedMetric(element, "7일 구간 변화")).toBe(expected);
});

test.each([
  ["2025-01-02", "2025-01-01", "2024-12-27"],
  ["2024-03-01", "2024-02-29", "2024-02-24"],
])("달력 경계 %s도 오늘 시각 대신 실제 D의 정확 대응일을 쓴다", (day, previous, start) => {
  const element = comparisonCard([historyRow(start, 1600), historyRow(previous, 1700), historyRow(day, 1701)]);
  expect(displayedMetric(element, "전일 평균 차이")).toBe("+1원/L");
  expect(displayedMetric(element, "7일 구간 변화")).toBe("+101원/L");
  const range = element.querySelector(`[aria-label="${start} → ${day}"]`);
  expect(range?.getAttribute("title")).toBe(`${start} → ${day}`);
  expect(range?.textContent).toBe(`${start.slice(5).replace("-", ".")} → ${day.slice(5).replace("-", ".")}`);
});

test("기존 집계 i에서 비교 날짜·각일 건수/시각과 원래 가격 차이·표준편차를 보존한다", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  const get = vi.spyOn(journey, "forestGet").mockResolvedValue({ generated_at: metrics.generated_at, update_pending: false,
    history_scope_key: "all", items: [{ ...metrics, scope_key: "all", label: "전국" }],
    history: [historyRow("2026-10-21", 1600, 800), historyRow("2026-10-26", 1690, 900), historyRow("2026-10-27", 1700, 1000)] });
  const container = document.createElement("div"); document.body.append(container); const root = createRoot(container);
  try {
    await act(async () => root.render(<FuelStatisticsPage />));
    await act(async () => container.querySelector<HTMLButtonElement>('button[aria-label="유가 집계 기준 안내"]')!.click());
    const popup = document.querySelector<HTMLElement>('[role="dialog"]')!;
    expect(popup.textContent).toContain("대상 주유소가 달라질 수 있습니다");
    for (const day of ["2026-10-21", "2026-10-26", "2026-10-27"]) expect(popup.querySelector(`time[dateTime="${day}T01:00:00Z"]`)).not.toBeNull();
    for (const count of ["800", "900", "1,000"]) expect(popup.textContent).toContain(`${count}개`);
    expect(popup.textContent).toContain("가격 차이 200원/L");
    expect(popup.textContent).toContain("표준편차 50원/L");
    expect(container.querySelectorAll(".fuel-stat-card")).toHaveLength(0);
    expect(container.querySelector(".fuel-driving-details")?.hasAttribute("open")).toBe(false);
  } finally { await act(async () => root.unmount()); container.remove(); get.mockRestore(); }
});

test("지도 재조회 중 이전 범위의 통계를 표시하지 않는다", () => {
  const html = renderToStaticMarkup(<FuelViewportSummary items={[metrics]} pending />);
  expect(html).toContain("통계 조회 중");
  expect(html).not.toContain("최저가 주유소");
  expect(html).toContain('aria-busy="true"');
});

test("지도 통계 안내는 마커 개수 대신 API의 전체 주유소 개수를 쓴다", async () => {
  await withSummaryInfo({ items: [metrics], pending: false }, (summary, popup) => {
    expect(popup.textContent).toContain("1,000개 주유소");
    expect(summary.textContent).toContain("휘발유");
  });
});

test("일별 그래프는 30일 접근 이름과 실제 관측 표를 보존한다", () => {
  const html = renderToStaticMarkup(<FuelPriceTrend rows={["2026-10-15", "2026-10-16", "2026-10-21"].map(day => historyRow(day, 1700, 1))} />);
  const element = document.createElement("div"); element.innerHTML = html;
  expect(element.querySelector('[aria-label="최근 30일 유종별 평균·최저·최고 유가"]')).not.toBeNull();
  expect(element.querySelectorAll("tbody tr")).toHaveLength(3);
  expect(element.textContent).toContain("미제공");
});

test("지도 통계가 최신 수집을 반영하지 못했으면 대기를 표시한다", () => {
  const html = renderToStaticMarkup(<FuelViewportSummary items={[{ ...metrics, update_pending: true }]} pending={false} />);
  expect(html).toContain("최신 수집 통계 반영 대기");
});

test("지도 통계 유종을 바꾸면 같은 서버 집계의 가격과 주유소 수가 함께 바뀐다", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  const container = document.createElement("div");
  document.body.append(container);
  const root = createRoot(container);
  try {
    await act(async () => root.render(<FuelViewportSummary items={[metrics, { ...metrics, product_code: "D047", average_price: 1550, minimum_price: 1450, station_count: 700 }]} pending={false} />));
    const select = container.querySelector("select")!;
    await act(async () => { select.value = "D047"; select.dispatchEvent(new Event("change", { bubbles: true })); });
    expect(container.textContent).toContain("1,550");
    expect(container.textContent).not.toContain("1,700");
    await act(async () => root.render(<FuelViewportSummary items={[metrics]} pending={false} />));
    expect(container.textContent).toContain("1,700");
  } finally { await act(async () => root.unmount()); container.remove(); }
});

test("지도 통계 실패는 이전 응답의 가격이나 0원으로 표시하지 않는다", () => {
  const html = renderToStaticMarkup(<FuelViewportSummary items={[metrics]} pending={false} failed />);
  // 실패는 지도 안내("주유소·범위 통계 조회 실패")가 한 번만 알린다. 범위 요약은 글만 보인다.
  expect(html).not.toContain('role="alert"');
  expect(html).toContain("통계를 불러오지 못했습니다");
  expect(html).not.toContain("1,700");
});

test("공개 지도는 유종별 가격을 분리하고 같은 다중 선택 목록에서 전체를 복원한다", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  const container = document.createElement("div");
  document.body.append(container);
  const root = createRoot(container);
  const changed = vi.fn();
  const items = [metrics, { ...metrics, product_code: "D047", average_price: 1550, minimum_price: 1450 }];
  function Summary() {
    const [products, setProducts] = useState<string[]>([]);
    return <FuelViewportSummary items={items} pending={false}
      publicFuel={{ products, onProductsChange: value => { changed(value); setProducts(value); } }} />;
  }
  const stats = (label: string) => container.querySelector(`dl[aria-label="${label}"]`);
  const check = async (label: string) => {
    const input = [...document.querySelectorAll('[role="dialog"] label')].find(node => node.textContent === label)!.querySelector("input")!;
    await act(async () => input.click());
  };
  try {
    await act(async () => root.render(<Summary />));
    const trigger = container.querySelector<HTMLButtonElement>(".public-fuel-filter-trigger")!;
    expect(trigger.getAttribute("aria-label")).toBe("유종·필터: 전체 유종");
    expect(stats("휘발유")?.textContent).toContain("1,700");
    expect(stats("경유")?.textContent).toContain("1,550");
    expect(container.textContent).not.toMatch(/가격 차이|표준편차|묶음 마커 개수|통계 기준은 공개/);
    await act(async () => trigger.click());
    const menu = document.querySelector('[role="dialog"]')!;
    expect([...menu.querySelectorAll('fieldset:first-of-type label')].map(node => node.textContent))
      .toEqual(["전체 유종", "휘발유", "경유", "고급유", "LPG", "등유"]);
    await check("휘발유");
    expect(changed).toHaveBeenLastCalledWith(["B027"]);
    expect(stats("경유")).toBeNull();
    await check("경유");
    expect(changed).toHaveBeenLastCalledWith(["B027", "D047"]);
    expect(trigger.getAttribute("aria-label")).toBe("유종·필터: 휘발유, 경유");
    expect(stats("휘발유")?.textContent).not.toContain("1,550");
    expect(stats("경유")?.textContent).not.toContain("1,700");
    await check("전체 유종");
    expect(changed).toHaveBeenLastCalledWith([]);
    expect(trigger.getAttribute("aria-label")).toBe("유종·필터: 전체 유종");
    expect(container.querySelectorAll("dl")).toHaveLength(2);
  } finally { await act(async () => root.unmount()); container.remove(); vi.unstubAllGlobals(); }
});

test("공개 범위 요약은 접지 않고 유종 선택·평균가·가격 갱신 요청을 늘 보인다", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  const container = document.createElement("div");
  document.body.append(container);
  const root = createRoot(container);
  const onRefresh = vi.fn();
  const props = { items: [metrics], pending: false, pricesStale: true, pricesLastRefreshedAt: "2026-10-20T03:10:00Z" };
  const render = (refreshing = false, detailOpen = false) => root.render(<FuelViewportSummary {...props} detailOpen={detailOpen}
    publicFuel={{ products: [], onProductsChange: vi.fn(), onRefresh, refreshing }} />);
  try {
    await act(async () => render());
    // "오래됨"·"업데이트"는 유종·필터 옆 아이콘 하나다(소유자 지시 2026-11-23).
    expect(container.querySelector(".public-fuel-summary-stale, .public-fuel-summary-refresh, .public-fuel-summary-actions")).toBeNull();
    const priceButton = container.querySelector<HTMLButtonElement>(".public-fuel-price-button")!;
    expect(priceButton.getAttribute("aria-label")).toBe("가격 오래됨 · 지도 범위 유가 업데이트");
    expect(priceButton.hasAttribute("data-stale")).toBe(true);
    expect(priceButton.getAttribute("aria-disabled")).toBeNull();
    // 유종·필터 바로 다음(같은 머리줄)에 놓인다.
    expect(container.querySelector(".public-fuel-summary-products")?.nextElementSibling).toBe(priceButton);
    // 접기 토글·닫기 버튼이 없고 제목은 일반 제목이다.
    expect(container.querySelector(".fuel-summary-toggle")).toBeNull();
    expect(container.querySelector('[aria-label="범위 요약 닫기"]')).toBeNull();
    // 펼침 상태를 가진 것은 유종·필터 팝오버 트리거 하나뿐이다(요약 자체는 접히지 않는다).
    expect([...container.querySelectorAll("[aria-expanded]")].map(node => node.className)).toEqual(["public-fuel-filter-trigger"]);
    // "지도 범위" 제목 글씨는 없다.
    expect(container.querySelector("h2")).toBeNull();
    expect(container.textContent).not.toContain("지도 범위");
    const body = () => container.querySelector<HTMLElement>(".public-fuel-summary-body")!;
    expect(body().hidden).toBe(false);
    expect(container.querySelector(".public-fuel-filter-trigger")).not.toBeNull();
    expect(container.querySelector('dl[aria-label="휘발유"]')?.textContent).toContain("평균");
    expect(container.querySelector('dl[aria-label="휘발유"]')?.textContent).toContain("1,700");
    // 주유소 상세를 열어도 범위 요약을 접지 않는다.
    await act(async () => render(false, true));
    expect(body().hidden).toBe(false);
    expect(container.querySelector(".public-fuel-filter-trigger")).not.toBeNull();
    expect(body().textContent).toContain("1,700");
    const refresh = () => container.querySelector<HTMLButtonElement>(".public-fuel-price-button")!;
    await act(async () => refresh().click());
    expect(onRefresh).toHaveBeenCalledTimes(1);
    await act(async () => render(true));
    expect(refresh().getAttribute("aria-busy")).toBe("true");
    await act(async () => refresh().click());
    expect(onRefresh).toHaveBeenCalledTimes(1);
  } finally { await act(async () => root.unmount()); container.remove(); vi.unstubAllGlobals(); }
});

test.each([
  { stale: false, blocked: undefined, label: "가격 최신 · 업데이트할 수 없음: 가격이 최신이라 업데이트할 필요가 없습니다" },
  { stale: true, blocked: "filters" as const, label: "가격 오래됨 · 업데이트할 수 없음: 필터를 켠 동안은 지도 범위 업데이트를 할 수 없습니다. 필터를 끄거나 주유소 상세에서 업데이트하세요" },
  { stale: true, blocked: "range" as const, label: "가격 오래됨 · 업데이트할 수 없음: 지도에 보이는 주유소가 1~9곳일 때만 업데이트할 수 있습니다. 지도를 확대하세요" },
  { stale: true, blocked: "disabled" as const, label: "가격 오래됨 · 업데이트할 수 없음: 이 화면에서는 유가 업데이트를 쓸 수 없습니다" },
])("가격 아이콘: 누를 수 없을 때(stale=$stale, $blocked)는 포커스 가능한 비활성 단추로 이유와 갱신 시각을 알린다", async ({ stale, blocked, label }) => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  const container = document.createElement("div");
  document.body.append(container);
  const root = createRoot(container);
  const onRefresh = vi.fn();
  try {
    await act(async () => root.render(<FuelViewportSummary items={[metrics]} pending={false} pricesStale={stale} pricesLastRefreshedAt="2026-10-20T03:10:00Z"
      publicFuel={{ products: [], onProductsChange: vi.fn(), onRefresh: undefined, refreshBlocked: blocked }} />));
    const button = container.querySelector<HTMLButtonElement>(".public-fuel-price-button")!;
    expect(button.getAttribute("aria-label")).toBe(label);
    expect(button.getAttribute("aria-disabled")).toBe("true");
    // native disabled가 아니라 포커스를 받는다.
    expect(button.disabled).toBe(false);
    button.focus();
    expect(document.activeElement).toBe(button);
    expect(button.hasAttribute("data-stale")).toBe(stale);
    expect(button.querySelector("svg")?.getAttribute("class")).toContain("lucide-clock");
    expect(button.querySelector("svg")?.getAttribute("class")?.includes("clock-alert")).toBe(stale);
    // 누르면(터치) 이유 툴팁을 연다. 업데이트는 하지 않는다. 툴팁에는 마지막 가격 갱신 시각이 있다.
    await act(async () => button.click());
    expect(onRefresh).not.toHaveBeenCalled();
    const tip = [...document.querySelectorAll('[role="tooltip"]')].map(node => node.textContent).join(" ");
    expect(tip).toContain("마지막 가격 갱신 26.10.20 12:10 KST");
    expect(tip).toContain(label.split(": ")[1]);
  } finally { await act(async () => root.unmount()); container.remove(); vi.unstubAllGlobals(); }
});

test.each([
  { pending: true, failed: false, name: "가격 상태 확인 중 · 업데이트할 수 없음: 가격 상태를 확인하는 중입니다", kind: "checking" },
  { pending: false, failed: true, name: "가격 상태 확인 못 함 · 업데이트할 수 없음: 가격 상태를 확인하지 못했습니다", kind: "unknown" },
])("가격 아이콘: 신선도를 아직 모르면(pending=$pending, failed=$failed) '최신'이라 하지 않는다", ({ pending, failed, name, kind }) => {
  const html = renderToStaticMarkup(<FuelViewportSummary items={[]} pending={pending} failed={failed}
    publicFuel={{ products: [], onProductsChange: () => {}, refreshBlocked: pending ? "loading" : "failed" }} />);
  const container = document.createElement("div"); container.innerHTML = html;
  const button = container.querySelector(".public-fuel-price-button")!;
  expect(button.getAttribute("aria-label")).toBe(name);
  expect(button.getAttribute("data-state-kind")).toBe(kind);
  expect(button.hasAttribute("data-stale")).toBe(false);
  expect(html).not.toContain("가격 최신");
  // 비활성 모양이 아니다: aria-disabled 없음(아이콘 흐림·not-allowed 없음), 회색 시계 대신 도는 아이콘·물음표.
  expect(button.getAttribute("aria-disabled")).toBeNull();
  expect(button.getAttribute("aria-busy")).toBe(pending ? "true" : null);
  expect(button.querySelector("svg")?.getAttribute("class")).toMatch(pending ? /lucide-loader/ : /lucide-circle-(help|question)/);
  expect(button.querySelector("svg")?.getAttribute("class")).not.toMatch(/lucide-clock(\s|$)/);
});

test("가격 아이콘: 마지막으로 받은 신선도(priceFreshness)를 재조회 중에도 유지하고, 오래되면 status로 알린다", () => {
  const html = renderToStaticMarkup(<FuelViewportSummary items={[]} pending
    publicFuel={{ products: [], onProductsChange: () => {}, priceFreshness: { stale: true, lastRefreshedAt: "2026-10-20T03:10:00Z" }, refreshBlocked: "loading" }} />);
  const container = document.createElement("div"); container.innerHTML = html;
  const button = container.querySelector(".public-fuel-price-button")!;
  expect(button.getAttribute("data-stale")).toBe("true");
  expect(button.getAttribute("aria-label")).toBe("가격 오래됨 · 업데이트할 수 없음: 지도 범위 가격을 불러오는 중입니다. 잠시 뒤 다시 누르세요");
  expect(container.querySelector(".public-fuel-price-status")?.getAttribute("role")).toBe("status");
  expect(container.querySelector(".public-fuel-price-status")?.textContent).toBe("가격이 오래됐습니다");
});

test("갱신 지연과 가격 읽기 모델 갱신 시각을 통계 세대 기준과 구분한다", async () => {
  await withSummaryInfo({ items: [metrics], pending: false, pricesStale: true, pricesLastRefreshedAt: "2026-10-20T03:10:00Z" }, (summary, popup) => {
    expect(summary.querySelector(".error")?.textContent).toContain("갱신 지연 26.10.20 12:10 KST");
    expect(summary.querySelector("time")?.dateTime).toBe("2026-10-20T03:10:00Z");
    expect(popup.textContent).toContain("수집 기준 26. 10. 21.");
    expect(popup.textContent).toContain("판매 여부");
    expect(summary.textContent).toContain("1,700");
    expect(summary.textContent).not.toContain("판매 여부");
  });
});

test.each([
  { pending: true, failed: false, items: [metrics] }, { pending: false, failed: true, items: [metrics] },
  { pending: true, failed: false, items: [] }, { pending: false, failed: true, items: [] },
])("조회 상태 $pending/$failed에서 이전 가격과 지연 경고를 함께 숨긴다", ({ pending, failed, items }) => {
  const html = renderToStaticMarkup(<FuelViewportSummary items={items} pending={pending} failed={failed} pricesStale pricesLastRefreshedAt="2026-10-20T03:10:00Z" />);
  expect(html).not.toContain("1,700");
  expect(html).not.toContain("갱신 지연");
  expect(html).not.toContain("26.10.20");
});

test("갱신 시각과 통계 기준 시각이 없으면 확인되지 않음으로 남긴다", async () => {
  await withSummaryInfo({ items: [{ ...metrics, generated_at: "" }], pending: false, pricesStale: true, pricesLastRefreshedAt: null }, (summary, popup) => {
    expect(summary.textContent).toContain("갱신 지연 시각 미확인");
    expect(summary.querySelector("time")).toBeNull();
    expect(popup.textContent).toContain("수집 기준 확인되지 않음");
  });
});

test.each([
  { lastRefreshedAt: "2026-10-20T03:10:00Z", expected: "26.10.20 12:10 KST" },
  { lastRefreshedAt: null, expected: "시각 미확인" },
  { lastRefreshedAt: "invalid", expected: "시각 미확인" },
])("빈 통계 정상 응답도 가격 갱신 지연과 $expected 시각을 표시한다", ({ lastRefreshedAt, expected }) => {
  const html = renderToStaticMarkup(<FuelViewportSummary items={[]} pending={false} pricesStale pricesLastRefreshedAt={lastRefreshedAt} />);
  const container = document.createElement("div"); container.innerHTML = html;
  expect(container.querySelector('[role="status"]')?.textContent).toContain(`갱신 지연 ${expected}`);
  expect(container.textContent).toContain("통계 없음 · 수집 완료 후 반영됩니다.");
  expect(container.querySelector("dl")).toBeNull();
  expect(container.textContent).not.toContain("통계 기준");
});

test("빈 통계의 정상 가격 갱신 시각도 통계 기준 시각으로 대체하지 않는다", () => {
  const html = renderToStaticMarkup(<FuelViewportSummary items={[]} pending={false} pricesLastRefreshedAt="2026-10-20T03:10:00Z" />);
  const container = document.createElement("div"); container.innerHTML = html;
  expect(container.textContent).toContain("가격 갱신 26.10.20 12:10 KST");
  expect(html).toContain("통계 없음 · 수집 완료 후 반영됩니다.");
  expect(html).not.toContain("갱신 지연");
  expect(html).not.toContain("통계 기준");
});

test("선택 상세의 범위 요약은 접고 닫으면 복원하며 직접 펼친 의도와 가격 상태를 유지한다", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  const container = document.createElement("div"); document.body.append(container); const root = createRoot(container);
  const props = { items: [metrics], pending: false, pricesStale: true, pricesLastRefreshedAt: "2026-10-20T03:10:00Z" };
  try {
    await act(async () => root.render(<FuelViewportSummary {...props} />));
    const body = () => container.querySelector<HTMLElement>(".fuel-summary-body")!;
    expect(body().hidden).toBe(false);
    await act(async () => root.render(<FuelViewportSummary {...props} detailOpen />));
    expect(body().hidden).toBe(true);
    const toggle = container.querySelector<HTMLButtonElement>(".fuel-summary-toggle")!;
    expect(toggle.textContent).toBe("현재 지도 범위");
    await act(async () => toggle.click());
    expect(body().hidden).toBe(false);
    expect(body().textContent).toContain("갱신 지연 26.10.20 12:10 KST");
    expect(body().querySelector("[role=status]")!.compareDocumentPosition(body().querySelector("dl")!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    await act(async () => root.render(<FuelViewportSummary {...props} />));
    expect(body().hidden).toBe(false);
    await act(async () => root.render(<FuelViewportSummary {...props} detailOpen />));
    expect(body().hidden).toBe(false);
    await act(async () => root.render(<FuelViewportSummary {...props} pending detailOpen />));
    expect(body().textContent).toContain("조회 중");
    expect(body().textContent).not.toContain("1,700");
    expect(body().textContent).not.toContain("갱신 지연");
  } finally { await act(async () => root.unmount()); container.remove(); }
});

test("열어 둔 통계 안내는 재조회·실패에도 초점을 유지하고 이전 수치를 남기지 않는다", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  const container = document.createElement("div"); document.body.append(container);
  const root = createRoot(container);
  try {
    await act(async () => root.render(<FuelViewportSummary items={[metrics]} pending={false} />));
    const trigger = container.querySelector<HTMLButtonElement>('button[aria-label="지도 범위 유가 통계 안내"]')!;
    await act(async () => { trigger.focus(); trigger.click(); });
    const popup = document.querySelector<HTMLElement>('[role="dialog"]')!;
    expect(popup).not.toBeNull();
    await act(async () => popup.querySelector<HTMLAnchorElement>('a[href="/fuel/statistics"]')!.focus());
    await act(async () => root.render(<FuelViewportSummary items={[metrics]} pending />));
    await vi.waitFor(() => { expect(popup.isConnected).toBe(true); expect(popup.contains(document.activeElement)).toBe(true); });
    expect(popup.textContent).toContain("통계 조회 중");
    expect(popup.textContent).not.toContain("1,700");
    await act(async () => root.render(<FuelViewportSummary items={[metrics]} pending={false} failed />));
    expect(popup.contains(document.activeElement)).toBe(true);
    expect(popup.textContent).toContain("통계를 불러오지 못했습니다");
    expect(popup.textContent).not.toContain("1,700");
    await act(async () => root.render(<FuelViewportSummary items={[{ ...metrics, average_price: 1800 }]} pending={false} />));
    expect(popup.contains(document.activeElement)).toBe(true);
    expect(popup.textContent).toContain("1,800");
    expect(popup.textContent).not.toContain("1,700");
    await act(async () => popup.querySelector<HTMLButtonElement>('button[aria-label="안내 닫기"]')!.click());
    await vi.waitFor(() => expect(document.activeElement).toBe(trigger));
    await act(async () => root.render(<FuelViewportSummary items={[metrics]} pending />));
    expect(document.activeElement).toBe(trigger);
  } finally { await act(async () => root.unmount()); container.remove(); }
});

test("열린 안내에서 다른 입력으로 옮긴 초점은 통계 재조회가 빼앗지 않는다", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  const container = document.createElement("div"), input = document.createElement("input"); document.body.append(container, input);
  const root = createRoot(container);
  try {
    await act(async () => root.render(<FuelViewportSummary items={[metrics]} pending={false} />));
    await act(async () => container.querySelector<HTMLButtonElement>('button[aria-label="지도 범위 유가 통계 안내"]')!.click());
    const popup = document.querySelector<HTMLElement>('[role="dialog"]')!;
    await act(async () => popup.querySelector<HTMLAnchorElement>('a[href="/fuel/statistics"]')!.focus());
    await act(async () => input.focus());
    await act(async () => root.render(<FuelViewportSummary items={[metrics]} pending />));
    expect(document.activeElement).toBe(input);
    await act(async () => root.render(<FuelViewportSummary items={[metrics]} pending={false} failed />));
    expect(document.activeElement).toBe(input);
  } finally { await act(async () => root.unmount()); container.remove(); input.remove(); }
});


test("전체 유종은 단일 요청·가격순 10곳·주소 링크·동일 필터 행으로 표시한다", async () => {
  const ranked = Array.from({ length: 12 }, (_, index) => ({ station_key: String(index), name: `주유소${index}`, address: `시험로${index}`, longitude: 127 + index / 100, latitude: 37, price: 1700 - index }));
  const products = ["K015", "B034", "D047", "B027", "C004"];
  const get = vi.spyOn(journey, "forestGet").mockResolvedValue({ generated_at: metrics.generated_at, update_pending: false, history_scope_key: "all", items: products.map(product_code => ({ ...metrics, product_code, scope_key: "all", label: "전국", ranking_complete: true, cheapest_stations: ranked })), history: products.map(product_code => ({ ...historyRow("2026-10-21", 1700), product_code, minimum_price: 1600, maximum_price: 1800 })) });
  const container = document.createElement("div"), root = createRoot(container);
  try {
    await act(async () => root.render(<FuelStatisticsPage />));
    expect(get).toHaveBeenCalledTimes(1); expect(get.mock.calls[0][0]).toContain("product_code=ALL");
    expect(container.querySelectorAll(".fuel-stat-filters label")).toHaveLength(4);
    expect(container.querySelector<HTMLSelectElement>('select[aria-label="기간"]')?.value).toBe("30");
    expect(container.querySelector(".fuel-stat-filters")?.lastElementChild?.textContent).toBe("새로고침");
    expect(container.querySelectorAll(".fuel-stat-category option")).toHaveLength(1);
    expect(container.querySelectorAll(".fuel-stat-card")).toHaveLength(0);
    const sections = container.querySelectorAll(".fuel-cheapest-tables > section");
    expect([...sections].map(section => section.querySelector("h3")?.textContent?.split(" · ")[0])).toEqual(["휘발유", "경유", "고급유", "LPG", "등유"]);
    expect(sections[0].querySelectorAll("tbody tr")).toHaveLength(10);
    const first = sections[0].querySelector("tbody tr")!;
    expect(first.textContent).toContain("1,689"); expect(first.textContent).toContain("시험로11");
    expect(first.querySelector("a")?.href).toContain("longitude=127.11");
    expect(container.innerHTML.indexOf("fuel-echarts")).toBeLessThan(container.innerHTML.indexOf("fuel-cheapest-tables"));
  } finally { await act(async () => root.unmount()); get.mockRestore(); }
});

test("전체의 빈 응답은 지원 버전 오류로 단정하거나 다섯 요청으로 숨기지 않는다", async () => {
  const get = vi.spyOn(journey, "forestGet").mockResolvedValue({ generated_at: metrics.generated_at,
    update_pending: false, history_scope_key: null, items: [], history: [] });
  const container = document.createElement("div"), root = createRoot(container);
  try {
    await act(async () => root.render(<FuelStatisticsPage />));
    expect(get).toHaveBeenCalledTimes(1);
    expect(container.querySelector<HTMLSelectElement>('select[aria-label="유종"]')?.value).toBe("ALL");
    expect(container.textContent).toContain("선택한 범위의 전체 유종 통계가 없습니다");
    expect(container.querySelector('[role="alert"]')).toBeNull();
    expect(container.textContent).not.toContain("버전");
  } finally { await act(async () => root.unmount()); get.mockRestore(); }
});

test("평균선과 최저최고 세로선의 뜻 및 과거 극값 미제공을 분리해 표시한다", () => {
  const missing = renderToStaticMarkup(<FuelPriceTrend rows={[historyRow("2026-11-01", 1700)]} />);
  expect(missing).toContain("선: 평균 · 세로선 양 끝: 최저·최고");
  expect(missing).toContain("일부 날짜의 최저·최고가는 미제공");
  const complete = renderToStaticMarkup(<FuelPriceTrend rows={[{ ...historyRow("2026-11-01", 1700), minimum_price: 1600, maximum_price: 1800 }]} />);
  expect(complete).not.toContain("일부 날짜의 최저·최고가는 미제공");
});


test("이전 집계는 알려진 최저가 한 곳을 보존하고 10곳을 꾸며 채우지 않는다", async () => {
  const get = vi.spyOn(journey, "forestGet").mockResolvedValue({ generated_at: metrics.generated_at, update_pending: false, history_scope_key: "all", items: [{ ...metrics, product_code: "B027", scope_key: "all", label: "전국" }], history: [historyRow("2026-10-21", 1700)] });
  const container = document.createElement("div"), root = createRoot(container);
  try {
    await act(async () => root.render(<FuelStatisticsPage />));
    const tables = container.querySelector(".fuel-cheapest-tables")!;
    expect(tables.querySelectorAll("tbody tr")).toHaveLength(1);
    expect(tables.textContent).toContain("최저가 주유소");
    expect(tables.textContent).toContain("10곳 순위가 저장되지 않았습니다");
    expect(tables.textContent).toContain("이 유종의 통계가 없습니다");
  } finally { await act(async () => root.unmount()); get.mockRestore(); }
});


const page = { generated_at: "2026-11-26T00:17:00Z", update_pending: false, history_scope_key: "all",
  items: [{ ...metrics, product_code: "B027", scope_key: "all", label: "전국" }], history: [historyRow("2026-11-26", 1700)] };
const trendPoint = (day: string, average_price: number, extra: Record<string, unknown> = {}) => ({ product_code: "B027", day, first_day: day, last_day: day,
  day_count: 1, generated_at: `${day}T00:17:00Z`, average_price, minimum_price: average_price - 100, maximum_price: average_price + 100, station_count: 1000, ...extra });
async function choosePeriod(container: HTMLElement, value: string) {
  const select = container.querySelector<HTMLSelectElement>('select[aria-label="기간"]')!;
  await act(async () => { select.value = value; select.dispatchEvent(new Event("change", { bubbles: true })); });
}

test("90일은 공개 세대 날짜까지 일 단위 장기 추이를 따로 읽고 같은 차트·표로 보인다", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  const trend = { bucket: "day", from_day: "2026-08-29", to_day: "2026-11-26", label: "전국", generated_at: page.generated_at,
    points: [trendPoint("2026-11-24", 1690), trendPoint("2026-11-26", 1700)] };
  const get = vi.spyOn(journey, "forestGet").mockImplementation(async (path: string) => path.startsWith("forest/fuel/statistics/history") ? trend : page);
  const container = document.createElement("div"); document.body.append(container); const root = createRoot(container);
  try {
    await act(async () => root.render(<FuelStatisticsPage />));
    expect(container.textContent).toContain("최근 30일 평균 유가 · 전국");
    expect(get).toHaveBeenCalledTimes(1);
    await choosePeriod(container, "90");
    expect(get).toHaveBeenCalledTimes(2);
    const url = new URL(`http://x/${get.mock.calls[1][0]}`);
    expect(url.pathname).toBe("/forest/fuel/statistics/history");
    expect(Object.fromEntries(url.searchParams)).toEqual({ scope: "nationwide", scope_key: "all", product_code: "ALL",
      to: "2026-11-26", bucket: "day", from: "2026-08-29" });
    expect(container.textContent).toContain("최근 90일 평균 유가 · 전국");
    expect(container.querySelector('[aria-label="최근 90일 유종별 평균·최저·최고 유가"]')).not.toBeNull();
    expect(container.querySelector('[aria-label="최근 30일 유종별 평균·최저·최고 유가"]')).toBeNull();
    const table = container.querySelector('[aria-label="최근 90일 유가 일별 관측값"]')!;
    expect(table.querySelectorAll("tbody tr")).toHaveLength(2);
    expect(table.textContent).not.toContain("기록 일수");
    expect(container.textContent).toContain("일 단위");
    // 30일로 돌아오면 다시 요청하지 않고 페이지 응답의 30일 이력을 쓴다.
    await choosePeriod(container, "30");
    expect(get).toHaveBeenCalledTimes(2);
    expect(container.querySelector('[aria-label="최근 30일 유종별 평균·최저·최고 유가"]')).not.toBeNull();
    await choosePeriod(container, "365");
    expect(new URL(`http://x/${get.mock.calls[2][0]}`).searchParams.get("from")).toBe("2025-11-27");
  } finally { await act(async () => root.unmount()); container.remove(); get.mockRestore(); }
});

test("전체는 auto 버킷으로 읽고 주 단위 평균의 뜻·기록 일수를 표시한다", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  const trend = { bucket: "week", from_day: "2025-01-02", to_day: "2026-11-26", label: "전국", generated_at: page.generated_at,
    points: [trendPoint("2025-12-29", 1650, { first_day: "2025-12-29", last_day: "2026-01-04", day_count: 7, minimum_price: null }),
      trendPoint("2026-01-05", 1660, { first_day: "2026-01-05", last_day: "2026-01-08", day_count: 4 })] };
  const get = vi.spyOn(journey, "forestGet").mockImplementation(async (path: string) => path.startsWith("forest/fuel/statistics/history") ? trend : page);
  const container = document.createElement("div"); document.body.append(container); const root = createRoot(container);
  try {
    await act(async () => root.render(<FuelStatisticsPage />));
    await choosePeriod(container, "all");
    const url = new URL(`http://x/${get.mock.calls[1][0]}`);
    expect(url.searchParams.get("bucket")).toBe("auto");
    expect(url.searchParams.has("from")).toBe(false);
    expect(container.textContent).toContain("전체 기간 평균 유가 · 전국");
    expect(container.textContent).toContain("주 단위(월요일 시작) · 평균은 그 주 일별 평균의 단순 평균");
    expect(container.textContent).toContain("일부 기간의 최저·최고가는 미제공");
    const table = container.querySelector('[aria-label="전체 기간 유가 주별 관측값"]')!;
    expect(table.textContent).toContain("기록 일수");
    expect(table.textContent).toContain("2025-12-29 → 2026-01-04");
    expect(table.textContent).toContain("미제공");
  } finally { await act(async () => root.unmount()); container.remove(); get.mockRestore(); }
});

test("장기 추이 실패는 30일 통계를 지우지 않고 그 자리에서 알린다", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  const get = vi.spyOn(journey, "forestGet").mockImplementation(async (path: string) => {
    if (path.startsWith("forest/fuel/statistics/history")) {
      if (failures-- > 0) throw new Error("network");
      return { bucket: "day", from_day: "2026-11-26", to_day: "2026-11-26", label: "전국", generated_at: page.generated_at, points: [trendPoint("2026-11-26", 1700)] };
    }
    return page;
  });
  let failures = 1;
  const container = document.createElement("div"); document.body.append(container); const root = createRoot(container);
  try {
    await act(async () => root.render(<FuelStatisticsPage />));
    await choosePeriod(container, "90");
    expect(container.querySelector(".fuel-long-trend [role=alert]")?.textContent).toBe("장기 추이를 불러오지 못했습니다.");
    expect(container.querySelector(".fuel-cheapest-tables")).not.toBeNull();
    // 이 영역만 다시 읽는다(페이지 통계는 다시 요청하지 않는다).
    const calls = get.mock.calls.length;
    await act(async () => container.querySelector<HTMLButtonElement>(".fuel-long-trend-retry")!.click());
    expect(get.mock.calls.slice(calls).map(([path]) => String(path).split("?")[0])).toEqual(["forest/fuel/statistics/history"]);
    expect(container.querySelector(".fuel-long-trend [role=alert]")).toBeNull();
    expect(container.querySelector('table[aria-label="최근 90일 유가 일별 관측값"]')).not.toBeNull();
  } finally { await act(async () => root.unmount()); container.remove(); get.mockRestore(); }
});

test("추이 다시 조회가 또 실패해도 초점이 body로 떨어지지 않고 새 버튼으로 돌아온다", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  const get = vi.spyOn(journey, "forestGet").mockImplementation(async (path: string) => {
    if (path.startsWith("forest/fuel/statistics/history")) throw new Error("network");
    return page;
  });
  const container = document.createElement("div"); document.body.append(container); const root = createRoot(container);
  try {
    await act(async () => root.render(<FuelStatisticsPage />));
    await choosePeriod(container, "90");
    const retry = container.querySelector<HTMLButtonElement>(".fuel-long-trend-retry")!;
    retry.focus();
    await act(async () => retry.click());
    const again = container.querySelector<HTMLButtonElement>(".fuel-long-trend-retry")!;
    expect(again).not.toBeNull();
    expect(document.activeElement).toBe(again);
  } finally { await act(async () => root.unmount()); container.remove(); get.mockRestore(); }
});

test("주·월 점 간격에서는 선을 끊지 않고 그보다 먼 빈 기간에서만 끊는다", async () => {
  const { fuelLineValues } = await import("@/lib/fuel-chart-model");
  const weekly = fuelLineValues([{ time: "2026-01-05", average: 1 }, { time: "2026-01-12", average: 2 }, { time: "2026-01-26", average: 3 }], 7);
  expect(weekly.map(([, value]) => value)).toEqual([1, 2, null, 3]);
  const monthly = fuelLineValues([{ time: "2026-01-01", average: 1 }, { time: "2026-02-01", average: 2 }, { time: "2026-03-01", average: 3 }, { time: "2026-05-01", average: 4 }], 31);
  expect(monthly.map(([, value]) => value)).toEqual([1, 2, 3, null, 4]);
  expect(fuelLineValues([{ time: "2026-01-01", average: 1 }, { time: "2026-01-03", average: 2 }]).map(([, value]) => value)).toEqual([1, null, 2]);
});

test("점이 많은 장기 추이는 최저·최고를 세로선 대신 점선으로 그린다고 알린다", () => {
  const points = Array.from({ length: 90 }, (_, i) => trendPoint(new Date(Date.UTC(2026, 7, 29 + i)).toISOString().slice(0, 10), 1700 + i));
  const many = renderToStaticMarkup(<FuelLongTrend period="90" trend={{ bucket: "day", from_day: "2026-08-29", to_day: "2026-11-26", label: "전국", generated_at: page.generated_at, points }} />);
  expect(many).toContain("실선: 평균 · 같은 색 점선: 최저·최고");
  const few = renderToStaticMarkup(<FuelLongTrend period="90" trend={{ bucket: "day", from_day: "2026-11-25", to_day: "2026-11-26", label: "전국", generated_at: page.generated_at, points: points.slice(0, 2) }} />);
  expect(few).toContain("세로선 양 끝: 최저·최고");
  expect(renderToStaticMarkup(<FuelLongTrend period="all" trend={{ bucket: "month", from_day: null, to_day: null, label: null, generated_at: null, points: [] }} />)).toContain("이 기간의 추이 데이터가 없습니다");
});

test("1년·모든 유종 추이 표는 60행씩 쪽으로 나누고 표준 pager·쪽 안내로 이동한다(차트는 모든 점)", async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  const products = ["B027", "D047", "B034", "K015", "C004"];
  const days = Array.from({ length: 365 }, (_, i) => new Date(Date.UTC(2025, 10, 27 + i)).toISOString().slice(0, 10));
  // API 순서(유종 → 날짜 오름차순). 표는 최신 날짜부터(같은 날은 유종 순) 보인다.
  const points = products.flatMap(product_code => days.map(day => trendPoint(day, 1700, { product_code })));
  const trend = { bucket: "day" as const, from_day: days[0], to_day: days.at(-1)!, label: "전국", generated_at: page.generated_at, points };
  const container = document.createElement("div"); document.body.append(container); const root = createRoot(container);
  try {
    await act(async () => root.render(<FuelLongTrend period="365" trend={trend} />));
    const pages = Math.ceil(points.length / TREND_TABLE_PAGE_SIZE);
    expect(points).toHaveLength(1825);
    const table = () => container.querySelector('table[aria-label^="최근 1년 유가 일별 관측값"]')!;
    expect(table().getAttribute("aria-label")).toBe(`최근 1년 유가 일별 관측값 1/${pages}쪽`);
    expect(table().querySelectorAll("tbody tr")).toHaveLength(TREND_TABLE_PAGE_SIZE);
    const firstRow = () => [...table().querySelectorAll("tbody tr")[0].querySelectorAll("td")].slice(0, 2).map(cell => cell.textContent);
    expect(firstRow()).toEqual([days.at(-1), "휘발유"]);
    expect([...table().querySelectorAll("tbody tr")].slice(0, 5).map(row => row.querySelectorAll("td")[1].textContent)).toEqual(["휘발유", "경유", "고급유", "LPG", "등유"]);
    expect(container.querySelector("summary")?.textContent).toBe("일별 가격 표 · 1,825건");
    // pager는 표 위, 가로 스크롤 영역(.fuel-stat-table) 밖이다.
    expect(container.querySelector(".fuel-stat-table nav")).toBeNull();
    expect(container.querySelector(".fuel-long-trend-table-pager")!.compareDocumentPosition(table()) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    const nav = container.querySelector('nav[aria-label="일별 가격 표 pagination"]')!;
    expect(nav.textContent).toContain(`페이지 1 / ${pages}`);
    expect(container.querySelector<HTMLButtonElement>('button[aria-label="일별 가격 표 이전 페이지"]')!.disabled).toBe(true);
    await act(async () => container.querySelector<HTMLButtonElement>('button[aria-label="일별 가격 표 다음 페이지"]')!.click());
    expect(table().getAttribute("aria-label")).toBe(`최근 1년 유가 일별 관측값 2/${pages}쪽`);
    expect(container.querySelector(".fuel-long-trend-table-pager [role=status]")?.textContent).toBe(`일별 가격 표 2/${pages}쪽 · 61–120번째 / 총 1,825건`);
    expect(firstRow()).toEqual([days.at(-13), "휘발유"]);
    // 마지막 쪽으로 가면 누른 버튼이 disabled가 된다. 초점은 body로 떨어지지 않고 같은 pager의 첫 페이지 버튼으로 옮긴다.
    const last = container.querySelector<HTMLButtonElement>('button[aria-label="일별 가격 표 마지막 페이지"]')!;
    last.focus();
    await act(async () => last.click());
    expect(table().querySelectorAll("tbody tr")).toHaveLength(points.length - (pages - 1) * TREND_TABLE_PAGE_SIZE);
    expect(firstRow()[0]).toBe(days[4]);
    expect(container.querySelector<HTMLButtonElement>('button[aria-label="일별 가격 표 다음 페이지"]')!.disabled).toBe(true);
    expect(document.activeElement?.getAttribute("aria-label")).toBe("일별 가격 표 첫 페이지");
    const first = document.activeElement as HTMLButtonElement;
    await act(async () => first.click());
    expect(document.activeElement?.getAttribute("aria-label")).toBe("일별 가격 표 다음 페이지");
    // 새 응답(다른 기간·새로고침)은 첫 쪽부터 본다.
    await act(async () => root.render(<FuelLongTrend period="365" trend={{ ...trend, generated_at: "2026-11-27T00:17:00Z" }} />));
    expect(table().getAttribute("aria-label")).toBe(`최근 1년 유가 일별 관측값 1/${pages}쪽`);
    // 60행 이하는 pager 없이 한 표다.
    await act(async () => root.render(<FuelLongTrend period="90" trend={{ ...trend, points: points.slice(0, TREND_TABLE_PAGE_SIZE) }} />));
    expect(container.querySelector("nav[aria-label$=pagination]")).toBeNull();
    expect(container.querySelector('table[aria-label="최근 90일 유가 일별 관측값"]')).not.toBeNull();
  } finally { await act(async () => root.unmount()); container.remove(); }
});
