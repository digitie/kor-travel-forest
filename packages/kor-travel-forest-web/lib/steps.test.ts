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
  it("겹쳐 연 상세는 하나씩, X는 모두 닫고 처음 자리로 돌아간다", () => {
    const deep = steps.openCourse(steps.openView(opened, trail("산"), at(128), { over: true }), "길", at(129));
    expect(shown(deep)).toEqual(["가", "산", "길"]);
    expect(steps.isDeep(deep)).toBe(true);
    expect(back(deep).ask.spot).toEqual(at(129));
    expect(shown(back(deep))).toEqual(["가", "산"]);
    expect(steps.closeViews(deep)).toMatchObject({ list: [], ask: { spot: at(127) } });
  });
  it("다른 길로 바꿔도 산에서 연 자리를 지킨다", () => {
    const course = steps.openCourse(steps.openView(steps.start, trail("산"), at(127)), "하나", at(128));
    const other = steps.openCourse(course, "둘", at(129));
    expect(shown(other)).toEqual(["산", "둘"]);
    expect(other.list[1].id).toBe(course.list[1].id);
    expect(back(other).ask.spot).toEqual(at(128));
  });
  it("자료 출처는 지도를 옮기지 않고, 그 뒤에 옮긴 자리도 남긴다", () => {
    const sources = steps.openSources(opened);
    expect(steps.openSources(sources)).toBe(sources);
    expect(back(sources).ask).toBe(opened.ask);
    const moved = steps.moveTo(steps.openSources(steps.start), [129, 36], 12, at(127), at(129, 12));
    expect(shown(steps.close(moved, moved.list[0].id))).toEqual(["자리"]);
    expect(shown(steps.closeViews(moved))).toEqual(["자리"]);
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
    expect(steps.openPicker(picked.list)).toBeUndefined();
    for (const closed of [back(picked), steps.closeViews(picked)]) expect(steps.openPicker(closed.list)).toBe(open.list[0]);
    expect(steps.isDeep(picked)).toBe(false);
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
    for (const closed of [back(second), steps.closeViews(second), steps.search(second)]) {
      expect(shown(closed)).toEqual(["산"]);
      expect(closed.ask.spot).toEqual(at(128));
    }
    expect(steps.endSearch(under).search).toBeNull();
  });
});
