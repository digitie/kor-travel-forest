"use client";

import { useLayoutEffect, useRef, type ReactNode, type RefObject } from "react";
import { CalendarCheckIcon, ChevronLeftIcon, NavigationIcon, Share2Icon } from "lucide-react";
import { Button } from "@kor-travel/ui/button";
import { DetailSheetBody, DetailSheetClose, DetailSheetHeader, DetailSheetTitle } from "@kor-travel/ui/detail-sheet";
import { MapFacts, MapRows } from "@kor-travel/ui/map-shell";
import { RequestIdNote } from "@kor-travel/ui/request-id-note";

import { ApiError, requestIdOf, type Course, type Found, type Loaded, type ParkLink, type PlaceDetail, type SourceState, type Trail } from "@/lib/api";
import { bookingName, climb, controlText, courseLine, courseSubtitle, courseTitle, courseWarning, dateText, directionsUrl, km, oldSourceNote, scaleOf, sortCourses, sortsOf, sourceText, type Sort } from "@/lib/format";
import { PlaceRow } from "./place-row";
import { ControlNotices, FoldedSection, LinkRow, Sections, Shortened, type Folds } from "./sections";
import { BigProfile, SmallProfile } from "./profile";
import type { View } from "@/lib/views";

/** 손가락으로 누를 수 있는 48px의 둥근 단추. 채운 단추는 한 화면에 하나만 둔다. */
const BUTTON = "h-12 gap-2 rounded-full px-3.5 text-sm font-semibold [&_svg]:size-[18px]";
const TONAL = `${BUTTON} border-transparent bg-surface-subtle hover:bg-surface-muted`;

/** 상세마다 내려 읽던 자리. 위에 연 상세를 닫으면 그 자리로 돌아온다. */
export type Reading = { tops: RefObject<Map<string, number>>; id: string };
type Common = { reading: Reading; folds: Folds; deep: boolean; onBack: () => void; onClose: () => void };

/** 공용 본문은 내용이 바뀌면 맨 위로 올린다. 그 뒤에 읽던 자리를 되살린다. */
function Body({ reading: { tops, id }, children }: Pick<Common, "reading"> & { children: ReactNode }) {
  const body = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const top = tops.current.get(id);
    if (top && body.current) body.current.scrollTop = top;
  }, [tops, id]);
  return <DetailSheetBody ref={body} onScroll={event => { tops.current.set(id, event.currentTarget.scrollTop); }}>{children}</DetailSheetBody>;
}

function Head({ children, deep, onBack, onClose }: Omit<Common, "reading" | "folds"> & { children: ReactNode }) {
  return <DetailSheetHeader data-sheet-grab="">
    {deep ? <button type="button" className="back" aria-label="뒤로" onClick={onBack}><ChevronLeftIcon aria-hidden="true" /></button> : null}
    <div>{children}</div>
    <DetailSheetClose title="닫기" onClick={event => { event.preventDefault(); onClose(); }} />
  </DetailSheetHeader>;
}

const Foot = ({ children }: { children: ReactNode }) => <p className="kt-map-shell-foot" style={{ paddingBlock: 9 }}><span>{children}</span></p>;

/** 아직 못 받았거나 받지 못한 상세. 제목은 늘 있어야 초점을 받은 창이 무엇인지 읽힌다. */
export function Pending({ loaded, name, ...common }: Common & { loaded: Loaded<unknown>; name: string }) {
  const missing = loaded.error instanceof ApiError && [404, 422].includes(loaded.error.status);
  const failed = loaded.error && !missing;
  const reported = failed && requestIdOf(loaded.error);
  return <>
    <Head {...common}><DetailSheetTitle>{missing ? "찾을 수 없습니다" : name}</DetailSheetTitle></Head>
    <DetailSheetBody><div className="kt-map-state" role={loaded.error ? "alert" : "status"}>
      <p>{missing ? "주소가 바뀌었거나 없는 장소입니다." : failed ? "자료를 받지 못했습니다." : "불러오는 중입니다."}</p>
      {reported ? <RequestIdNote id={reported} /> : null}
      {failed ? <Button variant="outline" className={TONAL} onClick={loaded.retry}>다시 시도</Button> : null}
    </div></DetailSheetBody>
  </>;
}

/** 장소 번호로 여는 상세. 산은 이름이 번호라 따로 연다. */
const placeView = (id: string): View => ({ type: "place", id });
const ParkRow = ({ park, onOpen }: { park: ParkLink; onOpen: (view: View) => void }) =>
  <LinkRow kind="park" title={park.name} line={park.control_count ? `${controlText(park.control_count, "")}, 공원 탐방로` : "공원 소개, 통제 공지와 이력, 탐방로"} onOpen={() => onOpen(placeView(park.id))} />;

/** 장소에 붙인 새 자료. 통제 공지, 탐방로, 이용 안내와 소개, 국립공원 순서다. */
function Attached({ place, folds, onOpen }: { place: PlaceDetail; folds: Folds; onOpen: (view: View) => void }) {
  const { park, controls, trails, sections, icon } = place;
  return <>
    {/* 통제 자료는 국립공원과 공단 탐방로에만 붙는다. 못 받았으면 못 받았다고 적는다. */}
    {controls || ["national", "path"].includes(icon) ? <ControlNotices controls={controls} folds={folds} park={park} onPark={park ? () => onOpen(placeView(park.id)) : undefined} /> : null}
    {trails.length ? <section>
      <h3 className="kt-map-section">탐방로</h3>
      <Shortened folds={folds} name="trails" items={trails} unit="탐방로">{items => <MapRows>{items.map(trail =>
        <LinkRow key={trail.id} kind="trail" title={trail.name} line={controlText(trail.control_count, trail.length_meters === null ? "" : km(trail.length_meters))} onOpen={() => onOpen(placeView(trail.id))} />)}</MapRows>}</Shortened>
    </section> : null}
    <Sections sections={sections} folds={folds} />
    {park && !controls?.park_only_count ? <MapRows><ParkRow park={park} onOpen={onOpen} /></MapRows> : null}
  </>;
}

function factsOf(place: PlaceDetail): [string, ReactNode][] {
  return [
    ...place.address ? [["주소", place.address] as [string, ReactNode]] : [],
    ...place.phone_number ? [["전화", <a key="phone" href={`tel:${place.phone_number.replace(/[^\d+]/g, "")}`}>{place.phone_number}</a>] as [string, ReactNode]] : [],
    ...place.operating_status ? [["상태", place.operating_status] as [string, ReactNode]] : [],
    ...place.facts.map(({ label, value }) => [label, value] as [string, ReactNode]),
  ];
}

/** 좌표가 어디서 왔는지. 원천이 준 좌표이면 적지 않는다. */
const locationNote = ({ location_source, longitude, address }: PlaceDetail) => location_source === "address" ? "주소로 찾은 위치입니다."
  : longitude !== null ? null : address ? "주소만 있는 자료라 지도에는 표시하지 않습니다." : "위치를 알 수 없어 지도에는 표시하지 않습니다.";

export function PlaceDetails({ place, onPlace, onOpen, onShare, ...common }: Common & { place: PlaceDetail; onPlace: (place: Found) => void; onOpen: (view: View) => void; onShare: (name: string) => void }) {
  const note = oldSourceNote(place.source), location = locationNote(place);
  const booking = place.retired_at ? null : place.homepage_url;
  const facts = factsOf(place);
  return <>
    <Head {...common}>
      <span className="kt-map-tag">{place.label}</span>{place.retired_at ? <> <span className="kt-map-tag" data-closed>종료된 장소</span></> : null}
      <DetailSheetTitle>{place.name}</DetailSheetTitle>
    </Head>
    <Body reading={common.reading}>
      <div className="kt-map-actions">
        {booking ? <Button asChild className={BUTTON}><a href={booking} target="_blank" rel="noopener noreferrer"><CalendarCheckIcon aria-hidden="true" />{bookingName(booking)}</a></Button> : null}
        {place.latitude != null && place.longitude != null ? <Button asChild {...(booking ? { variant: "outline", className: TONAL } : { className: BUTTON })}><a href={directionsUrl(place.name, place.latitude, place.longitude)} target="_blank" rel="noopener noreferrer"><NavigationIcon aria-hidden="true" />길찾기</a></Button> : null}
        <Button variant="outline" className={TONAL} onClick={() => onShare(place.name)}><Share2Icon aria-hidden="true" />공유</Button>
      </div>
      {facts.length ? <MapFacts items={facts} /> : null}
      {location ? <p className="note">{location}</p> : null}
      {place.retired_at ? <p className="note">원천 자료에서 사라진 장소입니다. 마지막으로 받은 내용을 보여 줍니다.</p> : note ? <p className="note">{note}</p> : null}
      <Attached place={place} folds={common.folds} onOpen={onOpen} />
      {place.nearby_trails.length ? <>
        <h3 className="kt-map-section">가까운 산길</h3>
        <MapRows>{place.nearby_trails.map(trail => <PlaceRow key={trail.id} place={trail} meters={trail.distance_meters} onSelect={onPlace} />)}</MapRows>
      </> : null}
    </Body>
    <Foot>{sourceText(place.source)}</Foot>
  </>;
}

function CourseRows({ trail, courses, onCourse }: { trail: Trail; courses: Course[]; onCourse: (id: string) => void }) {
  const scale = scaleOf(trail.courses);
  return <MapRows>{courses.map(course => <li key={course.id}><button type="button" className="course" onClick={() => onCourse(course.id)}>
    <strong>{courseTitle(trail, course)}</strong><span className="kt-map-quiet">{courseLine(course)}</span><SmallProfile course={course} scale={scale} />
  </button></li>)}</MapRows>;
}

export function TrailDetails({ trail, sort, onSort, onCourse, onOpen, ...common }: Common & { onOpen: (view: View) => void; trail: Trail; sort: Sort; onSort: (sort: Sort) => void; onCourse: (id: string) => void }) {
  const note = oldSourceNote(trail.source);
  return <>
    <Head {...common}>
      <DetailSheetTitle>{trail.name} <small>산길 {trail.courses.length}개</small></DetailSheetTitle>
      <fieldset className="sorts"><legend className="sr-only">산길 순서</legend>{sortsOf(trail).map(({ value, name }) =>
        <label key={value}><input type="radio" name="sort" value={value} checked={sort === value} onChange={() => onSort(value)} />{name}</label>)}</fieldset>
    </Head>
    <Body reading={common.reading}>
      {trail.park ? <MapRows><ParkRow park={trail.park} onOpen={onOpen} /></MapRows> : null}
      {trail.sections.map(section => <FoldedSection key={section.key} section={section} folds={common.folds} />)}
      {trail.park || trail.sections.length ? <h3 className="kt-map-section first-list">산길</h3> : null}
      <CourseRows trail={trail} courses={sortCourses(trail, sort)} onCourse={onCourse} />{note ? <p className="note">{note}</p> : null}</Body>
    <Foot>{sourceText(trail.source)}</Foot>
  </>;
}

export function CourseDetails({ trail, course, sort, onCourse, onShare, ...common }: Common & { trail: Trail; course: Course; sort: Sort; onCourse: (id: string) => void; onShare: (name: string) => void }) {
  const [longitude, latitude] = course.lines[0][0];
  const title = courseTitle(trail, course);
  const others = sortCourses(trail, sort).filter(other => other.id !== course.id);
  const numbers = [["길이", km(course.length_meters)], ...climb(course), ...course.highest_meters == null ? [] : [["가장 높은 곳", `${course.highest_meters.toLocaleString()}m`]],
    course.is_loop ? ["돌아오는 길", "원점"] : ["끝나는 곳", "다른 곳"]];
  return <>
    <Head {...common}>
      <DetailSheetTitle>{title}</DetailSheetTitle>
      <p className="kt-map-quiet">{courseSubtitle(trail, course)}</p>
    </Head>
    <Body reading={common.reading}>
      <dl className="numbers">{numbers.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
      <BigProfile course={course} />
      <div className="kt-map-actions">
        <Button asChild className={BUTTON}><a href={directionsUrl(title, latitude, longitude)} target="_blank" rel="noopener noreferrer"><NavigationIcon aria-hidden="true" />출발지 길찾기</a></Button>
        <Button variant="outline" className={TONAL} onClick={() => onShare(`${trail.name} ${title}`)}><Share2Icon aria-hidden="true" />공유</Button>
      </div>
      <p className="note" style={{ paddingTop: 0 }}>{[oldSourceNote(trail.source), courseWarning(trail, course)].filter(Boolean).join(" ")}</p>
      <Sections sections={course.sections} folds={common.folds} />
      {others.length ? <><h3 className="kt-map-section">다른 길</h3><CourseRows trail={trail} courses={others} onCourse={onCourse} /></> : null}
    </Body>
    <Foot>{sourceText(trail.source)}</Foot>
  </>;
}

export function SourceDetails({ sources, ...common }: Common & { sources: SourceState[] }) {
  return <>
    <Head {...common}><DetailSheetTitle>자료 출처</DetailSheetTitle></Head>
    <Body reading={common.reading}>
      <ul className="sources">{sources.map((source, index) => <li key={source.title}>
        {source.group !== sources[index - 1]?.group ? <h3 className="kt-map-section source-group">{source.group}</h3> : null}
        <a href={source.url} target="_blank" rel="noopener noreferrer">{source.title}</a>
        <p className="kt-map-quiet">{source.attribution}{source.reference_date ? `, ${dateText(source.reference_date)} 기준` : ""}{source.collected_at ? `, ${dateText(source.collected_at)} 받음` : ""}</p>
      </li>)}</ul>
      <p className="note" style={{ paddingBottom: 18 }}>배경 지도는 국토교통부 공간정보 오픈플랫폼(브이월드)입니다. 내 위치는 이 기기에서만 쓰고 보내지 않습니다.</p>
    </Body>
  </>;
}
