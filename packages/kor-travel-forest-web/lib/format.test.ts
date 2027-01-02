import { describe, expect, it } from "vitest";

import type { Control, Course, Hidden, Trail } from "./api";
import { attachedSourceText, bookingName, climb, controlText, controlYears, countText, courseLine, courseSubtitle, courseTitle, courseWarning, directionsUrl, hiddenText, oldSourceNote, profilePath, scaleOf, sortCourses, sortsOf, sourceText } from "./format";
import { queryOf, viewsFromQuery } from "./views";

const course = (values: Partial<Course> = {}): Course => ({
  id: "1", label: "12번 길", start_name: null, length_meters: 5000, ascent_meters: 400, descent_meters: 380, highest_meters: 736, lowest_meters: 100,
  profile: [100, 700, 120], is_loop: false, part_count: 1, lines: [[[127, 37], [127.1, 37.1]]], sections: [], ...values });
const source = { title: "숲길 코스", attribution: "한국등산·트레킹지원센터", reference_date: null, url: "https://example.test" };
const trail = (courses: Course[], facilities: Trail["facilities"] = []): Trail => ({ id: "북한산", name: "북한산", longitude: 127, latitude: 37, source, courses, facilities, sections: [], park: null });

describe("산길 이름", () => {
  it("출발지가 있으면 출발지를, 없으면 산 이름과 번호를 적는다", () => {
    const started = course({ start_name: "정릉탐방안내소", is_loop: true });
    const mountain = trail([started]);
    expect(courseTitle(mountain, started)).toBe("정릉탐방안내소 출발");
    expect(courseSubtitle(mountain, started)).toBe("북한산 12번 길");
    expect(courseLine(started)).toBe("12번 길, 5.0km, 오르막\u00a0400m, 원점\u00a0회귀");
    expect(courseTitle(mountain, course())).toBe("북한산 12번 길");
    expect(courseTitle(mountain, course({ label: "먼멧재길" }))).toBe("먼멧재길");
  });
  it("내리막이 훨씬 큰 길은 내리막도, 고도가 없으면 아무것도 적지 않는다", () => {
    expect(climb(course({ ascent_meters: 3, descent_meters: 324 }))).toEqual([["내리막", "324m"]]);
    expect(courseLine(course({ ascent_meters: 86, descent_meters: 1740 }))).toContain("오르막\u00a086m, 내리막\u00a01,740m");
    expect(climb(course({ ascent_meters: 200, descent_meters: 400 }))).toEqual([["오르막", "200m"]]);
    expect(climb(course({ ascent_meters: null }))).toEqual([]);
  });
});

describe("산길 순서", () => {
  const list = [course({ id: "a", length_meters: 9000, ascent_meters: 10 }), course({ id: "b", length_meters: 3000 }), course({ id: "c", length_meters: 7000, start_name: "안내소" })];
  it("출발지가 있는 길을 앞에 두고 짧은 순서로 놓는다", () => {
    const ids = (sort: "start" | "short" | "easy") => sortCourses(trail(list), sort).map(item => item.id).join("");
    expect([ids("start"), ids("short"), ids("easy")]).toEqual(["cba", "bca", "abc"]);
  });
  it("출발지를 모르는 둘레길은 코스 순서를 지킨다", () => {
    const loop = trail(list.map(item => ({ ...item, start_name: null })));
    expect(sortsOf(loop)[0].name).toBe("코스 순서");
    expect(sortCourses(loop, "start").map(item => item.id).join("")).toBe("abc");
  });
});

it("단면은 같은 눈금으로 그리고 유난히 긴 길에서 자른다", () => {
  const list = [course({ length_meters: 4000 }), course({ length_meters: 5000 }), course({ length_meters: 50_000 })];
  const scale = scaleOf(list);
  expect(scale).toEqual({ low: 100, high: 700, length: 5000 });
  expect(profilePath(list[0], 100, 44, scale)?.line).toBe("M0.0,42.0L40.0,4.0L80.0,40.7");
  expect(profilePath(list[2], 100, 44, scale)?.line).toMatch(/L100\.0,/);
  expect(profilePath(course({ profile: null }), 100, 44, scale)).toBeNull();
});

it("안내 문구", () => {
  const facility = { id: "f", kind: "park" as const, icon: "information", name: "안내소", longitude: 127, latitude: 37, caption: "" };
  expect(courseWarning(trail([], [facility]), course({ part_count: 2 }))).toBe("원본 기록이 2조각으로 끊겨 있습니다. 실제 통제 구간과 다를 수 있습니다. 출발 전에 국립공원 공지를 확인하세요.");
  expect(courseWarning(trail([]), course())).toBe("실제 통제 구간과 다를 수 있습니다. 출발 전에 통제 안내를 확인하세요.");
  const old = { ...source, reference_date: "2014-12-19" };
  expect(oldSourceNote(old, new Date("2026-12-23"))).toBe("2014년 자료입니다. 지금과 다를 수 있습니다.");
  expect(oldSourceNote({ ...source, reference_date: "2022-01-12" }, new Date("2026-12-23"))).toBe("2022년 자료입니다. 지금과 다를 수 있습니다.");
  expect(oldSourceNote({ ...source, reference_date: "2026-11-10" }, new Date("2026-12-23"))).toBeNull();
  expect(sourceText(old)).toBe("출처 한국등산·트레킹지원센터, 2014년 12월 19일 기준");
  expect(countText({ park: 2, trail: 1000 })).toBe("산길 1,000, 국립공원 2");
});

it("더 확대해야 나오는 종류", () => {
  const hidden: Hidden[] = [{ kind: "trail", label: "봉우리", min_zoom: 11 }, { kind: "geosite", label: "조망점", min_zoom: 11 }, { kind: "restroom", label: "화장실", min_zoom: 11 }];
  const map = { counts: { trail: 3, geosite: 2 }, truncated: false, items: [], clusters: [], hidden };
  expect(hiddenText(map)).toBe("봉우리, 조망점, 화장실은 더 확대하면 나옵니다.");
  expect(hiddenText({ ...map, hidden: hidden.slice(0, 1) })).toBe("봉우리는 더 확대하면 나옵니다.");
  expect(hiddenText({ ...map, truncated: true })).toBe("화장실은 더 확대하면 나옵니다.");
  expect(hiddenText({ ...map, hidden: [] })).toBeNull();
});

it("붙인 자료의 문구", () => {
  const past = (line: string): Control => ({ timing: "past", name: "가 ~ 나", line, trail_unknown: false });
  expect(controlYears([past("2025년, 7월 (3일), 호우"), past("낙석, 2023-11-15 ~ 2023-12-01"), past("기간은 별도 안내")])).toBe("2023년~2025년");
  expect(controlYears([past("2025년, 7월")])).toBe("2025년");
  expect(controlYears([past("기간은 별도 안내")])).toBeUndefined();
  expect(controlText(7, "4.2km")).toBe("4.2km, 통제 공지와 이력 7건");
  expect(controlText(0, "4.2km")).toBe("4.2km");
  expect(controlText(null, "")).toBe("");
  expect(attachedSourceText({ ...source, reference_date: "2026-05-31", collected_at: "2027-01-02T03:10:00Z" })).toBe("한국등산·트레킹지원센터, 2026년 5월 31일 기준, 2027년 1월 2일 받음");
  expect(attachedSourceText({ ...source, collected_at: null })).toBe("한국등산·트레킹지원센터");
});

it("밖으로 나가는 링크", () => {
  expect(directionsUrl("사찰, 숲길", 37.5, 127.1)).toBe("https://map.kakao.com/link/to/%EC%82%AC%EC%B0%B0%20%20%EC%88%B2%EA%B8%B8,37.5,127.1");
  expect(bookingName("https://www.foresttrip.go.kr/indvz")).toBe("숲나들e에서 예약");
  expect(bookingName("https://foresttrip.go.kr.evil.test/")).toBe("홈페이지");
  expect(bookingName("https://a.kr:99999/")).toBe("홈페이지"); // 읽을 수 없는 주소로 화면이 깨지지 않는다.
});

it("주소로 같은 화면을 다시 연다", () => {
  for (const query of ["?place=11111111-1111-1111-1111-111111111111", "?trail=%EB%B6%81%ED%95%9C%EC%82%B0", "?trail=%EB%B6%81%ED%95%9C%EC%82%B0&course=1", ""])
    expect(queryOf(viewsFromQuery(query).at(-1))).toBe(query);
  expect(viewsFromQuery("?trail=a&course=1")).toHaveLength(2);
  expect(queryOf({ type: "sources" })).toBe("");
});
