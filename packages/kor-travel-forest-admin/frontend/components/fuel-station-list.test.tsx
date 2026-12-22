// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { loadFuelRanking, type FuelRankingViewport } from "@/lib/fuel-viewport-ranking";
import type { Place } from "@/lib/journey";
import { DEFAULT_PUBLIC_FUEL_FILTERS } from "@/lib/public-fuel-filters";
import { FuelStationList, useFuelRankingProduct } from "./fuel-station-list";

vi.mock("@/lib/fuel-viewport-ranking", () => ({ loadFuelRanking: vi.fn() }));

const viewport: FuelRankingViewport = {
  center: [127, 37], bounds: { west: 126.98, south: 36.98, east: 127.02, north: 37.02 },
};
const props = { sorted: true, viewport, products: ["B027"], filters: { ...DEFAULT_PUBLIC_FUEL_FILTERS, self_only: true },
  items: [], clustered: true, onSelect: vi.fn(), onCenter: vi.fn() };
function ListHarness(props: Omit<React.ComponentProps<typeof FuelStationList>, "rankingProduct">) {
  const rankingProduct = useFuelRankingProduct(props.products);
  return <FuelStationList {...props} rankingProduct={rankingProduct} />;
}
const load = vi.mocked(loadFuelRanking);
type Page = Awaited<ReturnType<typeof loadFuelRanking>>;
function page(ids: number[], extra: Partial<Page> = {}): Page {
  return { scope: "radius_5km", generation: "first", cohortRevision: "self-v1", stale: false, total: 4,
    stations: ids.map(id => ({ station_key: String(id), name: `주유소 ${id}`, price: 1500, address: null,
      longitude: 127, latitude: 37, distance_m: id })), ...extra };
}
const tick = (ms = 250) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
const offsets = () => load.mock.calls.map(call => call[2]);
const row = (id: number) => screen.queryByText(`주유소 ${id}`)?.closest("button") ?? null;
const more = () => screen.getByRole("button", { name: "100곳 더 보기" });

beforeEach(() => { vi.useFakeTimers(); load.mockReset(); });
afterEach(() => { cleanup(); vi.useRealTimers(); });

it.each([{ generation: "second" }, { cohortRevision: "self-v2" }])("restarts on a changed page revision %j even when the count is unchanged", async change => {
  load.mockResolvedValueOnce(page([1, 2])).mockResolvedValueOnce(page([3, 4], change)).mockResolvedValueOnce(page([5, 6], change));
  render(<ListHarness {...props} />);
  await tick();
  fireEvent.click(more());
  await tick(0);
  expect(row(1)).toBeNull();
  expect(row(3)).toBeNull();
  await tick();
  expect(offsets()).toEqual([0, 2, 0]);
  expect(row(5)).toBeTruthy();
  expect(row(2)).toBeNull();
});

it("appends by actual page length on scroll, preserves rows after failure and waits for explicit retry", async () => {
  load.mockResolvedValueOnce(page([1, 2])).mockRejectedValueOnce(Error("503")).mockResolvedValueOnce(page([3, 4]));
  const { container } = render(<ListHarness {...props} />);
  await tick();
  const scroller = container.querySelector(".fuel-station-scroll")!;
  Object.defineProperties(scroller, { clientHeight: { value: 100 }, scrollHeight: { value: 300 }, scrollTop: { value: 190 } });
  fireEvent.scroll(scroller);
  await tick();
  expect(screen.getByRole("alert")).toBeTruthy();
  expect(row(2)).toBeTruthy();
  fireEvent.scroll(scroller);
  await tick();
  expect(offsets()).toEqual([0, 2]);
  fireEvent.click(screen.getByRole("button", { name: "다시 조회" }));
  await tick();
  expect(offsets()).toEqual([0, 2, 2]);
  expect(screen.getAllByRole("listitem")).toHaveLength(4);
  fireEvent.click(row(4)!);
  expect(props.onSelect).toHaveBeenCalledWith(expect.objectContaining({ kind: "fuel_station", id: 4, name: "주유소 4" }), row(4));
  expect(screen.queryByRole("button", { name: "100곳 더 보기" })).toBeNull();
});

it.each([true, false])("centers an addressless station independently of its detail trigger (sorted=%s)", async sorted => {
  const place: Place = {
    kind: "fuel_station", source: "opinet_browser", id: 7, name: "주유소 7", address: null, longitude: 127, latitude: 37,
    prices: [{ product_code: "B027", price: 1500, observed_at: "" }], updated_at: "", facilities: [], line_names: [],
  };
  const onCenter = vi.fn(), onSelect = vi.fn();
  load.mockResolvedValue(page([7], { total: 1 }));
  render(<ListHarness {...props} sorted={sorted} items={[place]} onSelect={onSelect} onCenter={onCenter} />);
  await tick();

  const detail = row(7)!;
  const center = screen.getByRole("button", { name: "주유소 7 지도 위치로 이동" });
  expect(detail.dataset.placeKey).toBe("fuel_station:7");
  expect(detail.previousElementSibling).toBe(center);
  expect(center.tagName).toBe("BUTTON");
  center.focus();
  expect(document.activeElement).toBe(center);
  fireEvent.click(center);
  expect(onCenter).toHaveBeenCalledExactlyOnceWith(place);
  expect(onSelect).not.toHaveBeenCalled();
  expect(detail.getAttribute("aria-pressed")).toBe("false");

  fireEvent.click(detail);
  expect(onSelect).toHaveBeenCalledExactlyOnceWith(place, detail);
  expect(onCenter).toHaveBeenCalledTimes(1);
});

it("keeps detail available without a center action for invalid ranked or marker coordinates", async () => {
  const invalid = page([1, 2]);
  invalid.stations[0].latitude = 91;
  invalid.stations[1].longitude = NaN;
  load.mockResolvedValue(invalid);
  const { rerender } = render(<ListHarness {...props} />);
  await tick();
  expect(screen.getAllByRole("listitem")).toHaveLength(2);
  expect(row(1)).toBeTruthy();
  expect(screen.queryByRole("button", { name: /지도 위치로 이동$/ })).toBeNull();

  const items: Place[] = invalid.stations.map((station, index) => ({
    kind: "fuel_station", source: "opinet_browser", id: Number(station.station_key), name: station.name,
    latitude: index === 0 ? null : 37, longitude: index === 0 ? 127 : 181,
    prices: [], updated_at: "", facilities: [], line_names: [],
  }));
  rerender(<ListHarness {...props} sorted={false} items={items} />);
  expect(row(1)).toBeTruthy();
  expect(row(2)).toBeTruthy();
  expect(screen.queryByRole("button", { name: /지도 위치로 이동$/ })).toBeNull();
});

it("waits for the map, aborts the old viewport and refreshes when sorting is re-enabled", async () => {
  let finish!: (result: Page) => void;
  load.mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }))
    .mockResolvedValueOnce(page([2], { stale: true })).mockResolvedValueOnce(page([3]));
  const { rerender } = render(<ListHarness {...props} viewport={undefined} />);
  await tick();
  expect(load).not.toHaveBeenCalled();
  rerender(<ListHarness {...props} />);
  await tick();
  const signal = load.mock.calls[0][3];
  const moved = { ...viewport, center: [127.01, 37] } satisfies FuelRankingViewport;
  rerender(<ListHarness {...props} viewport={moved} />);
  expect(signal.aborted).toBe(true);
  await tick();
  await act(async () => finish(page([1])));
  expect(row(1)).toBeNull();
  expect(screen.getByText(/갱신이 지연/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "목록 접기" }));
  rerender(<ListHarness {...props} viewport={moved} sorted={false} />);
  rerender(<ListHarness {...props} viewport={moved} />);
  await tick();
  fireEvent.click(screen.getByRole("button", { name: "목록 펼치기" }));
  expect(offsets()).toEqual([0, 0, 0]);
  expect(row(3)).toBeTruthy();
  expect(screen.queryByText(/갱신이 지연/)).toBeNull();
});

it("ranks one selected fuel at a time and applies near_min only for a single map product", async () => {
  load.mockResolvedValue(page([]));
  const filters = { ...props.filters, near_min: 20 };
  const { rerender } = render(<ListHarness {...props} filters={filters} products={["B027", "C004"]} />);
  await tick();
  fireEvent.change(screen.getByRole("combobox", { name: "정렬 기준 유종" }), { target: { value: "C004" } });
  await tick();
  expect(load.mock.calls.at(-1)).toMatchObject({ 1: "C004", 4: { self_only: true, near_min: null } });
  rerender(<ListHarness {...props} filters={filters} products={["C004"]} />);
  await tick();
  expect(load.mock.calls.at(-1)).toMatchObject({ 1: "C004", 4: { self_only: true, near_min: 20 } });
});
