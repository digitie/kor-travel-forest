// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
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
  FitBoundsRequest: ({ target }: { target?: { bounds: number[] } }) => <output data-testid="bounds">{target?.bounds.join(",")}</output>,
  ZoomButtons: () => null, OverlapPopup: () => null, ClusterBubble: () => null, MarkerBadge: () => null,
  CameraRequest: ({ target }: { target?: { center: number[] } }) => <output data-testid="camera">{target?.center.join(",")}</output>,
  MapMarkerButton: ({ ariaLabel, pressed, onClick }: { ariaLabel: string; pressed?: boolean; onClick: () => void }) =>
    <button aria-label={`지도 ${ariaLabel}`} aria-pressed={pressed} onClick={onClick} />,
}));

vi.mock("./source-route-layer", () => ({ SourceRouteLayer: ({ geometry }: { geometry: { type: string } }) => <output data-testid="route">{geometry.type}</output> }));

import { FacilityExplorer } from "./facility-explorer";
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
  last_success_at: "2026-12-22T00:00:00Z", last_attempt_failed: false, total: 3, regions: ["강원특별자치도", "경기도"], subsets: {}, items };

beforeEach(() => vi.stubGlobal("fetch", vi.fn()));
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

test("목록과 지도에서 같은 항목을 고르고 상세를 본다", async () => {
  respond(list);
  render(<SourceFeatureExplorer dataset="krforest_recreation_forests" />);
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
  render(<SourceFeatureExplorer dataset="krforest_recreation_forests" />);
  await screen.findByRole("list", { name: "휴양림 목록" });
  fireEvent.change(screen.getByLabelText("시도"), { target: { value: "강원특별자치도" } });
  expect(screen.getAllByRole("listitem")).toHaveLength(1);
  expect(screen.queryByRole("button", { name: /지도 계명산/ })).toBeNull();
  fireEvent.change(screen.getByLabelText("이름·주소 검색"), { target: { value: "없는 이름" } });
  expect(screen.getByText("검색 결과 없음")).toBeTruthy();
});

test("저장한 자료가 없거나 조회에 실패하면 이유를 알린다", async () => {
  respond({ ...list, items: [], total: 0, regions: [], last_success_at: null });
  const first = render(<SourceFeatureExplorer dataset="krforest_recreation_forests" />);
  expect(await screen.findByText("수집 대기")).toBeTruthy();
  first.unmount();
  respond({ detail: "오류" }, 500);
  render(<SourceFeatureExplorer dataset="krforest_recreation_forests" />);
  expect(await screen.findByText(/불러오지 못했습니다/)).toBeTruthy();
});

test("코스는 서버에서 거르고 고른 코스의 선을 그린다", async () => {
  const course = feature(7, { name: "가리산_0000000001", subset: "15098177", region_name: null, address: null,
    attributes: { mountain_name: "가리산", is_representative: true, length_meters: 5432.1, part_count: 2, elevation_min: 376, elevation_max: 1050 } });
  const lines = [[[127.9, 37.8], [128, 37.9]], [[128.1, 37.7], [128.2, 37.75]]];
  vi.mocked(fetch).mockImplementation(async (input) => new Response(JSON.stringify(String(input).includes("/geometry")
    ? { type: "MultiLineString", coordinates: lines }
    : { ...list, dataset: "krmount_courses", total: 3000, regions: [], subsets: { "15098177": "100대 명산", "15098179": "오감만족 숲길" }, items: [course] })));
  render(<SourceFeatureExplorer dataset="krmount_courses" />);
  const row = await screen.findByRole("button", { name: /^가리산_0000000001대표/ });
  expect(row.textContent).toContain("가리산 · 5.4km");
  expect(screen.getByText(/3,000개 중 앞의 1개만/)).toBeTruthy();
  const requested = () => vi.mocked(fetch).mock.calls.map(([input]) => String(input));
  expect(requested()[0]).toContain("subset=15098177");
  fireEvent.click(row);
  expect((await screen.findByTestId("route")).textContent).toBe("MultiLineString");
  expect(screen.getByTestId("bounds").textContent).toBe("127.9,37.7,128.2,37.9");
  expect(screen.getByTestId("camera").textContent).toBe("");
  expect(screen.getByRole("article").textContent).toContain("2개로 나뉨");
  fireEvent.change(screen.getByLabelText("코스·산 이름 검색"), { target: { value: "북한산" } });
  fireEvent.change(screen.getByLabelText("자료"), { target: { value: "15098179" } });
  await waitFor(() => expect(requested().at(-1)).toMatch(/q=%EB.*subset=15098179/));
});

test("일부를 읽지 못한 자료는 반영한 시각과 함께 알린다", async () => {
  vi.mocked(fetch).mockImplementation(async () => new Response(JSON.stringify({ ...list, last_success_at: null,
    last_applied_at: "2026-12-23T03:00:00Z", partially_unread: true, last_attempt_failed: true })));
  render(<SourceFeatureExplorer dataset="krforest_recreation_forests" />);
  expect(await screen.findByText(/원천의 일부를 읽지 못했습니다/)).toBeTruthy();
  expect(screen.queryByText(/최근 수집에 실패했습니다/)).toBeNull();
  expect(screen.getByText(/수집 .*12/)).toBeTruthy();
});

test("표시 규칙과 관리 BFF 허용 경로", () => {
  expect(filterSourceFeatures(items, "춘천 자연", "")).toEqual([items[0]]);
  expect(sourceFeatureDetails(items[1])).toEqual([]);
  expect(safeHomepage("javascript:alert(1)")).toBeNull();
  expect(isAllowedForestPath(["forest", "source-features", "krforest_recreation_forests"])).toBe(true);
  expect(isAllowedForestPath(["forest", "source-features", "unknown"])).toBe(false);
  expect(isAllowedForestPath(["forest", "source-features", "krmount_courses", "12", "geometry"])).toBe(true);
  expect(isAllowedForestPath(["forest", "source-features", "krmount_courses", "0", "geometry"])).toBe(false);
  expect(isAllowedForestPath(["other", "source-features", "krmount_courses", "12", "geometry"])).toBe(false);
  expect(isAllowedForestPath(["forest", "source-features"])).toBe(false);
});

test("시설 종류를 바꾸면 그 자료를 새로 읽고 검색을 비운다", async () => {
  vi.mocked(fetch).mockImplementation(async (input) => {
    const restroom = String(input).includes("knps_restrooms");
    return new Response(JSON.stringify({ ...list, dataset: restroom ? "knps_restrooms" : "krforest_arboretums", total: 1, items: [
      restroom ? feature(1, { name: "갑사화장실", attributes: { facility_type: "화장실", wheelchair_accessible: true } })
        : feature(1, { name: "국립수목원", attributes: { category: "수목원", owner_type: "국립" } })] }));
  });
  render(<FacilityExplorer />);
  fireEvent.click(await screen.findByRole("button", { name: /^국립수목원/ }));
  expect(screen.getByRole("article").textContent).toContain("운영 주체국립");
  fireEvent.change(screen.getByLabelText("이름·주소 검색"), { target: { value: "국립" } });
  fireEvent.change(screen.getByLabelText("시설 종류"), { target: { value: "knps_restrooms" } });
  fireEvent.click(await screen.findByRole("button", { name: /^갑사화장실/ }));
  expect(screen.getByRole("article").textContent).toContain("장애인 화장실있음");
  expect((screen.getByLabelText("이름·주소 검색") as HTMLInputElement).value).toBe("");
});

test("국립공원 경계는 테두리와 지정 정보를 보여 준다", async () => {
  const square = [[[127.9, 37.8], [128, 37.8], [128, 37.9], [127.9, 37.8]]];
  vi.mocked(fetch).mockImplementation(async (input) => new Response(JSON.stringify(String(input).includes("/geometry")
    ? { type: "MultiPolygon", coordinates: [square, [[[128.1, 37.7], [128.2, 37.7], [128.2, 37.75], [128.1, 37.7]]]] }
    : { ...list, dataset: "knps_protected_areas", total: 1, items: [feature(3, { name: "소매물도 등대섬", region_name: null, address: null,
      attributes: { area_kind: "protected_area", designation: "명승", designation_number: "18", area_square_meters: 68_113 } })] })));
  render(<SourceFeatureExplorer dataset="knps_protected_areas" />);
  const row = await screen.findByRole("button", { name: /^소매물도 등대섬/ });
  expect(row.textContent).toContain("명승");
  fireEvent.click(row);
  expect((await screen.findByTestId("route")).textContent).toBe("MultiPolygon");
  expect(screen.getByTestId("bounds").textContent).toBe("127.9,37.7,128.2,37.9");
  expect(screen.getByRole("article").textContent).toContain("지정명승 제18호");
  expect(screen.getByRole("article").textContent).toContain("0.07㎢");
});

test("탐방로는 방향, 걷는 시간, 길 모양을 보여 준다", () => {
  expect(sourceFeatureDetails(feature(4, { attributes: { begin_name: "중산리", end_name: "천왕봉", duration_minutes: 240, return_minutes: 180,
    length_meters: 5400, course_shape: "network", part_count: 3 } }))).toEqual([
    ["구간", "중산리 → 천왕봉"], ["길이", "5.4km"], ["걷는 시간", "가는 길 240분, 오는 길 180분"], ["길 모양", "갈림길이 있거나 끊어짐"]]);
});

test("등산로는 시도로 좁혀 서버에 묻고 오래된 자료의 연도를 보여 준다", async () => {
  respond({ ...list, dataset: "krforest_mountain_trails", title: "등산로", reference_date: "2016-12-31", regions: ["서울특별시", "경기도"], total: 1, items: [
    feature(7, { name: "북한산 등산로", address: null, region_name: "서울특별시", attributes: { difficulty: "hard", ascent_minutes: 50, descent_minutes: 40,
      surfaces: ["암석", "토사"], duplicate_of: { name: "북한산성코스" } } })] });
  render(<SourceFeatureExplorer dataset="krforest_mountain_trails" />);
  fireEvent.click(await screen.findByRole("button", { name: /^북한산 등산로/ }));
  expect(String(vi.mocked(fetch).mock.calls[0]?.[0])).toContain(`region=${encodeURIComponent("서울특별시")}`);
  expect(screen.getByText(/2016년 자료/)).toBeTruthy();
  const detail = screen.getByRole("article", { name: "북한산 등산로 상세" }).textContent;
  for (const text of ["어려움", "50분", "암석, 토사", "북한산성코스"]) expect(detail).toContain(text);
  fireEvent.change(screen.getByLabelText("시도"), { target: { value: "경기도" } });
  await waitFor(() => expect(String(vi.mocked(fetch).mock.calls.at(-1)?.[0])).toContain(`region=${encodeURIComponent("경기도")}`));
});
