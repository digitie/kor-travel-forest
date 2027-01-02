import type { MapItem } from "./api";
import { viewKey, type View } from "./views";

/** 지도의 가운데와 확대. */
export type Spot = { center: [number, number]; zoom: number };
/** 더 풀리지 않는 묶음에서 이름을 고르는 창. `opener`는 닫을 때 초점을 돌려줄 표식이다. */
export type Picker = { center: [number, number]; items: MapItem[]; opener: HTMLElement };
/** 닫을 때 지도를 둘 곳. `stay`는 그대로, `aim`은 다시 보이는 상세에 맞춘다(주소로 바로 열어 앞 자리가 없을 때). */
type Back = Spot | "stay" | "aim";
/** 연 순서대로 쌓은 한 단계. 상세도 고르기 창도 아니면 앱이 지도를 옮긴 자리다. */
export type Step = { id: number; back: Back; view?: View; picker?: Picker };
/** 지도에 하는 마지막 부탁. `spot`은 그 자리로 되돌리고, `center`가 없으면 지금 연 곳으로 옮긴다. */
export type Ask = { turn: number; minZoom: number; center?: [number, number]; spot?: Spot };
/** `search`는 검색을 시작할 때의 마지막 단계다. 그 앞의 상세는 검색을 닫으면 다시 보인다. */
export type Steps = { list: Step[]; last: number; search: number | null; ask: Ask };

export const start: Steps = { list: [], last: 0, search: null, ask: { turn: 0, minZoom: 12 } };

const isSpot = (back: Back | null | undefined): back is Spot => typeof back === "object" && back !== null;
const asking = ({ ask }: Steps, next: Omit<Ask, "turn" | "minZoom"> & { minZoom?: number }): Ask => ({ minZoom: 0, ...next, turn: ask.turn + 1 });
const add = (state: Steps, list: Step[], step: Omit<Step, "id">): Steps => ({ ...state, list: [...list, { ...step, id: state.last + 1 }], last: state.last + 1 });

/** 거의 같은 자리인가. 같은 자리를 남기면 뒤로 가도 화면이 그대로다. */
export function near(a: Spot, b: Spot): boolean {
  const pixels = 512 * 2 ** a.zoom / 360;
  return Math.abs(a.zoom - b.zoom) < .01 && Math.max(Math.abs(a.center[0] - b.center[0]), Math.abs(a.center[1] - b.center[1])) * pixels < 2;
}

const lastIndex = (list: readonly Step[], test: (step: Step, index: number) => unknown) => list.reduce((found, step, index) => test(step, index) ? index : found, -1);
export const topView = (list: readonly Step[]): Step | undefined => list[lastIndex(list, step => step.view)];

/** 지금 보이는 고르기 창. 그 위에 상세를 열거나 검색하면 감췄다가 닫으면 다시 보인다. */
export function openPicker({ list, search }: Pick<Steps, "list" | "search">) {
  const at = lastIndex(list, step => step.picker);
  return at >= 0 && (search === null || list[at].id > search) && !list.slice(at).some(step => step.view) ? list[at] : undefined;
}

/** 검색을 시작한 뒤의 첫 단계. 검색하지 않으면 처음이다. */
function searchBase({ list, search }: Steps) {
  if (search === null) return 0;
  const at = list.findIndex(step => step.id > search);
  return at < 0 ? list.length : at;
}

/** 겹쳐 연 상세의 시작. 검색 결과나 고르기 창에서 열었으면 그 앞의 것은 남긴다. */
function layerBase(state: Steps) {
  const picker = lastIndex(state.list, step => step.picker);
  return Math.max(searchBase(state), picker >= 0 && !openPicker(state) ? picker + 1 : 0);
}
export const isDeep = (state: Steps) => state.list.slice(layerBase(state)).filter(step => step.view).length > 1;

/** `from`부터의 고르기 창을 걷는다. 앱이 옮긴 자리는 남긴다. 창이 지도를 옮겼으면 그것도 옮긴 자리다. */
const withoutPickers = (list: readonly Step[], from: number) =>
  list.flatMap((step, index) => index < from || !step.picker ? [step] : isSpot(step.back) ? [{ id: step.id, back: step.back }] : []);

/** 보던 산이나 산길의 바로 위. 지도에서 연 장소는 여기에 하나만 둔다. 산을 보지 않으면 맨 아래다. */
function placeBase(state: Steps) {
  const base = searchBase(state);
  return Math.max(base, 1 + lastIndex(state.list, ({ view }, index) => index >= base && (view?.type === "trail" || view?.type === "course")));
}

/** 상세를 연다. `from`부터 보던 상세가 있으면 바꾸고, `over`이면 그 위에 겹친다. 바꾼 상세는 하나로 보아 처음 열기 전 자리로 닫힌다. */
export function openView(state: Steps, view: View, now: Spot | null, { minZoom = 0, over = false, from = searchBase(state) } = {}): Steps {
  const picker = openPicker(state), base = over ? picker ? state.list.indexOf(picker) : state.list.length : from;
  const found = state.list.findIndex((step, index) => index >= base && step.view), at = found < 0 ? state.list.length : found;
  const back = state.list.slice(at).map(step => step.back).find(isSpot) ?? now ?? "aim";
  return { ...add(state, withoutPickers(state.list.slice(0, at), base), { view, back }), ask: asking(state, { minZoom }) };
}

/** 지도 표식을 눌렀다. 산이나 산길을 보는 중이면 그 위의 장소만 바꾸고, 뒤로 가면 산으로 돌아온다. */
export const openMarker = (state: Steps, view: View, now: Spot | null) => openView(state, view, now, { from: placeBase(state) });

/** 고르기 창에서 골랐다. 창을 아래에 남긴다. 다른 장소를 보다가 연 창이면 표식을 누른 것처럼 그 장소를 바꾼다. */
export function openPicked(state: Steps, view: View, now: Spot | null): Steps {
  if (state.list.slice(placeBase(state)).some(step => step.view)) return openMarker(state, view, now);
  return { ...add(state, state.list, { view, back: now ?? "aim" }), ask: asking(state, {}) };
}

/** 상세 안의 줄에서 다른 상세를 연다. 겹친 상세 가운데 이미 있는 곳이면 새로 쌓지 않고 그 위를 거둬 돌아간다. 국립공원과 탐방로가 서로를 가리키기 때문이다. */
export function openLinked(state: Steps, view: View, now: Spot | null): Steps {
  const found = lastIndex(state.list, (step, index) => index >= layerBase(state) && step.view && viewKey(step.view) === viewKey(view));
  if (found < 0) return openView(state, view, now, { over: true });
  const above = state.list.slice(found + 1), opened = above.find(step => step.view);
  return opened ? close(state, opened.id) : state;
}

/** 자료 출처. 지도를 옮기지 않지만, 연 뒤에 옮긴 지도는 다른 상세처럼 닫을 때 되돌린다. */
export const openSources = (state: Steps, now: Spot | null): Steps =>
  topView(state.list)?.view?.type === "sources" ? state : add(state, state.list, { view: { type: "sources" }, back: now ?? "stay" });

/** 산에서는 산길을 위에 열고, 산길에서는 다른 길로 바꾼다. */
export function openCourse(state: Steps, id: string, now: Spot | null): Steps {
  const top = topView(state.list);
  if (top?.view?.type === "trail") return openView(state, { type: "course", id, trail: top.view.id }, now, { over: true });
  if (top?.view?.type !== "course") return state;
  return { ...state, list: [...state.list.slice(0, state.list.indexOf(top)), { ...top, view: { ...top.view, id } }], ask: asking(state, {}) };
}

/** 산길 코스의 장소 번호로 열었으면 그 산과 코스 화면으로 바꾼다. */
export function toCourse(state: Steps, trail: string): Steps {
  const top = topView(state.list);
  if (top?.view?.type !== "place") return state;
  const before = state.list.slice(0, state.list.indexOf(top));
  return { ...add(state, [...before, { ...top, view: { type: "trail", id: trail } }], { view: { type: "course", id: top.view.id, trail }, back: "aim" }), ask: asking(state, {}) };
}

/** 내 위치와 묶음 확대. 자리가 바뀔 때만 앞의 자리를 남긴다. */
export function moveTo(state: Steps, center: [number, number], minZoom: number, now: Spot | null, to: Spot | null): Steps {
  const next = now && to && !near(now, to) ? add(state, state.list, { back: now }) : state;
  return { ...next, ask: asking(state, { center, minZoom }) };
}

/** 새 창으로 바꿀 고르기 창. 보이는 창이거나, 검색이 덮은 같은 묶음의 창이다. 둘을 남기면 뒤로 가도 같은 창이 보인다. */
function replacedPicker(state: Steps, { center }: Picker) {
  const covered = openPicker({ list: state.list, search: null });
  return openPicker(state) ?? (covered?.picker?.center.every((value, index) => value === center[index]) ? covered : undefined);
}

/** 겹친 장소 고르기 창을 연다. `move`이면 창이 상세 카드에 가리지 않게 지도도 옮긴다. */
export function pickFrom(state: Steps, picker: Picker, now: Spot | null, move: boolean): Steps {
  const shown = replacedPicker(state, picker), last = state.list.at(-1), again = shown && shown === last;
  const list = again ? state.list.slice(0, -1) : withoutPickers(state.list, shown ? state.list.indexOf(shown) : state.list.length);
  const kept = again && isSpot(shown.back) ? shown.back : null;
  if (move) return { ...add(state, list, { picker, back: kept ?? now ?? "aim" }), ask: asking(state, { center: picker.center, minZoom: 0 }) };
  return add(state, list, { picker, back: kept ?? "stay" });
}

/** 단계를 거두고 지도를 되돌리는 한 곳. 상세를 연 뒤 손으로 옮겼어도 열기 직전으로 간다. */
function undo(state: Steps, list: Step[], back: Back): Steps {
  if (back === "stay") return { ...state, list };
  return { ...state, list, ask: asking(state, isSpot(back) ? { spot: back } : {}) };
}

/** 한 단계를 닫는다. 지도를 되돌리면 그 뒤에 남긴 자리도 함께 거둔다. */
export function close(state: Steps, id: number | undefined): Steps {
  const at = state.list.findIndex(step => step.id === id);
  if (at < 0) return state;
  const { back } = state.list[at];
  return undo(state, back === "stay" ? state.list.filter(step => step.id !== id) : state.list.slice(0, at), back);
}

/** 검색 결과에서 연 상세를 모두 닫는다. */
function closeViews(state: Steps): Steps {
  const base = layerBase(state), opened = (step: Step, index: number) => index >= base && Boolean(step.view || step.picker);
  const at = state.list.findIndex((step, index) => opened(step, index) && isSpot(step.back));
  const kept = at < 0 ? state.list : state.list.slice(0, at);
  return undo(state, kept.filter((step, index) => !opened(step, index)), at < 0 ? "stay" : state.list[at].back);
}

/** 검색어를 적었다. 처음이면 보던 상세를 덮어 두고, 결과에서 상세를 연 뒤 말을 고쳤으면 그 상세만 닫는다. */
export const search = (state: Steps): Steps => state.search === null ? { ...state, search: state.last } : closeViews(state);
export const endSearch = (state: Steps): Steps => state.search === null ? state : { ...state, search: null };

/** 주소로 받은 상세. 앞 자리가 없다. */
export const fromAddress = (views: readonly View[]): Steps =>
  views.reduce<Steps>((state, view) => add(state, state.list, { view, back: "aim" }), start);
