import { describe, expect, it } from "vitest";
import * as steps from "./steps";
import type { View } from "./views";

const at = (longitude: number, zoom = 8): steps.Spot => ({ center: [longitude, 36], zoom });
const place = (id: string): View => ({ type: "place", id }), trail = (id: string): View => ({ type: "trail", id });
const picker: steps.Picker = { center: [128, 36], items: [], opener: {} as HTMLElement };
const shown = (state: steps.Steps) => state.list.map(({ view, picker: open }) => view ? view.type === "sources" ? "출처" : view.id : open ? "고르기" : "자리");
const back = (state: steps.Steps) => steps.close(state, state.list.at(-1)?.id);

describe("앱이 옮긴 지도의 앞 자리", () => {
  it("한 단계씩 되돌리고, 자리가 바뀌지 않으면 남기지 않는다", () => {
    const first = steps.moveTo(steps.start, [128, 36], 11, at(127), at(128, 11));
    const second = steps.moveTo(first, [129, 36], 14, at(128, 11), at(129, 14));
    expect(shown(second)).toEqual(["자리", "자리"]);
    expect(back(second).ask.spot).toEqual(at(128, 11));
    expect(back(back(second)).ask.spot).toEqual(at(127));
    const same = steps.moveTo(first, [128, 36], 11, at(128, 11), at(128, 11));
    expect(shown(same)).toEqual(["자리"]);
    expect(same.ask.turn).toBe(first.ask.turn + 1);
  });
  it("지도가 아직 없으면 남기지 않는다", () => expect(shown(steps.moveTo(steps.start, [128, 36], 11, null, null))).toEqual([]));
});

describe("상세", () => {
  const opened = steps.openView(steps.start, place("가"), at(127));
  it("바꿔 열면 하나로 남고 처음 열기 전 자리로 돌아간다", () => {
    const moved = steps.moveTo(opened, [129, 36], 12, at(128), at(129, 12));
    const next = steps.openView(moved, place("나"), at(129, 12));
    expect(shown(next)).toEqual(["나"]);
    expect(back(next)).toMatchObject({ list: [], ask: { spot: at(127) } });
  });
  it("겹쳐 연 상세는 하나씩 닫고 저마다 열기 전 자리로 돌아간다", () => {
    const deep = steps.openCourse(steps.openView(opened, trail("산"), at(128), { over: true }), "길", at(129));
    expect(shown(deep)).toEqual(["가", "산", "길"]);
    expect(steps.isDeep(deep)).toBe(true);
    expect(back(deep).ask.spot).toEqual(at(129));
    expect(shown(back(deep))).toEqual(["가", "산"]);
    expect(back(back(back(deep)))).toMatchObject({ list: [], ask: { spot: at(127) } });
  });
  it("국립공원과 탐방로를 오가도 상세가 쌓이지 않고, 열기 전 지도로 돌아간다", () => {
    const park = steps.openLinked(steps.openView(steps.start, trail("산"), at(127)), place("공원"), at(128));
    const route = steps.openLinked(park, place("탐방로"), at(129));
    expect(shown(route)).toEqual(["산", "공원", "탐방로"]);
    const again = steps.openLinked(steps.moveTo(route, [130, 36], 12, at(130), at(130, 12)), place("공원"), at(130, 12));
    expect(shown(again)).toEqual(["산", "공원"]);
    expect(again.ask.spot).toEqual(at(129));
    expect(again.list[1].id).toBe(park.list[1].id);
    expect(back(again).ask.spot).toEqual(at(128));
    expect(steps.openLinked(again, place("공원"), at(129))).toBe(again);
  });
  it("검색이 덮은 상세와 같은 곳은 검색 결과 위에 새로 연다", () => {
    const searching = steps.openView(steps.search(steps.openView(steps.start, place("공원"), at(127))), place("탐방로"), at(127));
    expect(shown(steps.openLinked(searching, place("공원"), at(128)))).toEqual(["공원", "탐방로", "공원"]);
  });
  it("다른 길로 바꿔도 산에서 연 자리를 지킨다", () => {
    const course = steps.openCourse(steps.openView(steps.start, trail("산"), at(127)), "하나", at(128));
    const other = steps.openCourse(course, "둘", at(129));
    expect(shown(other)).toEqual(["산", "둘"]);
    expect(other.list[1].id).toBe(course.list[1].id);
    expect(back(other).ask.spot).toEqual(at(128));
  });
  it("산과 산길 위에는 장소를 하나만 두고, 첫 장소를 누르기 전 자리로 돌아간다", () => {
    const mountain = steps.openView(steps.start, trail("산"), at(127)), course = steps.openCourse(mountain, "길", at(128));
    for (const [base, names] of [[mountain, ["산"]], [course, ["산", "길"]]] as const) {
      let state = steps.openMarker(base, place("가"), at(129));
      state = steps.moveTo(state, [130, 36], 12, at(130), at(130, 12));
      state = steps.openMarker(state, place("나"), at(130, 12));
      state = steps.openPicked(steps.pickFrom(state, picker, at(131), false), place("다"), at(131));
      expect(shown(state)).toEqual([...names, "다"]);
      expect(shown(back(state))).toEqual(names);
      expect(back(state).ask.spot).toEqual(at(129));
    }
    const picked = steps.openPicked(steps.pickFrom(mountain, picker, at(128), false), place("가"), at(128));
    expect(shown(picked)).toEqual(["산", "고르기", "가"]);
    expect(shown(steps.openMarker(picked, place("나"), at(129)))).toEqual(["산", "나"]);
  });
  it("자료 출처도 하나만 겹치고, 닫으면 그 뒤에 옮긴 자리를 함께 버린다", () => {
    const sources = steps.openSources(opened, at(128));
    expect(steps.openSources(sources, at(129))).toBe(sources);
    const moved = steps.moveTo(sources, [130, 36], 12, at(129), at(130, 12));
    expect(shown(moved)).toEqual(["가", "출처", "자리"]);
    const closed = steps.close(moved, steps.topView(moved.list)?.id);
    expect(shown(closed)).toEqual(["가"]);
    expect(closed.ask.spot).toEqual(at(128));
  });
  it("주소로 열면 앞 자리가 없어 다시 보이는 산에 맞춘다", () => {
    const linked = steps.fromAddress([trail("산"), { type: "course", id: "길", trail: "산" }]);
    expect(back(linked).ask.spot).toBeUndefined();
    expect(back(linked).ask.turn).toBe(linked.ask.turn + 1);
    const saved = steps.toCourse(steps.fromAddress([place("길")]), "산");
    expect(shown(saved)).toEqual(["산", "길"]);
    expect(steps.toCourse(saved, "산")).toBe(saved);
  });
});

describe("고르기 창", () => {
  const open = steps.pickFrom(steps.start, picker, at(127), false);
  it("고른 상세를 닫으면 창으로 돌아온다", () => {
    const picked = steps.openPicked(open, place("석굴"), at(127));
    expect(steps.openPicker(picked)).toBeUndefined();
    expect(steps.openPicker(back(picked))).toBe(open.list[0]);
    expect(steps.isDeep(picked)).toBe(false);
  });
  it("장소를 보다가 연 창에서 고르면 장소를 바꾸고 한 번에 닫는다", () => {
    let state = steps.openView(steps.start, place("가"), at(126));
    for (const name of ["나", "다"]) {
      state = steps.openPicked(steps.pickFrom(state, picker, at(127), true), place(name), at(128));
      expect(shown(state)).toEqual([name]);
    }
    expect(back(state)).toMatchObject({ list: [], ask: { spot: at(126) } });
  });
  it("검색하면 감췄다가 검색을 닫으면 다시 보인다", () => {
    const found = steps.openView(steps.search(open), place("가"), at(128));
    expect(shown(found)).toEqual(["고르기", "가"]);
    for (const state of [steps.search(open), found, back(found)]) expect(steps.openPicker(state)).toBeUndefined();
    expect(steps.openPicker(steps.endSearch(back(found)))).toBe(open.list[0]);
  });
  it("검색이 덮은 창과 같은 묶음을 다시 누르면 쌓지 않고 다시 보인다", () => {
    const again = steps.pickFrom(steps.search(open), { ...picker }, at(127), false);
    expect(shown(again)).toEqual(["고르기"]);
    expect(steps.openPicker(again)).toBe(again.list[0]);
    expect(shown(back(steps.endSearch(again)))).toEqual([]);
    const moved = steps.moveTo(steps.search(open), [129, 36], 11, at(127), at(129, 11));
    expect(shown(steps.pickFrom(moved, picker, at(129, 11), false))).toEqual(["자리", "고르기"]);
    const other = steps.pickFrom(steps.search(open), { ...picker, center: [129, 36] }, at(127), false);
    expect(shown(other)).toEqual(["고르기", "고르기"]);
  });
  it("다시 열거나 다른 곳을 열어도 그사이 옮긴 자리는 남긴다", () => {
    const moved = steps.moveTo(open, [129, 36], 11, at(127), at(129, 11));
    const again = steps.pickFrom(moved, picker, at(129, 11), false);
    expect(shown(again)).toEqual(["자리", "고르기"]);
    expect(back(again).ask).toBe(moved.ask);
    expect(back(back(again)).ask.spot).toEqual(at(127));
    const view = steps.openMarker(moved, place("가"), at(129, 11));
    expect(shown(view)).toEqual(["자리", "가"]);
    expect(back(view).ask.spot).toEqual(at(129, 11));
  });
  it("다른 곳을 열면 닫히고, 지도를 옮기며 열었으면 되돌린다", () => {
    expect(shown(steps.openMarker(open, place("가"), at(127)))).toEqual(["가"]);
    const beside = steps.pickFrom(steps.openView(steps.start, place("가"), at(126)), picker, at(127), true);
    expect(shown(back(beside))).toEqual(["가"]);
    expect(back(beside).ask.spot).toEqual(at(127));
    expect(shown(steps.openMarker(steps.pickFrom(steps.openView(steps.start, trail("산"), at(126)), picker, at(127), false), place("시설"), at(127)))).toEqual(["산", "시설"]);
  });
});

describe("검색", () => {
  const under = steps.search(steps.openView(steps.start, trail("산"), at(127)));
  it("보던 상세를 남기고, 결과에서 연 상세만 바꾸거나 닫는다", () => {
    const first = steps.openView(under, place("가"), at(128)), second = steps.openView(first, place("나"), at(129));
    expect(shown(second)).toEqual(["산", "나"]);
    expect(steps.isDeep(second)).toBe(false);
    for (const closed of [back(second), steps.search(second)]) {
      expect(shown(closed)).toEqual(["산"]);
      expect(closed.ask.spot).toEqual(at(128));
    }
    expect(steps.endSearch(under).search).toBeNull();
  });
});
