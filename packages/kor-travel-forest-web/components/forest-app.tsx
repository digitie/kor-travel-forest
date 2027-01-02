"use client";

import dynamic from "next/dynamic";
import { useCallback, useEffect, useEffectEvent, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { LoaderCircleIcon, LocateFixedIcon, LogOutIcon, TreesIcon, Undo2Icon } from "lucide-react";
import { Toast } from "@kor-travel/toast";
import { dismissTopLayer, useBackDismiss } from "@kor-travel/ui/back-dismiss";
import { DetailSheet, DetailSheetHandle } from "@kor-travel/ui/detail-sheet";
import { MapStatusOverlay } from "@kor-travel/ui/map-engine";
import { MAP_SHELL_WIDE, MapDot, MapListSheet, MapRows, MapSearchResults, MapShell, MapShellBody, MapShellChip, MapShellChips, MapShellSearch, MapShellTop, useMapSheet } from "@kor-travel/ui/map-shell";
import { RequestIdNote } from "@kor-travel/ui/request-id-note";
import { shareText } from "@kor-travel/ui/share-text";
import { useDetailSheetSwipe } from "@kor-travel/ui/sheet-swipe";
import { useMediaQuery } from "@kor-travel/ui/use-media-query";
import { requestUserPosition } from "@kor-travel/ui/user-position";

import { addressQuery, usedAddress } from "@/lib/address";
import { ApiError, requestIdOf, useApi, type Course, type Found, type Kind, type Loaded, type MapData, type Place, type PlaceDetail, type SearchResult, type SourceState, type Trail } from "@/lib/api";
import { boundsOf, byDistance, countText, courseTitle, DEFAULT_KINDS, KINDS, hiddenText, kindColor, type Sort } from "@/lib/format";
import { logout } from "@/lib/map-auth";
import { isMountain } from "@/lib/spread";
import * as steps from "@/lib/steps";
import { queryOf, viewKey, viewsFromQuery, type View } from "@/lib/views";
import { CourseDetails, Pending, PlaceDetails, SourceDetails, TrailDetails, type Reading } from "./details";
import type { Folds } from "./sections";
import type { Camera, MapControl, Seen } from "./forest-map";
import { PlaceRow } from "./place-row";

const ForestMap = dynamic(() => import("./forest-map"), { ssr: false, loading: () => <div className="kt-map-shell-map"><MapStatusOverlay state="loading" /></div> });

const TITLE = "숲·산 지도";
/** 목록 옆에 상세를 함께 두는 조건. globals.css의 상세 카드와 같다. */
const BESIDE = "(min-width: 75rem) and (min-height: 30.01rem)";
/** 확대, 축소와 축척을 두는 조건. 가로로 눕힌 휴대폰은 뺀다. */
const ROOMY = "(min-width: 64rem) and (min-height: 30.01rem)";

/** 상세 위에 다시 연 상세, 고르기 창, 지도를 옮긴 자리. 뒤로 가기 한 번에 하나씩 닫는다. */
function BackLayer({ onDismiss }: { onDismiss: () => void }) {
  useBackDismiss({ open: true, onDismiss });
  return null;
}

/** 목록에서 옅은 바탕으로 표시할 곳. 산길 코스를 보는 동안에는 그 산이다. */
const chosenOf = (view: View | undefined) => view?.type === "place" || view?.type === "trail" ? view.id : view?.type === "course" ? view.trail : null;

/** 산은 이름이 번호다. 봉우리와 무장애나눔길은 산길 단추에 들지만 장소로 연다. */
const viewOf = (target: Found): View => isMountain(target) ? { type: "trail", id: target.id } : { type: "place", id: target.id };

function nameOf(view: View | undefined, place: PlaceDetail | null, trail: Trail | null, course: Course | null): string | null {
  if (view?.type === "place") return place?.name ?? null;
  if (view?.type === "trail") return trail?.name ?? null;
  return course && trail ? `${trail.name} ${courseTitle(trail, course)}` : null;
}

/** 연 곳을 주소와 제목에 남긴다. 자료 출처를 보는 동안에는 `under`, 곧 그 아래 상세의 주소를 둔다. 첫 렌더는 주소를 읽기 전이라 건너뛴다. */
function useAddress(list: readonly steps.Step[], view: View | undefined, name: string | null) {
  const under = steps.topView(list.filter(step => step.view?.type !== "sources"))?.view;
  const ready = useRef(false);
  useEffect(() => {
    if (!ready.current) { ready.current = true; return; }
    document.title = name ? `${name} | ${TITLE}` : TITLE;
    const next = `${window.location.pathname}${queryOf(view?.type === "sources" ? under : view)}`;
    if (next !== window.location.pathname + window.location.search) window.history.replaceState(window.history.state, "", next);
  }, [name, view, under]);
}

async function shareUrl(title: string, say: (text: string) => void) {
  const url = window.location.href;
  const result = await shareText({ title, url }, url);
  if (result === "copied") say("주소를 복사했습니다.");
  if (result === "failed" || result === "unsupported") say("공유하지 못했습니다. 주소창의 주소를 복사해 주세요.");
}

function summaryOf(kinds: readonly Kind[], map: Loaded<MapData>, data: MapData | null): string {
  if (!kinds.length) return "종류를 골라 주세요.";
  if (map.error) return "자료를 받지 못했습니다.";
  if (!data || map.late) return "불러오는 중입니다.";
  return countText(data.counts) || "이 화면에는 없습니다. 지도를 옮기거나 넓혀 보세요.";
}

type HomeProps = {
  map: Loaded<MapData>; data: MapData | null; kinds: readonly Kind[]; me: [number, number] | null; expanded: boolean; hidden: boolean; chosen: string | null;
  rows: ReturnType<typeof byDistance>; onExpand: (expanded: boolean) => void; onSelect: (place: Place) => void; onSources: () => void; onFrameChange: (height: number) => void;
};

function HomeHead({ map, data, kinds }: Pick<HomeProps, "map" | "data" | "kinds">) {
  const reported = requestIdOf(map.error);
  const hidden = data && !map.late ? hiddenText(data) : null;
  return <>
    <h2>이 화면{data && !map.late ? ` ${Object.values(data.counts).reduce((sum, count) => sum + (count ?? 0), 0).toLocaleString()}곳` : ""}</h2>
    <p className="kt-map-quiet" role="status">{summaryOf(kinds, map, data)}</p>
    {data?.truncated ? <p className="kt-map-quiet">확대하면 목록이 나옵니다.</p> : null}
    {hidden ? <p className="kt-map-quiet">{hidden}</p> : null}
    {reported ? <RequestIdNote id={reported} /> : null}
    {map.error ? <button type="button" className="kt-map-tag tap" onClick={map.retry}>다시 시도</button> : null}
  </>;
}

function HomeList({ map, data, kinds, me, expanded, hidden, chosen, rows, onExpand, onSelect, onSources, onFrameChange }: HomeProps) {
  return <MapListSheet label="이 화면의 장소" stale={map.late} onExpandedChange={onExpand} {...{ expanded, hidden, onFrameChange }}
    head={<HomeHead {...{ map, data, kinds }} />}
    foot={<><span>출처 산림청, 국립공원공단, 한국등산·트레킹지원센터 등</span><button type="button" aria-label="자료 출처 모두 보기" onClick={onSources}>모두 보기</button></>}>
    {/* 줄 수가 많아도 지도에 보이는 수만큼 모두 낸다. 화면 밖의 줄은 브라우저가 그리지 않는다. */}
    {rows.length ? <><p className="sr-only">{me ? "내 위치" : "지도 가운데"}에서 가까운 순서입니다.</p>
      <MapRows>{rows.map(({ item, meters }) => <PlaceRow key={item.id} place={item} meters={meters} chosen={item.id === chosen} onSelect={onSelect} />)}</MapRows></> : null}
  </MapListSheet>;
}

function resultText({ data, error, loading }: Loaded<SearchResult>, query: string): string {
  if (query.length < 2) return "두 글자부터 찾습니다.";
  if (error) return "검색하지 못했습니다.";
  if (!data || loading) return "찾는 중입니다.";
  if (!data.items.length) return `'${query}'에 맞는 곳이 없습니다.`;
  return `${data.items.length}곳${data.truncated ? "까지 보여 줍니다. 이름을 더 적어 보세요." : ""}`;
}

function SearchFailure({ found }: { found: Loaded<SearchResult> }) {
  const reported = requestIdOf(found.error);
  return <div className="search-failure">
    {reported ? <RequestIdNote id={reported} /> : null}
    <button type="button" className="kt-map-tag tap" onClick={found.retry}>다시 시도</button>
  </div>;
}

type DetailsProps = {
  place: Loaded<PlaceDetail>; trail: Loaded<Trail>; course: Course | null; sources: Loaded<{ items: SourceState[] }>; sort: Sort;
  reading: Reading; folds: Folds; deep: boolean; onBack: () => void; onClose: () => void; onSort: (sort: Sort) => void; onCourse: (id: string) => void; onPlace: (place: Found) => void; onOpen: (view: View) => void; onShare: (title: string) => void;
};

function DetailContent({ view, place, trail, course, sources, sort, onSort, onCourse, onPlace, onOpen, onShare, ...common }: DetailsProps & { view: View }) {
  switch (view.type) {
    case "place":
      return place.data ? <PlaceDetails {...common} place={place.data} onPlace={onPlace} onOpen={onOpen} onShare={onShare} /> : <Pending {...common} loaded={place} name="장소" />;
    case "trail":
      return trail.data ? <TrailDetails {...common} trail={trail.data} sort={sort} onSort={onSort} onCourse={onCourse} onOpen={onOpen} /> : <Pending {...common} loaded={trail} name={view.id} />;
    case "course":
      return trail.data && course ? <CourseDetails {...common} trail={trail.data} course={course} sort={sort} onCourse={onCourse} onShare={onShare} />
        : <Pending {...common} loaded={trail.data ? { ...trail, error: new ApiError(404) } : trail} name={view.trail} />;
    case "sources":
      return sources.data ? <SourceDetails {...common} sources={sources.data.items} /> : <Pending {...common} loaded={sources} name="자료 출처" />;
  }
}

function TopBar({ query, searchKey, kinds, chips, onQuery, onClear, onKinds, children }: {
  query: string; searchKey: number; kinds: readonly Kind[]; chips: boolean; onQuery: (query: string) => void; onClear: () => void; onKinds: (kinds: readonly Kind[]) => void; children: ReactNode;
}) {
  const toggle = (kind: Kind) => onKinds(KINDS.flatMap(item => (item.kind === kind) !== kinds.includes(item.kind) ? [item.kind] : []));
  return <MapShellTop title={<><TreesIcon aria-hidden="true" />{TITLE}</>}>
    <div className="forest-search">
      <MapShellSearch label="산, 숲, 지역 이름으로 찾기" placeholder="산, 숲, 지역 이름" value={query} resetKey={searchKey} onCommit={onQuery} onClear={onClear} />
      <button type="button" className="forest-logout" aria-label="로그아웃" title="로그아웃" onClick={() => void logout()}><LogOutIcon aria-hidden="true" /></button>
    </div>
    {chips ? <MapShellChips label="지도에 보일 종류">{KINDS.map(({ kind, name }) =>
      <MapShellChip key={kind} pressed={kinds.includes(kind)} mark={<MapDot color={kindColor(kind)} />} onClick={() => toggle(kind)}>{name}</MapShellChip>)}</MapShellChips> : null}
    {children}
  </MapShellTop>;
}

/** 상세 시트. 내용이 맨 위일 때 아래로 밀면 닫고, 위로 밀면 펼친다. 같은 일을 손잡이와 닫기 단추로도 한다. */
function DetailPanel({ view, wide, shelved, onClose, children }: { view: View | undefined; wide: boolean; shelved: boolean; onClose: () => void; children: ReactNode }) {
  const [expanded, setExpanded] = useState(false);
  // 닫았다가 다시 열면 요약 높이에서 시작한다. 넓은 화면과 검색에 덮인 상세에는 펼침이 없다. 남겨 두면 뒤로 가기가 보이지 않는 것을 줄인다.
  if ((!view || wide || shelved) && expanded) setExpanded(false);
  const swipe = useDetailSheetSwipe({
    contentKey: view && viewKey(view),
    enabled: !wide, onClose, expanded, onExpandedChange: setExpanded,
    fullHeight: sheet => parseFloat(getComputedStyle(sheet).maxHeight),
  });
  return <DetailSheet {...swipe} open={Boolean(view)} inert={shelved} dockedQuery={MAP_SHELL_WIDE} className="kt-map-shell-detail forest-detail">
    <DetailSheetHandle data-sheet-grab=""><span /></DetailSheetHandle>
    {children}
  </DetailSheet>;
}

/** 목록 옆 상세 카드가 가리는 폭(카드 390px과 왼쪽 여백 16px). */
const DETAIL_CARD = 406;

/** 연 곳의 자료가 오면 그때 옮긴다. 그 전에 다른 부탁이 오면 앞의 것은 버린다. */
function cameraOf({ turn, minZoom, center, spot }: steps.Ask, view: View | undefined, place: PlaceDetail | null, trail: Trail | null, course: Course | null): Camera | null {
  if (spot) return { turn, spot };
  if (center) return { turn, center, minZoom, byHand: true };
  // 선이 있는 장소는 지금 산길처럼 선 전체가 보이게 맞춘다.
  if (view?.type === "place" && place?.lines.length) return { turn, bounds: boundsOf(place.lines) };
  if (view?.type === "place" && place?.longitude != null && place.latitude != null) return { turn, center: [place.longitude, place.latitude], minZoom };
  if (view?.type === "trail" && trail?.courses.length) return { turn, bounds: boundsOf(trail.courses.flatMap(item => item.lines)) };
  if (view?.type === "course" && course) return { turn, bounds: boundsOf(course.lines) };
  return null;
}

function useMapList(seen: Seen | null, kinds: readonly Kind[], me: [number, number] | null) {
  const mapPath = seen && kinds.length
    ? `map?${seen.bounds}&zoom=${seen.zoom.toFixed(1)}${kinds.map(kind => `&kinds=${kind}`).join("")}` : null;
  const map = useApi<MapData>(mapPath, true);
  const data = kinds.length ? map.data : null;
  const rows = useMemo(() => {
    if (!data || data.truncated || !seen) return [];
    return byDistance(data.items, me ? { longitude: me[0], latitude: me[1] } : seen.center);
  }, [data, seen, me]);
  return { map, data, rows };
}

type Listed = ReturnType<typeof useMapList>;

/** 목록에서 연 상세를 옆에 두고 보는 동안에는 지도가 옮겨 가도 목록의 순서를 그대로 둔다. 지도를 직접 움직이거나 종류를 바꾸면 새 목록을 보인다. */
function useSteadyList(live: Listed, steady: boolean, seen: Seen | null, kinds: readonly Kind[]) {
  const [held, setHeld] = useState<{ list: Listed; kinds: readonly Kind[]; from: Seen | null } | null>(null);
  if (held && (!steady || held.kinds !== kinds || (seen !== held.from && seen?.byHand))) setHeld(null);
  // 새 자료를 받는 중이면 앞 화면의 목록이므로 붙들지 않는다.
  const hold = () => { if (!live.map.loading) setHeld(last => ({ list: last?.list ?? { ...live, map: { ...live.map, late: false } }, kinds, from: seen })); };
  return { listed: held?.list ?? live, hold };
}

function useDetail(view: View | undefined) {
  const place = useApi<PlaceDetail>(view?.type === "place" ? `places/${encodeURIComponent(view.id)}` : null);
  const trailId = view?.type === "trail" ? view.id : view?.type === "course" ? view.trail : null;
  const trail = useApi<Trail>(trailId ? `trails/${encodeURIComponent(trailId)}` : null);
  const course = view?.type === "course" ? trail.data?.courses.find(item => item.id === view.id) ?? null : null;

  return { place, trail, course };
}

function useMyLocation(view: View | undefined, say: (text: string) => void, onMove: (center: [number, number], minZoom: number) => void) {
  const [me, setMe] = useState<[number, number] | null>(null);
  const [locating, setLocating] = useState(false);
  const asking = useRef<AbortController>(undefined);
  // 기다리는 동안 다른 곳을 열거나 닫으면 그만둔다. 늦은 답이 보던 곳을 옮기지 않게 한다.
  useEffect(() => () => asking.current?.abort(), [view]);
  const locate = async () => {
    asking.current?.abort();
    const { signal } = asking.current = new AbortController();
    setLocating(true);
    const found = await requestUserPosition({ signal });
    // 새로 부탁했으면 기다리는 표시는 그쪽의 것이다.
    if (asking.current?.signal === signal) setLocating(false);
    if (found.ok) {
      const point: [number, number] = [found.position.coords.longitude, found.position.coords.latitude];
      setMe(point);
      onMove(point, 11);
    } else if (found.reason === "unsupported" || found.reason === "insecure") say("이 브라우저에서는 내 위치를 쓸 수 없습니다.");
    else if (found.reason !== "cancelled") say("내 위치를 알 수 없습니다. 브라우저의 위치 권한을 확인해 주세요.");
  };
  return { me, locating, locate };
}

const NO_LINES: [number, number][][] = [];
const readingId = (step: number, view: View) => `${step}:${viewKey(view)}`;

/** 지도 위에 겹쳐 연 것과 앱이 옮긴 지도의 앞 자리. 무엇을 어떻게 되돌릴지는 lib/steps.ts가 정한다. */
function useSteps() {
  const [state, setState] = useState(steps.start);
  const [sort, setSort] = useState<Sort>("start");
  const tops = useRef(new Map<string, number>());
  const opened = useRef(new Set<string>());
  const control = useRef<MapControl | null>(null);
  const now = () => control.current?.now() ?? null;
  const view = steps.topView(state.list)?.view;

  // 주소로 받은 장소를 연다. 서버가 만든 첫 화면에는 주소가 없어 브라우저에서 읽는다.
  useLayoutEffect(() => { setState(steps.fromAddress(viewsFromQuery(addressQuery()))); usedAddress(); }, []);

  const start = (target: Found, minZoom: number) => { const at = now(); setSort("start"); setState(last => steps.openView(last, viewOf(target), at, { minZoom })); };
  const onOpen = (next: View) => { const at = now(); setSort("start"); setState(last => steps.openLinked(last, next, at)); };
  const push = (target: Found) => onOpen(viewOf(target));
  const onSelect = (target: Place) => { const at = now(); setState(last => steps.openMarker(last, viewOf(target), at)); };
  const onPick = (target: Place) => { const at = now(); setState(last => steps.openPicked(last, viewOf(target), at)); };
  const onCourse = (id: string) => {
    const at = now(), top = steps.topView(state.list);
    // 다른 길로 바꾸면 전에 본 길이라도 맨 위부터 읽는다.
    if (top?.view?.type === "course" && top.view.id !== id) tops.current.delete(readingId(top.id, { ...top.view, id }));
    setState(last => steps.openCourse(last, id, at));
  };
  const onSources = () => { const at = now(); setState(last => steps.openSources(last, at)); };
  const onPicker = (picker: steps.Picker, move: boolean) => { const at = now(); setState(last => steps.pickFrom(last, picker, at, move)); };
  const move = (center: [number, number], minZoom: number) => {
    const at = now(), to = control.current?.to(center, minZoom) ?? null;
    setState(last => steps.moveTo(last, center, minZoom, at, to));
  };
  const pop = () => setState(last => steps.close(last, steps.topView(last.list)?.id));
  /** 단계 하나를 닫는다. 고르기 창이면 초점을 누른 표식으로, 표식이 없어졌으면 지도로 돌려준다. */
  const drop = ({ id, picker }: steps.Step) => {
    if (picker?.opener.isConnected) picker.opener.focus({ preventScroll: true });
    else if (picker) control.current?.focus();
    setState(last => steps.close(last, id));
  };
  return { state, setState, view, tops, opened, onOpen, sort, setSort, control, start, push, onSelect, onPick, onCourse, onSources, onPicker, move, pop, drop };
}

/** 상세가 없거나 검색칸에 있을 때의 Escape. 그 밖에는 공용 상세 패널이 받는다. 검색칸은 브라우저가 글자만 지우지 않게 막는다. */
function useEscape(detail: boolean, searching: boolean) {
  const dismiss = useEffectEvent((event: KeyboardEvent) => {
    if (event.key !== "Escape" || event.defaultPrevented || event.isComposing) return;
    const typing = event.target instanceof Element && event.target.closest("input");
    if (detail ? !typing : typing && !searching) return;
    event.preventDefault();
    dismissTopLayer();
  });
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => dismiss(event);
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, []);
}

/** 검색 결과에서 연 상세를 닫으면 누른 결과 줄로 초점을 돌린다. 덮어 둔 상세가 남아 있으면 공용 상세 패널은 닫힌 줄 모른다. */
function useResultFocus(shelved: boolean) {
  const opener = useRef<Element | null>(null);
  useEffect(() => {
    const active = document.activeElement, lost = !active || active === document.body || active.closest("[inert]");
    if (shelved && lost && opener.current instanceof HTMLElement) opener.current.focus({ preventScroll: true });
  }, [shelved]);
  return () => { opener.current = document.activeElement; };
}

/** 연 단계마다 뒤로 가기 하나. 첫 상세의 것은 공용 상세 패널이 갖는다. */
function StepLayers({ list, onDrop }: { list: readonly steps.Step[]; onDrop: (step: steps.Step) => void }) {
  const first = list.find(step => step.view);
  return list.map(step => step === first ? null : <BackLayer key={step.id} onDismiss={() => onDrop(step)} />);
}

function Notice({ notice, onClose }: { notice: { id: number; text: string }; onClose: () => void }) {
  if (!notice.text) return null;
  return <Toast.Root key={notice.id} className="toast" onOpenChange={open => { if (!open) onClose(); }}><Toast.Description>{notice.text}</Toast.Description></Toast.Root>;
}

/** 펼친 목록. 넓은 화면에는 펼침이 없다. 남겨 두면 화면을 돌린 뒤 뒤로 가기의 순서가 바뀐다. */
function useExpanded(wide: boolean) {
  const [expanded, setExpanded] = useState(false);
  if (wide && expanded) setExpanded(false);
  useBackDismiss({ open: expanded && !wide, onDismiss: () => setExpanded(false) });
  return { expanded: expanded && !wide, setExpanded };
}

function useSearch(setState: ReturnType<typeof useSteps>["setState"]) {
  const [query, setQuery] = useState("");
  const [searchKey, setSearchKey] = useState(0);
  const searching = query.length > 0;
  const clearSearch = () => { setQuery(""); setSearchKey(value => value + 1); setState(steps.endSearch); };
  const onQuery = (next: string) => { if (next === query) return; setQuery(next); setState(next ? steps.search : steps.endSearch); };
  useBackDismiss({ open: searching, onDismiss: clearSearch });
  const found = useApi<SearchResult>(query.length > 1 ? `search?q=${encodeURIComponent(query)}` : null, true);
  return { query, searchKey, searching, clearSearch, onQuery, found };
}

/** 산길 코스의 장소 번호로 열면(저장된 여행의 링크) 그 산의 코스 화면으로 바꾼다. 검색에 덮여 있으면 검색을 닫은 뒤에 바꾼다. 먼저 바꾸면 결과를 덮는다. */
function useSavedCourse(place: PlaceDetail | null, shelved: boolean, setState: ReturnType<typeof useSteps>["setState"]) {
  const trail = place?.trail_id;
  if (trail && !shelved) setState(last => steps.toCourse(last, trail));
}

/** 상세가 열렸을 때 무엇을 함께 보일지 정한다. 옆에 둘 자리가 있으면 목록과 칩을 남긴다. */
function layoutOf({ state: { list, search }, wide, beside, searching }: { state: steps.Steps; wide: boolean; beside: boolean; searching: boolean }) {
  const top = steps.topView(list);
  // 상세를 보다가 검색하면 상세를 덮어 두고, 검색을 닫으면 다시 보인다.
  const shelved = Boolean(top && !beside && search !== null && top.id <= search);
  const open = Boolean(top) && !shelved, covered = open && !beside;
  return { shelved, shown: open, covered, chips: beside || (!open && (wide || !searching)), listHidden: covered || searching, sideInset: open && beside ? DETAIL_CARD : 0 };
}

/** 맨 위의 단계가 지도를 옮긴 자리이면 그 단계. 칩과 뒤로 가기가 같은 일을 하는 때에만 칩을 보인다. */
function chipOf({ list, search }: steps.Steps, covered: boolean): steps.Step | undefined {
  const top = list.at(-1);
  return top && !top.view && !top.picker && !covered && (search === null || top.id > search) ? top : undefined;
}

/** 좁은 화면에서는 검색과 종류 칩 바로 아래, 넓은 화면에서는 지도의 왼쪽 위에 둔다. */
function ReturnChip({ step, sideInset, onDrop }: { step: steps.Step | undefined; sideInset: number; onDrop: (step: steps.Step) => void }) {
  if (!step) return null;
  return <button type="button" className="forest-return" style={{ "--forest-side": `${sideInset}px` } as CSSProperties} onClick={() => onDrop(step)}><Undo2Icon aria-hidden="true" />이전 위치로</button>;
}

export function ForestApp() {
  const wide = useMediaQuery(MAP_SHELL_WIDE);
  const beside = useMediaQuery(BESIDE);
  const roomy = useMediaQuery(ROOMY);
  const [kinds, setKinds] = useState<readonly Kind[]>(DEFAULT_KINDS);
  const [seen, setSeen] = useState<Seen | null>(null);
  const [notice, setNotice] = useState({ id: 0, text: "" });
  const say = useCallback((text: string) => setNotice(last => ({ id: last.id + 1, text })), []);
  const { state, setState, view, tops, opened, onOpen, sort, setSort, control, start, push, onSelect, onPick, onCourse, onSources, onPicker, move, pop, drop } = useSteps();
  // 뒤로 가기는 마지막에 연 것부터 닫는다.
  const { expanded, setExpanded } = useExpanded(wide);
  const { query, searchKey, searching, clearSearch, onQuery, found } = useSearch(setState);
  const { me, locating, locate } = useMyLocation(view, say, move);
  const { map, data, rows } = useMapList(seen, kinds, me);
  const { listed, hold } = useSteadyList({ map, data, rows }, beside && Boolean(view), seen, kinds);
  const { place, trail, course } = useDetail(view);
  const sources = useApi<{ items: SourceState[] }>("sources");
  const camera = useMemo(() => cameraOf(state.ask, view, place.data, trail.data, course), [state.ask, view, place.data, trail.data, course]);
  useAddress(state.list, view, nameOf(view, place.data, trail.data, course));

  const top = steps.topView(state.list), picker = steps.openPicker(state);
  const { shelved, shown, covered, chips, listHidden, sideInset } = layoutOf({ state, wide, beside, searching });
  useSavedCourse(place.data, shelved, setState);
  const keepOpener = useResultFocus(shelved);
  const { sheet, cover, onFrameChange } = useMapSheet({ wide, listed: data?.truncated === false, detailOpen: shown });
  const chip = chipOf(state, covered || expanded || (searching && !wide));
  const returnChip = <ReturnChip step={chip} sideInset={sideInset} onDrop={drop} />;
  useEscape(shown, searching);
  const share = (title: string) => shareUrl(title, say);

  return <Toast.Provider swipeDirection="down" duration={4000}>
    <MapShell className="forest" sheet={sheet} detailOpen={shown} panel={<>
      <TopBar {...{ query, searchKey, kinds, chips }} onQuery={onQuery} onClear={clearSearch} onKinds={setKinds}>{wide ? null : returnChip}</TopBar>
      <MapShellBody>
        <HomeList {...{ kinds, me, expanded, onFrameChange, onSources }} {...listed} hidden={listHidden} chosen={chosenOf(view)} onExpand={setExpanded} onSelect={target => { hold(); start(target, 0); }} />
        <MapSearchResults open={searching} hidden={covered} label="검색 결과" status={resultText(found, query)}>
          {found.error && query.length > 1 ? <SearchFailure found={found} /> : null}
          <MapRows>{found.data?.items.map(item => <PlaceRow key={item.id} place={item} chosen={item.id === chosenOf(view)} onSelect={target => { keepOpener(); start(target, 10.5); }} />)}</MapRows>
        </MapSearchResults>
        <DetailPanel view={view} wide={wide} shelved={shelved} onClose={pop}>
          {view && top ? <DetailContent {...{ view, place, trail, course, sources, sort }} reading={{ tops, id: readingId(top.id, view) }} folds={{ opened, id: readingId(top.id, view) }}
            deep={steps.isDeep(state)} onBack={pop} onClose={pop} onSort={setSort} onCourse={onCourse} onPlace={push} onOpen={onOpen} onShare={share} /> : null}
        </DetailPanel>
        <StepLayers list={state.list} onDrop={drop} />
      </MapShellBody>
    </>}>
      <ForestMap data={data} zoom={seen?.zoom ?? 6} trail={trail.data} course={course} chosen={placeOf(place.data)} chosenLines={place.data?.lines ?? NO_LINES} me={me}
        listInset={sheet} coverInset={cover} {...{ sideInset, roomy, control, picker, onPicker, onPick }} onPickerClose={drop} camera={camera} onMove={move} onSeen={setSeen} onSelect={onSelect} onCourse={onCourse}>
        {wide ? returnChip : null}
        <button type="button" className="kt-map-shell-locate" aria-label="내 위치로" aria-busy={locating} onClick={locate}>
          {locating ? <span data-slot="button-spinner" className="contents"><LoaderCircleIcon className="animate-spin" aria-hidden="true" /></span> : <LocateFixedIcon aria-hidden="true" />}
        </button>
        <span className="sr-only" role="status">{locating ? "내 위치를 찾는 중입니다." : ""}</span>
      </ForestMap>
    </MapShell>
    <Notice notice={notice} onClose={() => setNotice(last => ({ ...last, text: "" }))} />
    <Toast.Viewport className="toast-viewport" label="알림 ({hotkey})" />
  </Toast.Provider>;
}

/** 상세 응답을 지도 표식의 모양으로 바꾼다. 좌표가 없으면 표식이 없다. */
function placeOf(detail: PlaceDetail | null): Place | null {
  if (detail?.longitude == null || detail.latitude == null) return null;
  return { id: detail.id, kind: detail.kind, icon: detail.icon, name: detail.name, longitude: detail.longitude, latitude: detail.latitude, caption: "" };
}
