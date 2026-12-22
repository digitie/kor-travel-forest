"use client";

import dynamic from "next/dynamic";
import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { LocateFixedIcon, SearchIcon, XIcon } from "lucide-react";
import { Toast } from "@kor-travel/toast";
import { useBackDismiss } from "@kor-travel/ui/back-dismiss";
import { DetailSheet, DetailSheetHandle } from "@kor-travel/ui/detail-sheet";
import { MapStatusOverlay } from "@kor-travel/ui/map-engine";
import { useImeSearch } from "@kor-travel/ui/use-ime-search";

import { useApi, type Kind, type MapData, type Place, type PlaceDetail, type SearchResult, type SourceState, type Trail } from "@/lib/api";
import { boundsOf, byDistance, countText, courseTitle, DEFAULT_KINDS, KINDS, kindColor, RESTROOM_MIN_ZOOM, type Sort } from "@/lib/format";
import { queryOf, viewKey, viewsFromQuery, type View } from "@/lib/views";
import { CourseDetails, Pending, PlaceDetails, SourceDetails, TrailDetails } from "./details";
import type { Camera, Seen } from "./forest-map";
import { PlaceRow } from "./place-row";

const ForestMap = dynamic(() => import("./forest-map"), { ssr: false, loading: () => <div className="map"><MapStatusOverlay state="loading" /></div> });

const WIDE = "(min-width: 64rem)";
/** 아래 시트의 높이. 보여 줄 목록이 없으면 지도를 더 보여 준다. globals.css의 `--sheet`로 넘긴다. */
const SHEET = 264, SHORT_SHEET = 132;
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

export function ForestApp() {
  const wide = useWide();
  const [kinds, setKinds] = useState<readonly Kind[]>(DEFAULT_KINDS);
  const [seen, setSeen] = useState<Seen | null>(null);
  const [views, setViews] = useState<View[]>([]);
  const [expanded, setExpanded] = useState(false);
  const [query, setQuery] = useState("");
  const [searchKey, setSearchKey] = useState(0);
  const [sort, setSort] = useState<Sort>("start");
  const [me, setMe] = useState<[number, number] | null>(null);
  const [goTo, setGoTo] = useState<Camera | null>(null);
  const [notice, setNotice] = useState({ id: 0, text: "" });
  const [viewport, setViewport] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  const minZoom = useRef(12);
  const ready = useRef(false);
  const refocus = useRef(false);
  const searching = query.length > 1;
  const say = useCallback((text: string) => setNotice(last => ({ id: last.id + 1, text })), []);

  const view = views.at(-1);
  const pop = useCallback(() => setViews(list => list.slice(0, -1)), []);
  const close = useCallback(() => setViews([]), []);

  // 주소로 받은 장소를 연다. 서버가 만든 첫 화면에는 주소가 없어 브라우저에서 읽는다.
  useEffect(() => {
    ready.current = true;
    setViews(viewsFromQuery(window.location.search));
    const measure = () => setViewport(window.innerHeight);
    measure();
    window.addEventListener("resize", measure);
    return () => window.removeEventListener("resize", measure);
  }, []);

  const mapPath = seen && kinds.length
    ? `map?bbox=${seen.bbox}&zoom=${seen.zoom.toFixed(1)}${kinds.map(kind => `&kinds=${kind}`).join("")}` : null;
  const map = useApi<MapData>(mapPath, true);
  const found = useApi<SearchResult>(searching ? `search?q=${encodeURIComponent(query)}` : null, true);
  const place = useApi<PlaceDetail>(view?.type === "place" ? `places/${encodeURIComponent(view.id)}` : null);
  const trailId = view?.type === "trail" ? view.id : view?.type === "course" ? view.trail : null;
  const trail = useApi<Trail>(trailId ? `trails/${encodeURIComponent(trailId)}` : null);
  const sources = useApi<{ items: SourceState[] }>("sources");
  const course = view?.type === "course" ? trail.data?.courses.find(item => item.id === view.id) ?? null : null;

  // 산길 코스의 장소 번호로 열면(저장된 여행의 링크) 그 산의 코스 화면으로 바꾼다.
  const courseTrail = place.data?.trail_id;
  useEffect(() => {
    if (!courseTrail) return;
    setViews(list => {
      const top = list.at(-1);
      return top?.type === "place" ? [...list.slice(0, -1), { type: "trail", id: courseTrail }, { type: "course", id: top.id, trail: courseTrail }] : list;
    });
  }, [courseTrail]);

  const name = view?.type === "place" ? place.data?.name : view?.type === "trail" ? trail.data?.name
    : course && trail.data ? `${trail.data.name} ${courseTitle(trail.data, course)}` : null;
  useEffect(() => {
    if (!ready.current) return;
    document.title = name ? `${name} | ${TITLE}` : TITLE;
    const next = `${window.location.pathname}${queryOf(view)}`;
    if (next !== window.location.pathname + window.location.search) window.history.replaceState(window.history.state, "", next);
  }, [name, view]);

  const camera = useMemo<Camera | null>(() => {
    const detail = place.data;
    if (view?.type === "place" && detail?.longitude != null && detail.latitude != null)
      return { id: viewKey(view), center: [detail.longitude, detail.latitude], minZoom: minZoom.current };
    if (view?.type === "trail" && trail.data?.courses.length) return { id: viewKey(view), bounds: boundsOf(trail.data.courses.flatMap(item => item.lines)) };
    if (view?.type === "course" && course) return { id: viewKey(view), bounds: boundsOf(course.lines) };
    return goTo;
  }, [view, place.data, trail.data, course, goTo]);

  const viewOf = (target: Place): View => target.kind === "trail" ? { type: "trail", id: target.id } : { type: "place", id: target.id };
  const start = (next: View, zoom: number) => { minZoom.current = zoom; setSort("start"); setViews([next]); };
  const push = (next: View) => setViews(list => [...list, next]);
  const onSelect = useCallback((target: Place) => {
    minZoom.current = 0;
    // 산길을 보다가 누른 안내소는 산길 위에 연다. 뒤로 가면 산길로 돌아온다.
    setViews(list => list.some(item => item.type === "trail") ? [...list, viewOf(target)] : [viewOf(target)]);
  }, []);
  const onCourse = useCallback((id: string) => setViews(list => {
    const top = list.at(-1);
    if (top?.type === "course") return [...list.slice(0, -1), { ...top, id }];
    return top?.type === "trail" ? [...list, { type: "course", id, trail: top.id }] : list;
  }), []);

  const search = useImeSearch({ value: query, resetKey: searchKey, normalize: value => value.trim(), onCommit: setQuery });
  const clearSearch = useCallback(() => { setQuery(""); setSearchKey(value => value + 1); }, []);
  // 지우면 입력칸을 새로 만든다. 지우기 단추로 지웠을 때는 새 입력칸에서 이어 쓰게 한다.
  useEffect(() => { if (refocus.current) { refocus.current = false; input.current?.focus(); } }, [searchKey]);
  // 뒤로 가기는 상세, 검색 결과, 펼친 목록, 지도 순서로 닫는다.
  useBackDismiss({ open: expanded && !wide, onDismiss: () => setExpanded(false) });
  useBackDismiss({ open: searching, onDismiss: clearSearch });

  const toggle = (kind: Kind) => setKinds(list => list.includes(kind) ? list.filter(item => item !== kind) : KINDS.flatMap(item => item.kind === kind || list.includes(item.kind) ? [item.kind] : []));
  const data = kinds.length ? map.data : null;
  const counts = data ? countText(data.counts) : "";
  const rows = useMemo(() => {
    if (!data || data.truncated || !seen) return [];
    return byDistance(data.items, me ? { longitude: me[0], latitude: me[1] } : seen.center);
  }, [data, seen, me]);
  const restroomHidden = kinds.includes("restroom") && seen !== null && seen.zoom < RESTROOM_MIN_ZOOM;

  const summary = !kinds.length ? "종류를 골라 주세요."
    : map.error ? "자료를 받지 못했습니다."
    : !data ? "불러오는 중입니다."
    : counts || "이 화면에는 없습니다. 지도를 옮기거나 넓혀 보세요.";
  const short = !rows.length;
  const sheet = wide ? 0 : short ? SHORT_SHEET : SHEET;
  const cover = wide ? 0 : view ? Math.min(500, Math.round(viewport * .58)) : sheet;

  const locate = () => {
    if (!navigator.geolocation) return say("이 브라우저에서는 내 위치를 쓸 수 없습니다.");
    navigator.geolocation.getCurrentPosition(({ coords }) => {
      const point: [number, number] = [coords.longitude, coords.latitude];
      setMe(point);
      setGoTo({ id: `me:${Date.now()}`, center: point, minZoom: 11 });
    }, () => say("내 위치를 알 수 없습니다. 브라우저의 위치 권한을 확인해 주세요."), { timeout: 10_000, maximumAge: 60_000 });
  };
  const share = async (title: string) => {
    const url = window.location.href;
    try {
      if (navigator.share) await navigator.share({ title, url });
      else { await navigator.clipboard.writeText(url); say("주소를 복사했습니다."); }
    } catch (error) {
      if ((error as Error).name !== "AbortError") say("공유하지 못했습니다. 주소창의 주소를 복사해 주세요.");
    }
  };

  const common = { deep: views.length > 1, onBack: pop, onClose: close };

  return <Toast.Provider swipeDirection="down" duration={4000}>
    <div className="shell" data-detail={view ? "" : undefined} style={{ "--sheet": `${sheet}px` } as React.CSSProperties}>
      <div className="panel">
        <header className="top">
          <h1 className="brand"><svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 2 5 11h3l-4 6h6v5h4v-5h6l-4-6h3z" /></svg>{TITLE}</h1>
          <search className="search">
            <SearchIcon aria-hidden="true" />
            <input key={search.inputKey} ref={input} type="search" aria-label="산, 숲, 지역 이름으로 찾기" placeholder="산, 숲, 지역 이름" autoComplete="off" enterKeyHint="search" maxLength={40} {...search.inputProps} />
            {search.inputProps.value ? <button type="button" aria-label="검색 지우기" onClick={() => { refocus.current = true; clearSearch(); }}><XIcon aria-hidden="true" /></button> : null}
          </search>
          {searching && !wide || view ? null : <div className="chips" role="group" aria-label="지도에 보일 종류">{KINDS.map(({ kind, name: label }) =>
            <button key={kind} type="button" className="chip" aria-pressed={kinds.includes(kind)} style={kindColor(kind)} onClick={() => toggle(kind)}><i className="dot" aria-hidden="true" />{label}</button>)}</div>}
        </header>
        <div className="panel-body">
          <section className="home" aria-label="이 화면의 장소" data-expanded={expanded} inert={Boolean(view) || searching}>
            <Handle expanded={expanded} onChange={setExpanded} />
            <div className="home-head">
              <h2>이 화면</h2>
              <p className="quiet" role="status">{summary}</p>
              {data?.truncated ? <p className="quiet">확대하면 목록이 나옵니다.</p> : null}
              {restroomHidden ? <p className="quiet">화장실은 더 확대하면 나옵니다.</p> : null}
              {map.error ? <button type="button" className="tag" onClick={map.retry}>다시 시도</button> : null}
            </div>
            {/* 줄 수가 많아도 지도에 보이는 수만큼 모두 낸다. 화면 밖의 줄은 브라우저가 그리지 않는다. */}
            <div className="scroll">
              {rows.length ? <><p className="sr-only">{me ? "내 위치" : "지도 가운데"}에서 가까운 순서입니다.</p>
                <ul className="rows">{rows.map(({ item, meters }) => <PlaceRow key={item.id} place={item} meters={meters} onSelect={onSelect} />)}</ul></> : null}
            </div>
            <div className="foot"><span>출처 산림청, 국립공원공단, 한국등산·트레킹지원센터 등</span><button type="button" aria-label="자료 출처 모두 보기" onClick={() => push({ type: "sources" })}>모두 보기</button></div>
          </section>
          {searching ? <section className="results" aria-label="검색 결과" inert={Boolean(view)}>
            <p className="quiet" role="status">{found.error ? "검색하지 못했습니다." : !found.data || found.loading ? "찾는 중입니다." : found.data.items.length
              ? `${found.data.items.length}곳${found.data.truncated ? "까지 보여 줍니다. 이름을 더 적어 보세요." : ""}` : `'${query}'에 맞는 곳이 없습니다.`}</p>
            <div className="scroll"><ul className="rows">{found.data?.items.map(item => <PlaceRow key={item.id} place={item} onSelect={target => start(viewOf(target), 10.5)} />)}</ul></div>
          </section> : null}
          <DetailSheet open={Boolean(view)} onClose={pop} contentKey={view && viewKey(view)} dockedQuery={WIDE} className="detail">
            <DetailSheetHandle className="handle"><span /></DetailSheetHandle>
            {view?.type === "place" ? place.data
              ? <PlaceDetails {...common} place={place.data} onPlace={target => push(viewOf(target))} onShare={share} />
              : <Pending {...common} loaded={place} name="장소" /> : null}
            {view?.type === "trail" ? trail.data
              ? <TrailDetails {...common} trail={trail.data} sort={sort} onSort={setSort} onCourse={onCourse} />
              : <Pending {...common} loaded={trail} name={view.id} /> : null}
            {view?.type === "course" ? trail.data && course
              ? <CourseDetails {...common} trail={trail.data} course={course} sort={sort} onCourse={onCourse} onShare={share} />
              : <Pending {...common} loaded={trail.data ? { ...trail, error: null } : trail} name={view.trail} /> : null}
            {view?.type === "sources" ? sources.data
              ? <SourceDetails {...common} sources={sources.data.items} />
              : <Pending {...common} loaded={sources} name="자료 출처" /> : null}
          </DetailSheet>
          {views.slice(1).map((item, index) => <BackLayer key={index} onDismiss={pop} />)}
        </div>
      </div>
      <ForestMap data={data} zoom={seen?.zoom ?? 6} trail={trailId ? trail.data : null} course={course} chosen={view?.type === "place" ? placeOf(place.data) : null} me={me}
        listInset={sheet} coverInset={cover} camera={camera} initial={{ center: wide ? [127.9, 36.3] : [127.75, 35.6], zoom: wide ? 7 : 6.1 }} onSeen={setSeen} onSelect={onSelect} onCourse={onCourse}>
        <button type="button" className="locate" aria-label="내 위치로" onClick={locate}><LocateFixedIcon aria-hidden="true" /></button>
      </ForestMap>
    </div>
    {notice.text ? <Toast.Root key={notice.id} className="toast" onOpenChange={open => { if (!open) setNotice(last => ({ ...last, text: "" })); }}><Toast.Description>{notice.text}</Toast.Description></Toast.Root> : null}
    <Toast.Viewport className="toast-viewport" label="알림 ({hotkey})" />
  </Toast.Provider>;
}

/** 상세 응답을 지도 표식의 모양으로 바꾼다. 좌표가 없으면 표식이 없다. */
function placeOf(detail: PlaceDetail | null): Place | null {
  if (detail?.longitude == null || detail.latitude == null) return null;
  return { id: detail.id, kind: detail.kind, icon: detail.icon, name: detail.name, longitude: detail.longitude, latitude: detail.latitude, caption: "" };
}
