"use client";

import dynamic from "next/dynamic";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { LoaderCircleIcon, LocateFixedIcon, LogOutIcon, TreesIcon } from "lucide-react";
import { Toast } from "@kor-travel/toast";
import { useBackDismiss } from "@kor-travel/ui/back-dismiss";
import { DetailSheet, DetailSheetHandle } from "@kor-travel/ui/detail-sheet";
import { MapStatusOverlay } from "@kor-travel/ui/map-engine";
import { MAP_SHELL_WIDE, MapDot, MapListSheet, MapRows, MapSearchResults, MapShell, MapShellBody, MapShellChip, MapShellChips, MapShellSearch, MapShellTop, useMapSheet } from "@kor-travel/ui/map-shell";
import { RequestIdNote } from "@kor-travel/ui/request-id-note";
import { shareText } from "@kor-travel/ui/share-text";
import { useDetailSheetSwipe } from "@kor-travel/ui/sheet-swipe";
import { useMediaQuery } from "@kor-travel/ui/use-media-query";
import { requestUserPosition } from "@kor-travel/ui/user-position";

import { ApiError, requestIdOf, useApi, type Course, type Kind, type Loaded, type MapData, type Place, type PlaceDetail, type SearchResult, type SourceState, type Trail } from "@/lib/api";
import { boundsOf, byDistance, countText, courseTitle, DEFAULT_KINDS, KINDS, kindColor, RESTROOM_MIN_ZOOM, type Sort } from "@/lib/format";
import { logout } from "@/lib/map-auth";
import { queryOf, viewKey, viewsFromQuery, type View } from "@/lib/views";
import { CourseDetails, Pending, PlaceDetails, SourceDetails, TrailDetails } from "./details";
import type { Camera, Seen } from "./forest-map";
import { PlaceRow } from "./place-row";

const ForestMap = dynamic(() => import("./forest-map"), { ssr: false, loading: () => <div className="kt-map-shell-map"><MapStatusOverlay state="loading" /></div> });

const TITLE = "숲·산 지도";
/** 목록 옆에 상세를 함께 두는 조건. globals.css의 상세 카드와 같다. */
const BESIDE = "(min-width: 75rem) and (min-height: 30.01rem)";
/** 확대, 축소와 축척을 두는 조건. 가로로 눕힌 휴대폰은 뺀다. */
const ROOMY = "(min-width: 64rem) and (min-height: 30.01rem)";

/** 상세 위에 다시 연 상세. 뒤로 가기 한 번에 하나씩 닫는다. */
function BackLayer({ onDismiss }: { onDismiss: () => void }) {
  useBackDismiss({ open: true, onDismiss });
  return null;
}

/** 목록에서 옅은 바탕으로 표시할 곳. 산길 코스를 보는 동안에는 그 산이다. */
const chosenOf = (view: View | undefined) => view?.type === "place" || view?.type === "trail" ? view.id : view?.type === "course" ? view.trail : null;

const viewOf = (target: Place): View => target.kind === "trail" ? { type: "trail", id: target.id } : { type: "place", id: target.id };

function nameOf(view: View | undefined, place: PlaceDetail | null, trail: Trail | null, course: Course | null): string | null {
  if (view?.type === "place") return place?.name ?? null;
  if (view?.type === "trail") return trail?.name ?? null;
  return course && trail ? `${trail.name} ${courseTitle(trail, course)}` : null;
}

/** 연 곳을 주소와 제목에 남긴다. 첫 렌더는 주소를 읽기 전이라 건너뛴다. */
function useAddress(view: View | undefined, name: string | null) {
  const ready = useRef(false);
  useEffect(() => {
    if (!ready.current) { ready.current = true; return; }
    document.title = name ? `${name} | ${TITLE}` : TITLE;
    const next = `${window.location.pathname}${queryOf(view)}`;
    if (next !== window.location.pathname + window.location.search) window.history.replaceState(window.history.state, "", next);
  }, [name, view]);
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
  map: Loaded<MapData>; data: MapData | null; kinds: readonly Kind[]; seen: Seen | null; me: [number, number] | null; expanded: boolean; hidden: boolean; chosen: string | null;
  rows: ReturnType<typeof byDistance>; onExpand: (expanded: boolean) => void; onSelect: (place: Place) => void; onSources: () => void; onFrameChange: (height: number) => void;
};

function HomeHead({ map, data, kinds, seen }: Pick<HomeProps, "map" | "data" | "kinds" | "seen">) {
  const reported = requestIdOf(map.error);
  const restroomHidden = kinds.includes("restroom") && seen !== null && seen.zoom < RESTROOM_MIN_ZOOM;
  return <>
    <h2>이 화면{data && !map.late ? ` ${Object.values(data.counts).reduce((sum, count) => sum + (count ?? 0), 0).toLocaleString()}곳` : ""}</h2>
    <p className="kt-map-quiet" role="status">{summaryOf(kinds, map, data)}</p>
    {data?.truncated ? <p className="kt-map-quiet">확대하면 목록이 나옵니다.</p> : null}
    {restroomHidden ? <p className="kt-map-quiet">화장실은 더 확대하면 나옵니다.</p> : null}
    {reported ? <RequestIdNote id={reported} /> : null}
    {map.error ? <button type="button" className="kt-map-tag tap" onClick={map.retry}>다시 시도</button> : null}
  </>;
}

function HomeList({ map, data, kinds, seen, me, expanded, hidden, chosen, rows, onExpand, onSelect, onSources, onFrameChange }: HomeProps) {
  return <MapListSheet label="이 화면의 장소" stale={map.late} onExpandedChange={onExpand} {...{ expanded, hidden, onFrameChange }}
    head={<HomeHead {...{ map, data, kinds, seen }} />}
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
  deep: boolean; onBack: () => void; onClose: () => void; onSort: (sort: Sort) => void; onCourse: (id: string) => void; onPlace: (place: Place) => void; onShare: (title: string) => void;
};

function DetailContent({ view, place, trail, course, sources, sort, onSort, onCourse, onPlace, onShare, ...common }: DetailsProps & { view: View }) {
  switch (view.type) {
    case "place":
      return place.data ? <PlaceDetails {...common} place={place.data} onPlace={onPlace} onShare={onShare} /> : <Pending {...common} loaded={place} name="장소" />;
    case "trail":
      return trail.data ? <TrailDetails {...common} trail={trail.data} sort={sort} onSort={onSort} onCourse={onCourse} /> : <Pending {...common} loaded={trail} name={view.id} />;
    case "course":
      return trail.data && course ? <CourseDetails {...common} trail={trail.data} course={course} sort={sort} onCourse={onCourse} onShare={onShare} />
        : <Pending {...common} loaded={trail.data ? { ...trail, error: new ApiError(404) } : trail} name={view.trail} />;
    case "sources":
      return sources.data ? <SourceDetails {...common} sources={sources.data.items} /> : <Pending {...common} loaded={sources} name="자료 출처" />;
  }
}

function TopBar({ query, searchKey, kinds, chips, onQuery, onClear, onKinds }: {
  query: string; searchKey: number; kinds: readonly Kind[]; chips: boolean; onQuery: (query: string) => void; onClear: () => void; onKinds: (kinds: readonly Kind[]) => void;
}) {
  const toggle = (kind: Kind) => onKinds(KINDS.flatMap(item => (item.kind === kind) !== kinds.includes(item.kind) ? [item.kind] : []));
  return <MapShellTop title={<><TreesIcon aria-hidden="true" />{TITLE}</>}>
    <div className="forest-search">
      <MapShellSearch label="산, 숲, 지역 이름으로 찾기" placeholder="산, 숲, 지역 이름" value={query} resetKey={searchKey} onCommit={onQuery} onClear={onClear} />
      <button type="button" className="forest-logout" aria-label="로그아웃" title="로그아웃" onClick={() => void logout()}><LogOutIcon aria-hidden="true" /></button>
    </div>
    {chips ? <MapShellChips label="지도에 보일 종류">{KINDS.map(({ kind, name }) =>
      <MapShellChip key={kind} pressed={kinds.includes(kind)} mark={<MapDot color={kindColor(kind)} />} onClick={() => toggle(kind)}>{name}</MapShellChip>)}</MapShellChips> : null}
  </MapShellTop>;
}

/** 상세 시트. 내용이 맨 위일 때 아래로 밀면 닫고, 위로 밀면 펼친다. 같은 일을 손잡이와 닫기 단추로도 한다. */
function DetailPanel({ view, wide, onClose, children }: { view: View | undefined; wide: boolean; onClose: () => void; children: ReactNode }) {
  const [expanded, setExpanded] = useState(false);
  // 닫았다가 다시 열면 요약 높이에서 시작한다.
  if (!view && expanded) setExpanded(false);
  const swipe = useDetailSheetSwipe({
    contentKey: view && viewKey(view),
    enabled: !wide, onClose, expanded, onExpandedChange: setExpanded,
    fullHeight: sheet => parseFloat(getComputedStyle(sheet).maxHeight),
  });
  return <DetailSheet {...swipe} open={Boolean(view)} dockedQuery={MAP_SHELL_WIDE} className="kt-map-shell-detail forest-detail">
    <DetailSheetHandle data-sheet-grab=""><span /></DetailSheetHandle>
    {children}
  </DetailSheet>;
}

/** 목록 옆 상세 카드가 가리는 폭(카드 390px과 왼쪽 여백 16px). */
const DETAIL_CARD = 406;

/** 마지막 부탁. `center`가 없으면 지금 연 곳으로 옮긴다. */
type Ask = { turn: number; minZoom: number; center?: [number, number] };

/** 연 곳의 자료가 오면 그때 옮긴다. 그 전에 다른 부탁이 오면 앞의 것은 버린다. */
function cameraOf({ turn, minZoom, center }: Ask, view: View | undefined, place: PlaceDetail | null, trail: Trail | null, course: Course | null): Camera | null {
  if (center) return { turn, center, minZoom, byHand: true };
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

/** 지도 위에 겹쳐 연 것과 그것을 여닫는 일. */
function useViews() {
  const [views, setViews] = useState<View[]>([]);
  const [sort, setSort] = useState<Sort>("start");
  const [asked, setAsked] = useState<Ask>({ turn: 0, minZoom: 12 });
  const view = views.at(-1);
  const move = useCallback((center: [number, number] | undefined, minZoom: number) => setAsked(({ turn }) => ({ turn: turn + 1, center, minZoom })), []);
  const change = useCallback((next: (list: View[]) => View[], minZoom = 0) => { setViews(next); move(undefined, minZoom); }, [move]);
  const pop = useCallback(() => change(list => list.slice(0, -1)), [change]);
  const close = useCallback(() => change(() => []), [change]);

  // 주소로 받은 장소를 연다. 서버가 만든 첫 화면에는 주소가 없어 브라우저에서 읽는다.
  useLayoutEffect(() => { setViews(viewsFromQuery(window.location.search)); }, []);

  const start = (next: View, zoom: number) => { setSort("start"); change(() => [next], zoom); };
  const push = (next: View) => change(list => [...list, next]);
  // 산길을 보다가 누른 안내소는 산길 위에 연다. 뒤로 가면 산길로 돌아온다.
  const onSelect = useCallback((target: Place) => change(list => list.some(item => item.type === "trail") ? [...list, viewOf(target)] : [viewOf(target)]), [change]);
  const onCourse = useCallback((id: string) => change(list => {
    const top = list.at(-1);
    if (top?.type === "course") return [...list.slice(0, -1), { ...top, id }];
    return top?.type === "trail" ? [...list, { type: "course", id, trail: top.id }] : list;
  }), [change]);
  const toCourse = (trail: string) => change(list => {
    const top = list.at(-1);
    return top?.type === "place" ? [...list.slice(0, -1), { type: "trail", id: trail }, { type: "course", id: top.id, trail }] : list;
  });
  return { view, views, sort, setSort, asked, move, start, push, pop, close, onSelect, onCourse, toCourse };
}

function Notice({ notice, onClose }: { notice: { id: number; text: string }; onClose: () => void }) {
  if (!notice.text) return null;
  return <Toast.Root key={notice.id} className="toast" onOpenChange={open => { if (!open) onClose(); }}><Toast.Description>{notice.text}</Toast.Description></Toast.Root>;
}

/** 상세가 열렸을 때 무엇을 함께 보일지 정한다. 옆에 둘 자리가 있으면 목록과 칩을 남긴다. */
function layoutOf({ open, wide, beside, searching }: { open: boolean; wide: boolean; beside: boolean; searching: boolean }) {
  const covered = open && !beside;
  return { covered, chips: beside || (!open && (wide || !searching)), listHidden: covered || searching, sideInset: open && beside ? DETAIL_CARD : 0 };
}

export function ForestApp() {
  const wide = useMediaQuery(MAP_SHELL_WIDE);
  const beside = useMediaQuery(BESIDE);
  const roomy = useMediaQuery(ROOMY);
  const [kinds, setKinds] = useState<readonly Kind[]>(DEFAULT_KINDS);
  const [seen, setSeen] = useState<Seen | null>(null);
  const [expanded, setExpanded] = useState(false);
  const [query, setQuery] = useState("");
  const [searchKey, setSearchKey] = useState(0);
  const [notice, setNotice] = useState({ id: 0, text: "" });
  const searching = query.length > 0;
  const say = useCallback((text: string) => setNotice(last => ({ id: last.id + 1, text })), []);
  const { view, views, sort, setSort, asked, move, start, push, pop, close, onSelect, onCourse, toCourse } = useViews();
  const { me, locating, locate } = useMyLocation(view, say, move);
  const { map, data, rows } = useMapList(seen, kinds, me);
  const { listed, hold } = useSteadyList({ map, data, rows }, beside && Boolean(view), seen, kinds);
  const { place, trail, course } = useDetail(view);
  const found = useApi<SearchResult>(query.length > 1 ? `search?q=${encodeURIComponent(query)}` : null, true);
  const sources = useApi<{ items: SourceState[] }>("sources");
  // 산길 코스의 장소 번호로 열면(저장된 여행의 링크) 그 산의 코스 화면으로 바꾼다.
  if (place.data?.trail_id) toCourse(place.data.trail_id);
  const camera = useMemo(() => cameraOf(asked, view, place.data, trail.data, course), [asked, view, place.data, trail.data, course]);
  useAddress(view, nameOf(view, place.data, trail.data, course));

  const clearSearch = useCallback(() => { setQuery(""); setSearchKey(value => value + 1); }, []);
  // 뒤로 가기는 상세, 검색 결과, 펼친 목록, 지도 순서로 닫는다.
  useBackDismiss({ open: expanded && !wide, onDismiss: () => setExpanded(false) });
  useBackDismiss({ open: searching, onDismiss: clearSearch });

  const { covered, chips, listHidden, sideInset } = layoutOf({ open: Boolean(view), wide, beside, searching });
  const { sheet, cover, onFrameChange } = useMapSheet({ wide, listed: data?.truncated === false, detailOpen: Boolean(view) });
  const share = (title: string) => shareUrl(title, say);
  // 상세를 연 채 다른 말로 찾으면 상세를 닫고 결과를 보여 준다.
  const onQuery = (next: string) => { if (next && view) close(); setQuery(next); };

  return <Toast.Provider swipeDirection="down" duration={4000}>
    <MapShell className="forest" sheet={sheet} detailOpen={Boolean(view)} panel={<>
      <TopBar {...{ query, searchKey, kinds, chips }} onQuery={onQuery} onClear={clearSearch} onKinds={setKinds} />
      <MapShellBody>
        <HomeList {...{ kinds, seen, me, expanded, onFrameChange }} {...listed} hidden={listHidden} chosen={chosenOf(view)} onExpand={setExpanded} onSelect={target => { hold(); start(viewOf(target), 0); }} onSources={() => { if (view?.type !== "sources") push({ type: "sources" }); }} />
        <MapSearchResults open={searching} hidden={covered} label="검색 결과" status={resultText(found, query)}>
          {found.error && query.length > 1 ? <SearchFailure found={found} /> : null}
          <MapRows>{found.data?.items.map(item => <PlaceRow key={item.id} place={item} chosen={item.id === chosenOf(view)} onSelect={target => start(viewOf(target), 10.5)} />)}</MapRows>
        </MapSearchResults>
        <DetailPanel view={view} wide={wide} onClose={pop}>
          {view ? <DetailContent {...{ view, place, trail, course, sources, sort }} deep={views.length > 1} onBack={pop} onClose={close}
            onSort={setSort} onCourse={onCourse} onPlace={target => push(viewOf(target))} onShare={share} /> : null}
        </DetailPanel>
        {views.slice(1).map((item, index) => <BackLayer key={index} onDismiss={pop} />)}
      </MapShellBody>
    </>}>
      <ForestMap data={data} zoom={seen?.zoom ?? 6} trail={trail.data} course={course} chosen={placeOf(place.data)} me={me}
        listInset={sheet} coverInset={cover} {...{ sideInset, roomy }} camera={camera} onMove={move} onSeen={setSeen} onSelect={onSelect} onCourse={onCourse}>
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
