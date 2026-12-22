// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { isAllowedForestPath } from "@/lib/forest";
import { filterSourceFeatures, safeHomepage, sourceFeatureDetails, type SourceFeature } from "@/lib/source-features";

vi.mock("maplibre-gl", () => ({ setWorkerUrl: vi.fn() }));
vi.mock("vworld-map-web", () => ({
  VWorldMapView: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
  ClusterLayer: ({ points, renderMarker }: { points: { id: string }[]; renderMarker: (point: unknown) => React.ReactNode }) =>
    <>{points.map((point) => <div key={point.id}>{renderMarker(point)}</div>)}</>,
}));
vi.mock("@kor-travel/ui/map-engine", () => ({
  createMapStatusFallback: () => () => null, MapStatusOverlay: () => null, useMapBasemap: () => ({ mapProps: {}, controls: null, notice: null }),
}));
vi.mock("./map-overlays", () => ({
  ZoomButtons: () => null, OverlapPopup: () => null, ClusterBubble: () => null, MarkerBadge: () => null,
  CameraRequest: ({ target }: { target?: { center: number[] } }) => <output data-testid="camera">{target?.center.join(",")}</output>,
  MapMarkerButton: ({ ariaLabel, pressed, onClick }: { ariaLabel: string; pressed?: boolean; onClick: () => void }) =>
    <button aria-label={`지도 ${ariaLabel}`} aria-pressed={pressed} onClick={onClick} />,
}));

import { SourceFeatureExplorer } from "./source-feature-explorer";

const feature = (id: number, values: Partial<SourceFeature>): SourceFeature => ({
  id, source_entity_id: `${id}`, name: `숲${id}`, latitude: 37 + id, longitude: 127 + id, region_name: "경기도", address: "경기도 가평군",
  phone_number: null, homepage_url: null, operating_status: null, attributes: {}, revision: 1,
  changed_at: "2026-12-22T00:00:00Z", last_seen_at: "2026-12-22T00:00:00Z", retired_at: null, ...values,
});
const items = [
  feature(1, { name: "춘천숲자연휴양림", region_name: "강원특별자치도", address: "강원특별자치도 춘천시", homepage_url: "https://example.test/",
    attributes: { entrance_fee: "0", accommodation_available: "Y", main_facilities: "숲속의집+야영장", capacity: "100" } }),
  feature(2, { name: "계명산자연휴양림", operating_status: "휴장" }),
  feature(3, { name: "좌표없는숲", latitude: null, longitude: null }),
];
const respond = (body: unknown, status = 200) => vi.mocked(fetch).mockResolvedValue(new Response(JSON.stringify(body), { status }));
const list = { dataset: "krforest_recreation_forests", title: "자연휴양림", attribution: "표준데이터", source_url: "https://example.test/source",
  last_success_at: "2026-12-22T00:00:00Z", last_attempt_failed: false, total: 3, regions: ["강원특별자치도", "경기도"], items };

beforeEach(() => vi.stubGlobal("fetch", vi.fn()));
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

test("목록과 지도에서 같은 항목을 고르고 상세를 본다", async () => {
  respond(list);
  render(<SourceFeatureExplorer dataset="krforest_recreation_forests" noun="휴양림" />);
  const listing = await screen.findByRole("list", { name: "휴양림 목록" });
  expect(within(listing).getAllByRole("listitem")).toHaveLength(3);
  expect(screen.getByText(/좌표가 없어 지도에 없는 곳 1곳/)).toBeTruthy();
  fireEvent.click(within(listing).getByRole("button", { name: /춘천숲자연휴양림/ }));
  const detail = screen.getByRole("article", { name: "춘천숲자연휴양림 상세" });
  expect(detail.textContent).toContain("숲속의집, 야영장");
  expect(detail.textContent).toContain("무료");
  expect(screen.getByTestId("camera").textContent).toBe("128,38");
  expect(screen.getByRole("button", { name: "지도 춘천숲자연휴양림" }).getAttribute("aria-pressed")).toBe("true");
  fireEvent.click(screen.getByRole("button", { name: "지도 계명산자연휴양림, 휴장" }));
  expect(screen.getByRole("article", { name: "계명산자연휴양림 상세" }).textContent).toContain("휴장");
});

test("검색과 시도 조건이 목록과 지도에 함께 적용된다", async () => {
  respond(list);
  render(<SourceFeatureExplorer dataset="krforest_recreation_forests" noun="휴양림" />);
  await screen.findByRole("list", { name: "휴양림 목록" });
  fireEvent.change(screen.getByLabelText("시도"), { target: { value: "강원특별자치도" } });
  expect(screen.getAllByRole("listitem")).toHaveLength(1);
  expect(screen.queryByRole("button", { name: /지도 계명산/ })).toBeNull();
  fireEvent.change(screen.getByLabelText("이름·주소 검색"), { target: { value: "없는 이름" } });
  expect(screen.getByText("검색 결과 없음")).toBeTruthy();
});

test("저장한 자료가 없거나 조회에 실패하면 이유를 알린다", async () => {
  respond({ ...list, items: [], total: 0, regions: [], last_success_at: null });
  const first = render(<SourceFeatureExplorer dataset="krforest_recreation_forests" noun="휴양림" />);
  expect(await screen.findByText("수집 대기")).toBeTruthy();
  first.unmount();
  respond({ detail: "오류" }, 500);
  render(<SourceFeatureExplorer dataset="krforest_recreation_forests" noun="휴양림" />);
  expect(await screen.findByText(/불러오지 못했습니다/)).toBeTruthy();
});

test("표시 규칙과 관리 BFF 허용 경로", () => {
  expect(filterSourceFeatures(items, "춘천 자연", "")).toEqual([items[0]]);
  expect(sourceFeatureDetails(items[1])).toEqual([]);
  expect(safeHomepage("javascript:alert(1)")).toBeNull();
  expect(isAllowedForestPath(["forest", "source-features", "krforest_recreation_forests"])).toBe(true);
  expect(isAllowedForestPath(["forest", "source-features", "unknown"])).toBe(false);
  expect(isAllowedForestPath(["forest", "source-features"])).toBe(false);
});
