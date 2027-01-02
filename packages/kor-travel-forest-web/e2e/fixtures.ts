import { readFileSync } from "node:fs";
import path from "node:path";
import type { Page } from "@playwright/test";

import type { Course, Found, MapData, MapItem, PlaceDetail, SourceState, Trail } from "../lib/api";

export const FOREST = "11111111-1111-4111-8111-111111111111", CENTER = "22222222-2222-4222-8222-222222222222", GONE = "33333333-3333-4333-8333-333333333333";
export const FIRST = "aaaaaaaa-0000-4000-8000-000000000001", SECOND = "aaaaaaaa-0000-4000-8000-000000000002";
/** 백엔드가 모델과 맞는지 확인하는 예시 응답. 새 자료의 화면 시험은 이 값을 그대로 쓴다. */
const EXAMPLES = JSON.parse(readFileSync(path.resolve(__dirname, "../../../docs/design/2027-01-02-public-new-data-examples.json"), "utf8")) as Record<string, unknown>;
const example = <T>(name: string) => structuredClone(EXAMPLES[`GET /v1/public/${name}`]) as T;
export const PARK = example<PlaceDetail>("places/{국립공원}"), ROUTE = example<PlaceDetail>("places/{국립공원 탐방로}"), KIDS = example<PlaceDetail>("places/{주소로 찾은 유아숲}");
export const UNPLACED = example<PlaceDetail>("places/{위치를 모르는 명품숲}"), LODGE = example<PlaceDetail>("places/{자연휴양림}"), PEAK_TRAIL = example<Trail>("trails/{산}");
export const NEW_PLACES = example<MapData>("map").items;
const NEW_FOUND = example<{ items: Found[] }>("search").items, SOURCES = example<{ items: SourceState[] }>("sources").items;
/** 붙인 자료가 없는 장소의 빈 칸. */
export const PLAIN = { location_source: "source" as const, sections: [], controls: null, park: null, trails: [], lines: [] };
const source = { title: "자료", attribution: "산림청", reference_date: "2025-11-17", url: "https://example.test/" };
const forest: MapItem = { id: FOREST, kind: "forest", icon: "forest", name: "가평숲자연휴양림", longitude: 127.4, latitude: 37.8, caption: "경기도 가평군 1", cluster: null };
const center: MapItem = { id: CENTER, kind: "park", icon: "information", name: "정릉탐방안내소", longitude: 127.012, latitude: 37.616, caption: "", cluster: null };
const mountain: MapItem = { id: "북한산", kind: "trail", icon: "trail", name: "북한산", longitude: 126.99, latitude: 37.65, caption: "산길 2개, 1.7km~7.3km", cluster: null };
const pair: MapItem[] = ["석굴", "폭포"].map((name, index) => ({ id: `4444444${index}-4444-4444-8444-444444444444`, kind: "geosite", icon: "geosite", name, longitude: 128, latitude: 36, caption: "", cluster: 0 }));
export const PLACES = [forest, center, mountain, ...pair];

const course = (values: Partial<Course>): Course => ({
  id: FIRST, label: "4번 길", start_name: null, length_meters: 1677, ascent_meters: 0, descent_meters: 324, highest_meters: 324, lowest_meters: 20,
  profile: [324, 200, 20], is_loop: false, part_count: 1, lines: [[[126.98, 37.66], [126.99, 37.65]]], sections: [], ...values });
export const TRAIL: Trail = { id: "북한산", name: "북한산", longitude: 126.99, latitude: 37.65, source, facilities: [center], sections: [], park: null, courses: [course({}), course({
  id: SECOND, label: "30번 길", start_name: "정릉탐방안내소", length_meters: 7258, ascent_meters: 581, descent_meters: 580, highest_meters: 736, profile: [150, 736, 150], is_loop: true,
  part_count: 2, lines: [[[127.01, 37.615], [126.98, 37.64]], [[126.98, 37.641], [127.01, 37.616]]] })] };

export function detail(id: string): PlaceDetail | null {
  const base: PlaceDetail = { ...forest, label: "자연휴양림", address: "경기도 가평군 1", phone_number: "031-000-0000", homepage_url: "https://www.foresttrip.go.kr/", operating_status: null,
    facts: [{ label: "입장료", value: "무료" }], source, trail_id: null, retired_at: null, nearby_trails: [{ ...mountain, distance_meters: 7600 }],
    ...PLAIN };
  if (id === FOREST) return base;
  if (id === CENTER) return { ...base, ...center, label: "탐방지원센터", address: null, homepage_url: null, facts: [], nearby_trails: [], source: { ...source, reference_date: "2014-12-19" } };
  if (id === GONE) return { ...base, id, name: "사라진 휴양림", retired_at: "2026-12-01T00:00:00Z", facts: [], nearby_trails: [] };
  if (id === SECOND) return { ...base, ...mountain, id, label: "산길", trail_id: "북한산" };
  return [PARK, ROUTE, KIDS, UNPLACED, LODGE].find(place => place.id === id) ?? null;
}

/** 서버처럼 종류로 거르고, 한자리에 있는 두 곳은 묶는다. */
export async function mock(page: Page, change: (data: MapData, url: URL) => MapData = data => data) {
  const asked: URL[] = [];
  await page.route("**/map-auth/forest/session", route => route.fulfill({ json: { authenticated: true, remember_me: true } }));
  const headers = { "access-control-allow-origin": "*" };
  await page.route("https://api.vworld.kr/**", route => route.fulfill({ status: 200, contentType: "image/png", headers,
    body: Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGN4+e4LAAWPAsxuc85WAAAAAElFTkSuQmCC", "base64") }));
  await page.route("**/v1/public/**", route => {
    const url = new URL(route.request().url()), [name, id] = decodeURIComponent(url.pathname).split("/v1/public/")[1].split("/");
    asked.push(url);
    if (name === "map") {
      const items = PLACES.filter(place => url.searchParams.getAll("kinds").includes(place.kind));
      const counts: MapData["counts"] = {};
      for (const { kind } of items) counts[kind] = (counts[kind] ?? 0) + 1;
      const clusters = items.some(place => place.cluster === 0) ? [{ longitude: 128, latitude: 36, count: 2, same_spot: true }] : [];
      return route.fulfill({ json: change({ counts, truncated: false, items, clusters, hidden: [] }, url) });
    }
    if (name === "search") return route.fulfill({ json: { items: [...PLACES, ...NEW_FOUND].filter(place => `${place.name} ${place.caption}`.includes(url.searchParams.get("q")!)), truncated: false } });
    if (name === "sources") return route.fulfill({ json: { items: [{ ...source, kinds: ["forest"], group: "산림청", collected_at: "2026-12-01T00:00:00Z" }, ...SOURCES] } });
    const body = name === "trails" ? [TRAIL, PEAK_TRAIL].find(trail => trail.id === id) ?? null : detail(id);
    return body ? route.fulfill({ json: body }) : route.fulfill({ status: 404, json: {} });
  });
  return asked;
}
