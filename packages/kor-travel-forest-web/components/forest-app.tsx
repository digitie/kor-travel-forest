"use client";

import dynamic from "next/dynamic";
import { useCallback, useEffect, useEffectEvent, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { LocateFixedIcon, SearchIcon, XIcon } from "lucide-react";
import { Toast } from "@kor-travel/toast";
import { useBackDismiss } from "@kor-travel/ui/back-dismiss";
import { DetailSheet, DetailSheetHandle } from "@kor-travel/ui/detail-sheet";
import { MapStatusOverlay } from "@kor-travel/ui/map-engine";
import { useImeSearch } from "@kor-travel/ui/use-ime-search";

import { ApiError, useApi, type Course, type Kind, type Loaded, type MapData, type Place, type PlaceDetail, type SearchResult, type SourceState, type Trail } from "@/lib/api";
import { boundsOf, byDistance, countText, courseTitle, DEFAULT_KINDS, KINDS, kindColor, RESTROOM_MIN_ZOOM, type Sort } from "@/lib/format";
import { queryOf, viewKey, viewsFromQuery, type View } from "@/lib/views";
import { CourseDetails, Pending, PlaceDetails, SourceDetails, TrailDetails } from "./details";
import type { Camera, Seen } from "./forest-map";
import { PlaceRow } from "./place-row";

const ForestMap = dynamic(() => import("./forest-map"), { ssr: false, loading: () => <div className="map"><MapStatusOverlay state="loading" /></div> });

/** 목록과 상세를 왼쪽 패널에 두는 화면. 가로로 눕힌 휴대폰은 아래 시트를 두면 지도가 남지 않는다. globals.css와 같다. */
const WIDE = "(min-width: 64rem), (min-width: 37.5rem) and (max-height: 30rem)";
/** 목록이 있는 시트의 높이와, 그때 줄이 보이는 최소 높이. globals.css의 `--sheet`로 넘긴다. */
const SHEET = 264, ROWS = 108;
const TITLE = "숲·산 지도";

function useWide() {
  return useSyncExternalStore(notify => {
    const media = window.matchMedia(WIDE);
    media.addEventListener("change", notify);
    return () => media.removeEventListener("change", notify);
  }, () => window.matchMedia(WIDE).matches, () => false);
}

/** 상세 위에 다시 연 상세. 뒤로 가기 한 번에 하나씩 닫는다. */
function BackLayer({ onDismiss }: { onDismiss: () => void }) {
  useBackDismiss({ open: true, onDismiss });
  return null;
}

/** 휴대폰의 목록 손잡이. 누르거나 위아래로 밀면 한 단계 바뀐다. */
function Handle({ expanded, onChange }: { expanded: boolean; onChange: (expanded: boolean) => void }) {
  const from = useRef<number | null>(null);
  const swiped = useRef(false);
  return <button type="button" className="handle" aria-label={expanded ? "목록 줄이기" : "목록 크게 보기"} aria-expanded={expanded}
    onPointerDown={event => { from.current = event.clientY; swiped.current = false; event.currentTarget.setPointerCapture(event.pointerId); }}
    onPointerUp={event => {
      const moved = event.clientY - (from.current ?? event.clientY);
      from.current = null;
      if (Math.abs(moved) < 24) return;
      swiped.current = true;
      onChange(moved < 0);
    }}
    onClick={() => { if (!swiped.current) onChange(!expanded); swiped.current = false; }} />;
}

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
  try {
    if (navigator.share) await navigator.share({ title, url });
    else { await navigator.clipboard.writeText(url); say("주소를 복사했습니다."); }
  } catch (error) {
    if ((error as Error).name !== "AbortError") say("공유하지 못했습니다. 주소창의 주소를 복사해 주세요.");
  }
}

function summaryOf(kinds: readonly Kind[], map: Loaded<MapData>, data: MapData | null): string {
  if (!kinds.length) return "종류를 골라 주세요.";
  if (map.error) return "자료를 받지 못했습니다.";
  if (!data || map.late) return "불러오는 중입니다.";
  return countText(data.counts) || "이 화면에는 없습니다. 지도를 옮기거나 넓혀 보세요.";
}

type HomeProps = {
  map: Loaded<MapData>; data: MapData | null; kinds: readonly Kind[]; seen: Seen | null; me: [number, number] | null; expanded: boolean; hidden: boolean;
  rows: ReturnType<typeof byDistance>; onExpand: (expanded: boolean) => void; onSelect: (place: Place) => void; onSources: () => void; onMeasure: (height: number) => void;
};

/** 손잡이, 머리글, 출처 줄이 차지하는 높이를 알린다. 글자 크기와 화면 폭에 따라 달라진다. */
function useFrameHeight(onMeasure: (height: number) => void) {
  const box = useRef<HTMLElement>(null);
  const measure = useEffectEvent((parts: HTMLElement[]) => onMeasure(parts.reduce((sum, part) => sum + part.offsetHeight, 0)));
  useEffect(() => {
    const parts = [...box.current?.querySelectorAll<HTMLElement>(":scope > :not(.scroll)") ?? []];
    const observer = new ResizeObserver(() => measure(parts));
    for (const part of parts) observer.observe(part);
    return () => observer.disconnect();
  }, []);
  return box;
}

function HomeHead({ map, data, kinds, seen }: Pick<HomeProps, "map" | "data" | "kinds" | "seen">) {
  const restroomHidden = kinds.includes("restroom") && seen !== null && seen.zoom < RESTROOM_MIN_ZOOM;
  return <div className="home-head">
    <h2>이 화면</h2>
    <p className="quiet" role="status">{summaryOf(kinds, map, data)}</p>
    {data?.truncated ? <p className="quiet">확대하면 목록이 나옵니다.</p> : null}
    {restroomHidden ? <p className="quiet">화장실은 더 확대하면 나옵니다.</p> : null}
    {map.error ? <button type="button" className="tag" onClick={map.retry}>다시 시도</button> : null}
  </div>;
}

function HomeList({ map, data, kinds, seen, me, expanded, hidden, rows, onExpand, onSelect, onSources, onMeasure }: HomeProps) {
  const box = useFrameHeight(onMeasure);
  return <section ref={box} className="home" aria-label="이 화면의 장소" data-expanded={expanded} data-stale={map.late || undefined} inert={hidden}>
    <Handle expanded={expanded} onChange={onExpand} />
    <HomeHead {...{ map, data, kinds, seen }} />
    {/* 줄 수가 많아도 지도에 보이는 수만큼 모두 낸다. 화면 밖의 줄은 브라우저가 그리지 않는다. */}
    <div className="scroll">
      {rows.length ? <><p className="sr-only">{me ? "내 위치" : "지도 가운데"}에서 가까운 순서입니다.</p>
        <ul className="rows">{rows.map(({ item, meters }) => <PlaceRow key={item.id} place={item} meters={meters} onSelect={onSelect} />)}</ul></> : null}
    </div>
    <div className="foot"><span>출처 산림청, 국립공원공단, 한국등산·트레킹지원센터 등</span><button type="button" aria-label="자료 출처 모두 보기" onClick={onSources}>모두 보기</button></div>
  </section>;
}

function resultText({ data, error, loading }: Loaded<SearchResult>, query: string): string {
  if (query.length < 2) return "두 글자부터 찾습니다.";
  if (error) return "검색하지 못했습니다.";
  if (!data || loading) return "찾는 중입니다.";
  if (!data.items.length) return `'${query}'에 맞는 곳이 없습니다.`;
  return `${data.items.length}곳${data.truncated ? "까지 보여 줍니다. 이름을 더 적어 보세요." : ""}`;
}

function Results({ found, query, hidden, onSelect }: { found: Loaded<SearchResult>; query: string; hidden: boolean; onSelect: (place: Place) => void }) {
  return <section className="results" aria-label="검색 결과" inert={hidden}>
    <p className="quiet" role="status">{resultText(found, query)}</p>
    <div className="scroll"><ul className="rows">{found.data?.items.map(item => <PlaceRow key={item.id} place={item} onSelect={onSelect} />)}</ul></div>
  </section>;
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
  const input = useRef<HTMLInputElement>(null);
  const refocus = useRef(false);
  const search = useImeSearch({ value: query, resetKey: searchKey, normalize: value => value.trim(), onCommit: onQuery });
  // 지우면 입력칸을 새로 만든다. 지우기 단추로 지웠을 때는 새 입력칸에서 이어 쓰게 한다.
  useEffect(() => { if (refocus.current) { refocus.current = false; input.current?.focus(); } }, [searchKey]);
  const toggle = (kind: Kind) => onKinds(KINDS.flatMap(item => (item.kind === kind) !== kinds.includes(item.kind) ? [item.kind] : []));
  return <header className="top">
    <h1 className="brand"><svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 2 5 11h3l-4 6h6v5h4v-5h6l-4-6h3z" /></svg>{TITLE}</h1>
    <search className="search">
      <SearchIcon aria-hidden="true" />
      <input key={search.inputKey} ref={input} type="search" aria-label="산, 숲, 지역 이름으로 찾기" placeholder="산, 숲, 지역 이름" autoComplete="off" enterKeyHint="search" maxLength={40} {...search.inputProps} />
      {search.inputProps.value ? <button type="button" aria-label="검색 지우기" onClick={() => { refocus.current = true; onClear(); }}><XIcon aria-hidden="true" /></button> : null}
    </search>
    {chips ? <div className="chips" role="group" aria-label="지도에 보일 종류">{KINDS.map(({ kind, name }) =>
      <button key={kind} type="button" className="chip" aria-pressed={kinds.includes(kind)} style={kindColor(kind)} onClick={() => toggle(kind)}><i className="dot" aria-hidden="true" />{name}</button>)}</div> : null}
  </header>;
}

/** 마지막 부탁. `center`가 없으면 지금 연 곳으로 옮긴다. */
type Ask = { turn: number; minZoom: number; center?: [number, number] };

/** 연 곳의 자료가 오면 그때 옮긴다. 그 전에 다른 부탁이 오면 앞의 것은 버린다. */
function cameraOf({ turn, minZoom, center }: Ask, view: View | undefined, place: PlaceDetail | null, trail: Trail | null, course: Course | null): Camera | null {
  if (center) return { turn, center, minZoom };
  if (view?.type === "place" && place?.longitude != null && place.latitude != null) return { turn, center: [place.longitude, place.latitude], minZoom };
  if (view?.type === "trail" && trail?.courses.length) return { turn, bounds: boundsOf(trail.courses.flatMap(item => item.lines)) };
  if (view?.type === "course" && course) return { turn, bounds: boundsOf(course.lines) };
  return null;
}

/**
 * 시트가 지도를 가리는 높이. 목록을 낼 수 없을 만큼 많으면 틀만 남긴다.
 * 0곳일 때는 줄이지 않는다. 줄이면 가려졌던 곳이 보여 목록이 생기고, 다시 늘리면 사라지기를 되풀이할 수 있다.
 */
function sheetsOf(wide: boolean, listed: boolean, open: boolean, viewport: number, frame: number) {
  if (wide) return { sheet: 0, cover: 0 };
  const sheet = Math.min(listed ? Math.max(SHEET, frame + ROWS) : frame, Math.round((viewport || 900) * .6));
  return { sheet, cover: open ? Math.min(500, Math.round(viewport * .58)) : sheet };
}

/** 틀의 높이는 같은 폭에서 늘기만 한다. 줄 수가 바뀔 때마다 지도에 묻는 범위가 흔들리지 않게 한다. */
function useFrame() {
  const [frame, setFrame] = useState({ width: 0, height: 0 });
  const onMeasure = useCallback((height: number) => {
    const width = window.innerWidth;
    setFrame(last => last.width === width && last.height >= height ? last : { width, height });
  }, []);
  return { frame: frame.height, onMeasure };
}

function useMapList(seen: Seen | null, kinds: readonly Kind[], me: [number, number] | null) {
  const mapPath = seen && kinds.length
    ? `map?bbox=${seen.bbox}&zoom=${seen.zoom.toFixed(1)}${kinds.map(kind => `&kinds=${kind}`).join("")}` : null;
  const map = useApi<MapData>(mapPath, true);
  const data = kinds.length ? map.data : null;
  const rows = useMemo(() => {
    if (!data || data.truncated || !seen) return [];
    return byDistance(data.items, me ? { longitude: me[0], latitude: me[1] } : seen.center);
  }, [data, seen, me]);
  return { map, data, rows };
}

function useDetail(view: View | undefined) {
  const place = useApi<PlaceDetail>(view?.type === "place" ? `places/${encodeURIComponent(view.id)}` : null);
  const trailId = view?.type === "trail" ? view.id : view?.type === "course" ? view.trail : null;
  const trail = useApi<Trail>(trailId ? `trails/${encodeURIComponent(trailId)}` : null);
  const course = view?.type === "course" ? trail.data?.courses.find(item => item.id === view.id) ?? null : null;

  return { place, trail, course };
}

function useMyLocation(say: (text: string) => void, onMove: (center: [number, number], minZoom: number) => void) {
  const [me, setMe] = useState<[number, number] | null>(null);
  const locate = () => {
    if (!navigator.geolocation) return say("이 브라우저에서는 내 위치를 쓸 수 없습니다.");
    navigator.geolocation.getCurrentPosition(({ coords }) => {
      const point: [number, number] = [coords.longitude, coords.latitude];
      setMe(point);
      onMove(point, 11);
    }, () => say("내 위치를 알 수 없습니다. 브라우저의 위치 권한을 확인해 주세요."), { timeout: 10_000, maximumAge: 60_000 });
  };
  return { me, locate };
}

/** 지도 위에 겹쳐 연 것과 그것을 여닫는 일. */
function useViews() {
  const [views, setViews] = useState<View[]>([]);
  const [viewport, setViewport] = useState(0);
  const [sort, setSort] = useState<Sort>("start");
  const [asked, setAsked] = useState<Ask>({ turn: 0, minZoom: 12 });
  const view = views.at(-1);
  const move = useCallback((center: [number, number] | undefined, minZoom: number) => setAsked(({ turn }) => ({ turn: turn + 1, center, minZoom })), []);
  const change = useCallback((next: (list: View[]) => View[], minZoom = 0) => { setViews(next); move(undefined, minZoom); }, [move]);
  const pop = useCallback(() => change(list => list.slice(0, -1)), [change]);
  const close = useCallback(() => change(() => []), [change]);

  // 주소로 받은 장소를 연다. 서버가 만든 첫 화면에는 주소가 없어 브라우저에서 읽는다.
  useEffect(() => {
    setViews(viewsFromQuery(window.location.search));
    const measure = () => setViewport(window.innerHeight);
    measure();
    window.addEventListener("resize", measure);
    return () => window.removeEventListener("resize", measure);
  }, []);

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
  return { view, views, viewport, sort, setSort, asked, move, start, push, pop, close, onSelect, onCourse, toCourse };
}

function Notice({ notice, onClose }: { notice: { id: number; text: string }; onClose: () => void }) {
  if (!notice.text) return null;
  return <Toast.Root key={notice.id} className="toast" onOpenChange={open => { if (!open) onClose(); }}><Toast.Description>{notice.text}</Toast.Description></Toast.Root>;
}

/** 처음 보이는 자리. 높이가 740px쯤인 작은 휴대폰에서는 제주가 시트에 가린다. */
const FIRST = { wide: { center: [127.9, 36.3], zoom: 7 }, low: { center: [127.8, 36], zoom: 5.5 }, narrow: { center: [127.75, 35.5], zoom: 5.95 } } satisfies Record<string, { center: [number, number]; zoom: number }>;

export function ForestApp() {
  const wide = useWide();
  const [kinds, setKinds] = useState<readonly Kind[]>(DEFAULT_KINDS);
  const [seen, setSeen] = useState<Seen | null>(null);
  const [expanded, setExpanded] = useState(false);
  const [query, setQuery] = useState("");
  const [searchKey, setSearchKey] = useState(0);
  const [notice, setNotice] = useState({ id: 0, text: "" });
  const searching = query.length > 0;
  const say = useCallback((text: string) => setNotice(last => ({ id: last.id + 1, text })), []);
  const { view, views, viewport, sort, setSort, asked, move, start, push, pop, close, onSelect, onCourse, toCourse } = useViews();
  const { me, locate } = useMyLocation(say, move);
  const { map, data, rows } = useMapList(seen, kinds, me);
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

  const { frame, onMeasure } = useFrame();
  const { sheet, cover } = sheetsOf(wide, data?.truncated === false, Boolean(view), viewport, frame);
  const share = (title: string) => shareUrl(title, say);
  // 상세를 연 채 다른 말로 찾으면 상세를 닫고 결과를 보여 준다.
  const onQuery = (next: string) => { if (next && view) close(); setQuery(next); };

  return <Toast.Provider swipeDirection="down" duration={4000}>
    <div className="shell" data-detail={view ? "" : undefined} style={{ "--sheet": `${sheet}px` } as React.CSSProperties}>
      <div className="panel">
        <TopBar {...{ query, searchKey, kinds }} chips={!view && (wide || !searching)} onQuery={onQuery} onClear={clearSearch} onKinds={setKinds} />
        <div className="panel-body">
          <HomeList {...{ map, data, kinds, seen, me, expanded, onMeasure }} hidden={Boolean(view) || searching} onExpand={setExpanded} onSelect={onSelect} onSources={() => push({ type: "sources" })} rows={rows} />
          {searching ? <Results found={found} query={query} hidden={Boolean(view)} onSelect={target => start(viewOf(target), 10.5)} /> : null}
          <DetailSheet open={Boolean(view)} onClose={pop} contentKey={view && viewKey(view)} dockedQuery={WIDE} className="detail">
            <DetailSheetHandle className="handle"><span /></DetailSheetHandle>
            {view ? <DetailContent {...{ view, place, trail, course, sources, sort }} deep={views.length > 1} onBack={pop} onClose={close}
              onSort={setSort} onCourse={onCourse} onPlace={target => push(viewOf(target))} onShare={share} /> : null}
          </DetailSheet>
          {views.slice(1).map((item, index) => <BackLayer key={index} onDismiss={pop} />)}
        </div>
      </div>
      <ForestMap data={data} zoom={seen?.zoom ?? 6} trail={trail.data} course={course} chosen={placeOf(place.data)} me={me}
        listInset={sheet} coverInset={cover} camera={camera} initial={FIRST[!wide ? "narrow" : viewport < 480 ? "low" : "wide"]} onMove={move} onSeen={setSeen} onSelect={onSelect} onCourse={onCourse}>
        <button type="button" className="locate" aria-label="내 위치로" onClick={locate}><LocateFixedIcon aria-hidden="true" /></button>
      </ForestMap>
    </div>
    <Notice notice={notice} onClose={() => setNotice(last => ({ ...last, text: "" }))} />
    <Toast.Viewport className="toast-viewport" label="알림 ({hotkey})" />
  </Toast.Provider>;
}

/** 상세 응답을 지도 표식의 모양으로 바꾼다. 좌표가 없으면 표식이 없다. */
function placeOf(detail: PlaceDetail | null): Place | null {
  if (detail?.longitude == null || detail.latitude == null) return null;
  return { id: detail.id, kind: detail.kind, icon: detail.icon, name: detail.name, longitude: detail.longitude, latitude: detail.latitude, caption: "" };
}
