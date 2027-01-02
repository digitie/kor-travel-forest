"use client";

import { useState, type ReactNode, type RefObject } from "react";
import { ChevronDownIcon, ChevronRightIcon, ExternalLinkIcon } from "lucide-react";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@kor-travel/ui/collapsible";
import { MapDot, MapFacts, MapRow, MapRows } from "@kor-travel/ui/map-shell";

import type { AttachedSource, Control, Controls, Kind, Section } from "@/lib/api";
import { attachedSourceText, CONTROL_GROUPS, controlYears, kindColor } from "@/lib/format";

/** 상세마다 펼쳐 둔 줄. 위에 연 상세를 닫고 돌아와도 펼친 채라야 읽던 자리가 맞는다. */
export type Folds = { opened: RefObject<Set<string>>; id: string };

/** 화면의 보기만 바꾸므로 뒤로 가기로 되돌리지 않는다. */
function useFold({ opened, id }: Folds, name: string) {
  const key = `${id}:${name}`;
  const [open, setOpen] = useState(() => opened.current.has(key));
  const change = (next: boolean) => { if (next) opened.current.add(key); else opened.current.delete(key); setOpen(next); };
  return [open, change] as const;
}

/** 누르면 아래로 펼치는 한 줄. */
export function Fold({ folds, name, title, line, children }: { folds: Folds; name: string; title: string; line?: string; children: ReactNode }) {
  const [open, setOpen] = useFold(folds, name);
  return <Collapsible open={open} onOpenChange={setOpen}>
    <CollapsibleTrigger className="fold"><strong>{title}</strong>{line ? <span className="kt-map-quiet">{line}</span> : null}<ChevronDownIcon aria-hidden="true" /></CollapsibleTrigger>
    <CollapsibleContent>{children}</CollapsibleContent>
  </Collapsible>;
}

const SourceLine = ({ source }: { source: AttachedSource }) => <p className="source-line">{attachedSourceText(source)}</p>;

/** 이보다 긴 글은 세 줄만 보이고 접는다. */
const LONG_TEXT = 110;
function Introduction({ folds, name, children }: { folds: Folds; name: string; children: string }) {
  const [all, setAll] = useFold(folds, name);
  const long = children.length > LONG_TEXT;
  return <div className="intro"><p data-clamp={long && !all ? "" : undefined}>{children}</p>
    {long ? <button type="button" aria-expanded={all} onClick={() => setAll(!all)}>{all ? "접기" : "더 보기"}</button> : null}</div>;
}

/** 앞의 몇 줄만 보이고 나머지는 단추로 편다. */
export function Shortened<T>({ folds, name, items, shown = 3, unit, children }: { folds: Folds; name: string; items: readonly T[]; shown?: number; unit: string; children: (items: readonly T[]) => ReactNode }) {
  const [all, setAll] = useFold(folds, name);
  // 한 줄을 감추려고 단추 한 줄을 쓰지 않는다.
  const long = items.length > shown + 1;
  return <>{children(long && !all ? items.slice(0, shown) : items)}
    {long ? <button type="button" className="more" aria-expanded={all} onClick={() => setAll(!all)}>{all ? "접기" : `${unit} ${items.length - shown}개 더 보기`}</button> : null}</>;
}

/** 번호가 없는 줄의 key. 같은 통제가 두 번 적힌 자료도 있어 몇 번째인지를 더한다. */
function keyed<T>(items: readonly T[], text: (item: T) => string): { key: string; item: T }[] {
  const seen = new Map<string, number>();
  return items.map(item => {
    const name = text(item), times = seen.get(name) ?? 0;
    seen.set(name, times + 1);
    return { key: `${name}#${times}`, item };
  });
}

const Go = () => <ChevronRightIcon className="go" aria-hidden="true" />;
/** 다른 상세로 가는 줄. */
export const LinkRow = ({ kind, title, line, onOpen }: { kind: Kind; title: string; line: string; onOpen: () => void }) =>
  <MapRow mark={<MapDot color={kindColor(kind)} />} title={title} aside={<Go />} lines={[line]} onSelect={onOpen} />;

function SectionBody({ section, folds }: { section: Section; folds: Folds }) {
  return <>
    {section.text ? <Introduction folds={folds} name={`${section.key}:text`}>{section.text}</Introduction> : null}
    {section.facts.length ? <MapFacts items={section.facts.map(({ label, value }) => [label, value] as const)} /> : null}
    {section.rows.length ? <Shortened folds={folds} name={`${section.key}:rows`} items={section.rows} unit="나머지">{rows => <MapRows className="plain">{keyed(rows, row => `${row.title}|${row.line}|${row.aside}`).map(({ key, item: row }) =>
      <MapRow key={key} mark={null} title={row.title} aside={row.aside} lines={row.line ? [row.line] : []} />)}</MapRows>}</Shortened> : null}
    {section.note ? <p className="note">{section.note}</p> : null}
    <SourceLine source={section.source} />
  </>;
}

export function Sections({ sections, folds }: { sections: readonly Section[]; folds: Folds }) {
  return <>{sections.map(section => <section key={section.key}>
    <h3 className="kt-map-section">{section.title}</h3><SectionBody section={section} folds={folds} />
  </section>)}</>;
}

/** 산의 소개. 산길을 고르는 화면이라 한 줄로 접어 목록을 밀어내지 않는다. */
export const FoldedSection = ({ section, folds }: { section: Section; folds: Folds }) =>
  <Fold folds={folds} name={section.key} title={section.title} line={section.summary ?? undefined}><div className="folded"><SectionBody section={section} folds={folds} /></div></Fold>;

const ControlRows = ({ items }: { items: readonly Control[] }) => <ul className="controls">{keyed(items, item => `${item.name}|${item.line}`).map(({ key, item }) => <li key={key}>
  <strong>{item.name}</strong><span className="kt-map-quiet">{item.line}</span>
  {item.trail_unknown ? <span className="kt-map-tag" data-closed>어느 탐방로인지 확인하지 못함</span> : null}
</li>)}</ul>;

/** 통제 공지와 이력. 지금 통제하는지를 말하지 않는다. 그 뜻으로 읽히는 말(통제 중, 열림)을 쓰지 않는다. */
export function ControlNotices({ controls, folds, park, onPark }: { controls: Controls | null; folds: Folds; park: { name: string } | null; onPark?: () => void }) {
  const items = controls?.items ?? [], past = items.filter(item => item.timing === "past");
  return <section>
    <h3 className="kt-map-section">통제 공지와 이력</h3>
    <p className="note lead">{!controls ? "통제 자료를 아직 받지 못했습니다." : items.length ? "지금 통제하는지는 이 자료로 알 수 없습니다." : "받은 자료에 공지와 이력이 없습니다. 지금 통제하는지는 이 자료로 알 수 없습니다."} 가기 전에 국립공원공단 공지를 확인하세요.</p>
    <a className="outlink" href="https://www.knps.or.kr/" target="_blank" rel="noopener noreferrer">국립공원공단 공지 보기<ExternalLinkIcon aria-hidden="true" /></a>
    {CONTROL_GROUPS.map(({ timing, name }) => {
      const found = items.filter(item => item.timing === timing);
      return found.length ? <div key={timing}><h4 className="control-group">{name} <span>{found.length}</span></h4>
        <Shortened folds={folds} name={`controls:${timing}`} items={found} shown={5} unit="나머지">{shown => <ControlRows items={shown} />}</Shortened></div> : null;
    })}
    {controls && past.length ? <Fold folds={folds} name="controls:past" title={`지난 이력 ${(controls.total - controls.items.length + past.length).toLocaleString()}건`} line={controlYears(past)}>
      <Shortened folds={folds} name="controls:past:rows" items={past} shown={10} unit="나머지">{shown => <ControlRows items={shown} />}</Shortened>
      {controls.truncated ? <p className="note">오래된 이력은 줄였습니다.</p> : null}
    </Fold> : null}
    {park && onPark && controls?.park_only_count ? <MapRows className="plain"><MapRow mark={null} title={`${park.name} 공지 ${controls.park_only_count}건`} aside={<Go />} lines={["어느 탐방로인지 알 수 없어 공원에만 붙은 것"]} onSelect={onPark} /></MapRows> : null}
    {controls ? <SourceLine source={controls.source} /> : null}
  </section>;
}
