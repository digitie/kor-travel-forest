// @vitest-environment jsdom
import { act, useEffect, type ReactNode } from "react";
import { MapDetailOverlay } from "@kor-travel/ui/map-controls";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { hasCoordinates, type Place } from "@/lib/journey";
import type { PublicParkingItem, PublicParkingPage } from "@/lib/public-parking";

const mapMounts = vi.hoisted(() => ({ count: 0 }));
vi.mock("./forest-map", () => ({ ForestMap: (props: Parameters<typeof MockMap>[0]) => <MockMap {...props} /> }));
function MockMap({ mode, places, toolbar, feedback, listContent, details, detailTitle, onSelectPlace, onViewChange }: {
  mode?: string; places?: Place[]; toolbar: ReactNode; feedback: ReactNode; listContent: ReactNode;
  details?: ReactNode; detailTitle?: ReactNode; onSelectPlace: (place: Place) => void; onViewChange?: (view: "map" | "list") => void;
}) {
  useEffect(() => { mapMounts.count += 1; }, []);
  return places === undefined ? <div aria-label="화면 범위 지도 모의" data-mode={mode}>{toolbar}{feedback}<button type="button" onClick={() => onViewChange?.("list")}>목록</button></div> : <div>{toolbar}{feedback}<div aria-label="지도 모의">{places.filter(hasCoordinates).map(place => <button key={place.id} type="button" onClick={() => onSelectPlace(place)}>{place.name} 지도</button>)}</div>{listContent}<h2>{detailTitle}</h2>{details}</div>;
}
import { PublicParkingDetails } from "./public-parking-details";
import { PublicParkingLots } from "./public-parking-lots";

const lot = (id = 1, change: Partial<PublicParkingItem> = {}): PublicParkingItem => ({
  id, source: "datagokr_parking_lots", provider_id: `P${id}`, name: `저장주차장${id}`,
  category: "공영", parking_type: "노외", road_address: "시험시 중앙로", land_address: "시험 지번",
  longitude: 127, latitude: 37.5, capacity: 20, fee_info: "유료", basic_minutes: 30, basic_fee: 0,
  additional_minutes: null, additional_fee: null, daily_minutes: 1440, daily_fee: 5000,
  monthly_fee: null, operating_days: "평일+토요일", opening_hours: {
    weekday_open: "09:00", weekday_close: "18:00", saturday_open: null,
    saturday_close: null, holiday_open: null, holiday_close: null,
  }, payment_methods: "카드", notes: "관리기관 안내 확인", phone: "031-123-4567",
  institution_name: "시험시청", institution_code: "T1", disabled_parking: "2면",
  reference_date: "2026-10-01", collected_at: "2026-11-03T00:00:00Z", is_current: true, ...change,
});
const page = (items: PublicParkingItem[], change: Partial<PublicParkingPage> = {}): PublicParkingPage => ({
  generated_at: "2026-11-03T00:00:00Z", collection: { source: "datagokr_parking_lots",
    last_success_at: "2026-11-03T00:00:00Z", failed: false, stale: false, last_attempt_failed: false },
  items, has_more: false, next_cursor: null, ...change,
});
const response = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
beforeEach(() => { Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true }); vi.stubGlobal("fetch", vi.fn()); });
afterEach(() => vi.unstubAllGlobals());
async function mount(node: ReactNode) {
  const container = document.createElement("div"); document.body.append(container);
  const root = createRoot(container); await act(async () => root.render(node));
  return { container, root, done: async () => { await act(async () => root.unmount()); container.remove(); } };
}
async function mountList() {
  // 첫 화면 지도는 화면 범위 조회다. 기존 목록·검색 흐름은 목록 보기에서 확인한다.
  const mounted = await mount(<PublicParkingLots />);
  await click(mounted.container, "목록");
  return mounted;
}
async function click(container: HTMLElement, label: string) {
  await act(async () => [...container.querySelectorAll<HTMLButtonElement>("button")].find(button => button.textContent === label)!.click());
}

test("좌표 없는 주차장을 목록에 보존하고 cursor 더 보기·정적 상세·미제공을 연결한다", async () => {
  const first = lot(1, { latitude: null, longitude: null, capacity: 0 });
  vi.mocked(fetch).mockImplementation(async input => {
    const url = new URL(String(input), "http://test");
    if (url.pathname.endsWith("/1")) return response({ ...first, raw: { private: "raw-노출금지" } });
    return response(url.searchParams.has("cursor") ? page([first, lot(2)])
      : page([first], { has_more: true, next_cursor: "a/b+=" }));
  });
  const { container, done } = await mountList();
  try {
    expect(container.querySelector('[aria-label="지도 모의"]')?.textContent).not.toContain(first.name);
    expect(container.querySelector('[aria-label="일반 주차장 목록"]')?.textContent).toContain("좌표 미등록");
    expect(container.textContent).toContain("총 0면");
    await click(container, "주차장 100곳 더 불러오기");
    const url = new URL(String(vi.mocked(fetch).mock.calls.at(-1)![0]), "http://test");
    expect(url.searchParams.get("cursor")).toBe("a/b+=");
    expect(container.querySelectorAll(".place-row")).toHaveLength(2);
    await act(async () => container.querySelector<HTMLButtonElement>(".place-row")!.click());
    expect(String(vi.mocked(fetch).mock.calls.at(-1)![0])).toBe("/api/forest/forest/parking-lots/1");
    expect(container.textContent).toContain("실시간 잔여면·혼잡도는 제공하지 않습니다");
    expect(container.textContent).toContain("30분 / 0원");
    expect(container.textContent).toContain("미제공 / 미제공");
    expect(container.textContent).toContain("09:00 ~ 18:00");
    expect(container.textContent).toContain("2026-10-01");
    expect(container.querySelector('a[href="tel:0311234567"]')).not.toBeNull();
    expect(container.textContent).not.toContain("raw-노출금지");
  } finally { await done(); }
});

test("collection 미완과 오래된 마지막 완료본·실패를 빈 정상 결과로 숨기지 않는다", async () => {
  vi.mocked(fetch).mockResolvedValue(response(page([], { collection: {
    source: "datagokr_parking_lots", last_success_at: null, failed: false, stale: true, last_attempt_failed: true,
  } })));
  const { container, done } = await mountList();
  try {
    expect(container.textContent).toContain("완료된 주차장 기준정보가 아직 없습니다");
    expect(container.textContent).toContain("최근 수집 시도가 실패했습니다. 아직 완료된 저장 정보가 없습니다.");
    expect(container.textContent).not.toContain("마지막 완료된 저장 정보를 표시합니다");
    vi.mocked(fetch).mockResolvedValue(response(page([lot()], { collection: {
      source: "datagokr_parking_lots", last_success_at: "2026-01-01T00:00:00Z", failed: false, stale: true, last_attempt_failed: true,
    } })));
    await click(container, "첫 페이지 새로고침");
    expect(container.textContent).toContain("마지막 완료 수집이 오래된 기준정보");
    expect(container.textContent).toContain("최근 수집 시도가 실패해 마지막 완료된 저장 정보를 표시합니다");
    expect(container.textContent).not.toContain("아직 완료된 저장 정보가 없습니다");
    expect(container.querySelectorAll(".place-row")).toHaveLength(1);
  } finally { await done(); }
});

test("cursor 세대 변경 오류는 보존하고 첫 페이지 재조회로 회복한다", async () => {
  vi.mocked(fetch).mockResolvedValueOnce(response(page([lot()], { has_more: true, next_cursor: "old" })))
    .mockResolvedValueOnce(response({ detail: "주차장 기준정보가 갱신됐습니다. 첫 페이지부터 다시 조회해 주세요." }, 409))
    .mockResolvedValueOnce(response(page([lot(2)])));
  const { container, done } = await mountList();
  try {
    await click(container, "주차장 100곳 더 불러오기");
    expect(container.textContent).toContain("기준정보가 갱신됐습니다");
    expect(container.querySelectorAll(".place-row")).toHaveLength(1);
    await click(container, "첫 페이지부터 조회");
    const url = new URL(String(vi.mocked(fetch).mock.calls.at(-1)![0]), "http://test");
    expect(url.searchParams.has("cursor")).toBe(false);
    expect(container.querySelector(".place-row")?.textContent).toContain("저장주차장2");
    expect(container.textContent).not.toContain("기준정보가 갱신됐습니다");
  } finally { await done(); }
});

test("검색을 바꾸면 이전 cursor와 늦은 목록 응답을 섞지 않는다", async () => {
  let finish: (response: Response) => void = () => {};
  vi.mocked(fetch).mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }))
    .mockResolvedValueOnce(response(page([lot(2, { name: "새 검색 결과" })])));
  const { container, done } = await mountList();
  try {
    const input = container.querySelector<HTMLInputElement>('input[type="search"]')!;
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, "수지 & 중앙");
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
    await act(async () => container.querySelector("form")!.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true })));
    const url = new URL(String(vi.mocked(fetch).mock.calls.at(-1)![0]), "http://test");
    expect(url.searchParams.get("q")).toBe("수지 & 중앙");
    expect(url.searchParams.has("cursor")).toBe(false);
    await act(async () => finish(response(page([lot(1, { name: "늦은 이전 목록" })]))));
    expect(container.textContent).toContain("새 검색 결과");
    expect(container.textContent).not.toContain("늦은 이전 목록");
  } finally { await done(); }
});

test("상세 선택을 바꾸면 늦은 이전 응답을 적용하지 않고 오류 재시도를 제공한다", async () => {
  let finish: (response: Response) => void = () => {};
  vi.mocked(fetch).mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }))
    .mockResolvedValueOnce(response(lot(2, { is_current: false })))
    .mockRejectedValueOnce(new TypeError("Failed to fetch"))
    .mockResolvedValueOnce(response(lot(3)));
  const { container, root, done } = await mount(<PublicParkingDetails id={1} />);
  try {
    expect(container.textContent).toContain("확인 중");
    await act(async () => root.render(<PublicParkingDetails id={2} />));
    await act(async () => finish(response(lot(1, { notes: "늦은 이전 응답" }))));
    expect(container.textContent).not.toContain("늦은 이전 응답");
    expect(container.textContent).toContain("이전 저장 정보");
    await act(async () => root.render(<PublicParkingDetails id={3} />));
    expect(container.textContent).toContain("잠시 후 다시 조회");
    await click(container, "주차장 정보 다시 조회");
    expect(container.textContent).not.toContain("잠시 후 다시 조회");
    expect(container.textContent).toContain("관리번호 P3");
  } finally { await done(); }
});

test("검색어·선택이 없는 첫 지도는 목록 첫 페이지가 아니라 화면 범위의 주차장 지도를 쓴다", async () => {
  vi.mocked(fetch).mockImplementation(async () => response(page([lot(1)])));
  const { container, done } = await mount(<PublicParkingLots />);
  try {
    const map = container.querySelector('[aria-label="화면 범위 지도 모의"]');
    expect(map?.getAttribute("data-mode")).toBe("parking");
    expect(container.querySelector('[aria-label="지도 모의"]')).toBeNull();
    expect(container.querySelector('form[aria-label="일반 주차장 검색"]')).not.toBeNull();
    expect(container.textContent).toContain("화면 범위의 저장 주차장");
    expect(container.textContent).not.toContain("불러온 1곳");
    const mounts = mapMounts.count;
    await click(container, "목록");
    expect(mapMounts.count).toBe(mounts + 1);  // 두 지도는 선택·클러스터 상태를 공유하지 않게 새로 마운트한다.
    expect(container.querySelector('[aria-label="화면 범위 지도 모의"]')).toBeNull();
    expect(container.querySelector('[aria-label="일반 주차장 목록"]')?.textContent).toContain("저장주차장1");
  } finally { await done(); }
});

test("토요일 새벽에는 금요일 영업과 토요일 휴무, 원천의 부분 시간을 구분한다", async () => {
  vi.mocked(fetch).mockResolvedValue(response(lot(1, {
    operating_days: "평일+공휴일",
    opening_hours: {
      weekday_open: "20:00", weekday_close: "02:00", saturday_open: null, saturday_close: null,
      holiday_open: "10:00", holiday_close: null,
    },
    hours_summary: {
      as_of: "2026-12-11T16:00:00Z",
      today: { date: "2026-12-12", text: "휴무", status: "open", carry_until: "02:00" },
      week: [{ day: 5, label: "금요일", text: "20:00~익일 02:00" }, { day: 6, label: "토요일", text: "휴무" }],
    },
  })));
  const { container, done } = await mount(<PublicParkingDetails id={1} />);
  try {
    const hours = container.querySelector('[aria-label="저장주차장1 운영시간"]');
    expect(hours?.textContent).toContain("운영 중 · 전날 영업 02:00까지");
    expect(hours?.textContent).toContain("오늘 일정 휴무");
    expect(hours?.textContent).toContain("금요일20:00~익일 02:00");
    expect(hours?.textContent).toContain("토요일휴무");
    expect(hours?.textContent).toContain("10:00 ~ 종료 미제공");
  } finally { await done(); }
});

test.each([0, null])("연계 잔여면 %s의 만차와 미제공을 구분한다", async available => {
  vi.mocked(fetch).mockResolvedValue(response(lot(1, { enrichment: {
    source: "15099883", provider_id: "C1", capacity: 30, free_minutes: 0,
    entrance_latitude: null, entrance_longitude: null, available_spaces: available,
    availability_collected_at: available == null ? null : new Date().toISOString(),
  } })));
  const { container, done } = await mount(<PublicParkingDetails id={1} />);
  try {
    expect(container.textContent).toContain(available === 0 ? "만차 (0면)" : "잔여 주차면미제공");
    expect(container.textContent?.includes("잔여면 수집")).toBe(available === 0);
    expect(container.textContent).toContain("무료 시간0분");
  } finally { await done(); }
});

test("상세 잔여면이 만료된 뒤 같은 저장본을 다시 읽어도 만차로 표시하지 않는다", async () => {
  vi.useFakeTimers();
  const item = lot(1, { enrichment: {
    source: "15099883", provider_id: "C1", capacity: 30, free_minutes: 0,
    entrance_latitude: null, entrance_longitude: null, available_spaces: 0,
    availability_collected_at: new Date(Date.now() - 599000).toISOString(),
  } });
  vi.mocked(fetch).mockImplementation(async () => response(item));
  const { container, done } = await mount(<PublicParkingDetails id={1} />);
  try {
    expect(container.textContent).toContain("만차 (0면)");
    await act(async () => { vi.advanceTimersByTime(1000); });
    expect(container.textContent).toContain("잔여 주차면미제공");
    await act(async () => { window.dispatchEvent(new Event("focus")); });
    expect(fetch).toHaveBeenCalledTimes(2);
    expect(container.textContent).toContain("잔여 주차면미제공");
  } finally { await done(); vi.useRealTimers(); }
});

function detailOverlay(id = 1) {
  return <MapDetailOverlay aria-label="선택 장소 상세" header={<h2>주차장</h2>} collapsible onDismiss={vi.fn()}>
    <PublicParkingDetails id={id} onShowMap={vi.fn()} />
  </MapDetailOverlay>;
}

async function pendingDetail(initial: Response) {
  let reply!: (body: Response) => void;
  vi.mocked(fetch).mockResolvedValueOnce(initial)
    .mockImplementationOnce(() => new Promise<Response>(resolve => { reply = resolve; }));
  const mounted = await mount(detailOverlay());
  const section = mounted.container.querySelector<HTMLElement>('section[aria-label="주차장 상세"]')!;
  const outside = mounted.container.querySelector<HTMLButtonElement>("aside button")!;
  return { ...mounted, section, outside, finish: (body: Response) => act(async () => { reply(body); }) };
}

test.each(["전화", "지도"].flatMap(control =>
  ["갱신", "삭제", "오류", "선택 변경", "삭제 전 이동", "오류 전 이동"].map(outcome => ({ control, outcome }))
))("상세 갱신 중 $control 포커스: $outcome", async ({ control, outcome }) => {
  const item = lot(1, { enrichment: {
    source: "15099883", provider_id: "C1", capacity: 30, free_minutes: 0,
    entrance_latitude: null, entrance_longitude: null, available_spaces: 0,
    availability_collected_at: new Date().toISOString(),
  } });
  const { section, outside, root, done, finish } = await pendingDetail(response(item));
  try {
    const selector = control === "전화" ? "a[href^='tel:']" : "button";
    const target = section.querySelector<HTMLElement>(selector)!;
    target.focus();
    expect(document.activeElement).toBe(target);
    const changed = outcome === "선택 변경";
    if (changed) await act(async () => root.render(detailOverlay(2)));
    else await act(async () => { window.dispatchEvent(new Event("focus")); });
    expect(document.activeElement).toBe(changed ? section : target);
    expect(section.getAttribute("aria-busy")).toBe("true");
    expect(section.textContent).not.toContain("만차");
    const moved = outcome.endsWith("이동");
    const failed = outcome.startsWith("오류");
    const other = failed ? outside : section.querySelector<HTMLElement>(control === "전화" ? "button" : "a")!;
    if (moved) {
      other.focus();
      expect(document.activeElement).toBe(other);
    }
    const updated = { ...item, phone: "02-123-4567", enrichment: { ...item.enrichment, available_spaces: 4 } };
    const removed = control === "전화" ? { phone: null } : { latitude: null };
    const data = outcome.startsWith("삭제") ? { ...updated, ...removed } : updated;
    await finish(failed ? response({}, 503) : response(changed ? lot(2) : data));
    expect(document.activeElement).toBe(moved ? other : outcome === "갱신" ? target : section);
    expect(section.textContent).not.toContain("만차");
    if (failed) expect(section.textContent).toContain("주차장 정보 다시 조회");
    else if (changed) expect(section.textContent).toContain("관리번호 P2");
    else {
      expect(section.textContent).toContain("잔여 주차면4면");
      if (outcome === "갱신") expect(section.querySelector("a")?.getAttribute("href")).toBe("tel:021234567");
      else expect(section.querySelector(selector)).toBeNull();
    }
  } finally { await done(); }
});

test.each(["성공", "오류", "이동"])("주차장 상세 재조회 버튼 포커스: %s", async outcome => {
  const { section, outside, done, finish } = await pendingDetail(response({}, 503));
  try {
    const retry = section.querySelector("button")!;
    retry.focus();
    await act(async () => { retry.click(); });
    expect(document.activeElement).toBe(retry);
    expect(section.getAttribute("aria-busy")).toBe("true");
    expect(retry.getAttribute("aria-disabled")).toBe("true");
    await act(async () => { retry.click(); });
    expect(fetch).toHaveBeenCalledTimes(2);
    if (outcome === "이동") outside.focus();
    await finish(outcome === "오류" ? response({}, 503) : response(lot()));
    expect(document.activeElement).toBe(outcome === "이동" ? outside : outcome === "오류" ? retry : section);
    expect(section.textContent).toContain(outcome === "오류" ? "주차장 정보 다시 조회" : "관리번호 P1");
  } finally { await done(); }
});
