"use client";

import Link from "next/link";
import { FuelCertificationBadges } from "./fuel-certification";
import { fuelCertifications } from "@/lib/fuel-certification";
import { InfoButton } from "./info-button";
import { Anchor, BadgeCheck, Bus, ClockAlert, Fuel, Plane, TrainFront, Coffee, MapPin, ParkingCircle, Phone, Store, TriangleAlert, X } from "lucide-react";
import { useState, useId } from "react";
import { createPortal } from "react-dom";
import { FUEL_CHART_ORDER } from "@/lib/fuel-chart-model";
import { dateTime, forestGet, hasCoordinates, hasFuelPrice, money, serviceTime, type FerryTimetable, type FuelPrice, type Place } from "@/lib/journey";
import { collectionSourceLabel, fuelProductLabel, placeKindLabel, shortFuelProductLabel } from "@/lib/forest-presentation";
import { RailTimetables } from "./rail-timetables";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Field, FieldGroup, FieldLabel, FieldSet, FieldLegend } from "@/components/ui/field";
import { Checkbox } from "@/components/ui/checkbox";
import { Tabs, TabsList, TabsTrigger } from "@kor-travel/ui/tabs";
import { Badge } from "@/components/ui/badge";
import { EmptyState } from "@/components/empty-state";
import { FuelBrandIcon } from "./fuel-brand-icon";
import { StationAddressActions } from "./station-address-actions";
import { FuelStationPriceHistory } from "./fuel-station-history";
import { FuelProductGradeBadge, FuelStationPricePosition } from "./fuel-price-distribution";
import type { FuelProductGrade } from "@/lib/fuel-price-distribution";

// 장소 상세 안의 본문 링크(지도 보기·전화·공식 안내). 색에만 기대지 않도록 밑줄을 함께 쓴다.
const INLINE_LINK = "inline-flex items-center gap-1 text-left text-brand underline underline-offset-4";

export function PlaceIcon({ kind, brandCode, brandName }: { kind: string; brandCode?: string | null; brandName?: string | null }) {
  if (kind === "fuel_station") return <FuelBrandIcon code={brandCode} name={brandName} />;
  const Icon = ({ fuel_station: Fuel, rail_station: TrainFront, ferry_port: Anchor, airport: Plane, rest_area: Coffee, bus_terminal: Bus, highway_incident: TriangleAlert, public_parking_lot: ParkingCircle } as const)[kind as Place["kind"]] ?? MapPin;
  return <Icon size={18} aria-hidden="true" />;
}

function isOldFuelObservation(observedAt: string) {
  const instant = Date.parse(observedAt);
  return Number.isFinite(instant) && Date.now() - instant > 168 * 3600_000;
}

export function ViewSwitch({ value, onChange }: { value: "map" | "list"; onChange: (value: "map" | "list") => void }) {
  return <Tabs value={value} onValueChange={(next) => { if (next === "map" || next === "list") onChange(next); }}><TabsList aria-label="보기 방식">
    <TabsTrigger value="map" aria-label="지도">지도</TabsTrigger>
    <TabsTrigger value="list" aria-label="목록">목록</TabsTrigger>
  </TabsList></Tabs>;
}

export function MultiSearch({ label, query, onQuery, options, selected, onSelect, onInspect, max = 5, loading = false, scrollable = true }: {
  label: string; query: string; onQuery: (value: string) => void;
  options: { id: string; name: string; description?: string }[];
  selected: { id: string; name: string }[]; onSelect: (id: string) => void; onInspect?: (id: string) => void; max?: number; loading?: boolean; scrollable?: boolean;
}) {
  const id = useId();
  return <section className="multi-search flex min-w-0 flex-col gap-2">
    <FieldGroup><Field><FieldLabel htmlFor={id}>{label}</FieldLabel><Input id={id} type="search" value={query} onChange={(event) => onQuery(event.target.value)} placeholder="이름·지역으로 검색" autoComplete="off" /></Field></FieldGroup>
    {selected.length ? <div className="flex min-w-0 flex-wrap gap-2" aria-label="선택한 장소">{selected.map((item) => <Button className="max-w-full" variant="secondary" type="button" key={item.id} onClick={() => onSelect(item.id)} aria-label={`${item.name} 선택 해제`} title={item.name}><span className="min-w-0 truncate">{item.name}</span><X data-icon="inline-end" aria-hidden="true" /></Button>)}</div> : null}
    <p className="text-xs text-text-secondary" role="status">{loading ? "검색 중…" : `${options.length}개 결과 · ${selected.length}/${max}곳 선택`}</p>
    <FieldSet><FieldLegend className="sr-only">{label} 검색 결과</FieldLegend><FieldGroup className={scrollable ? "max-h-64 gap-2 overflow-y-auto" : "gap-2"}>{options.slice(0, 60).map((item) => {
      const checked = selected.some((value) => value.id === item.id);
      const disabled = max > 1 && selected.length >= max && !checked;
      return <Field orientation="horizontal" key={item.id} data-disabled={disabled} className="min-h-11">
        <Checkbox id={`${id}-${item.id}`} checked={checked} disabled={disabled} onCheckedChange={() => onSelect(item.id)} />
        <FieldLabel htmlFor={`${id}-${item.id}`} className="min-h-11 min-w-0 flex-1"><span className="flex min-w-0 flex-col gap-1"><strong>{item.name}</strong>{item.description ? <small className="text-xs text-text-secondary">{item.description}</small> : null}</span></FieldLabel>
        {onInspect ? <Button type="button" variant="outline" size="sm" className="shrink-0" aria-label={`${item.name} 상세 보기`} onClick={() => onInspect(item.id)}>상세</Button> : null}
      </Field>;
    })}</FieldGroup></FieldSet>
    {!loading && !options.length ? <EmptyState title="검색 결과가 없습니다. 다른 이름이나 지역을 입력해 주세요." /> : null}
    {options.length > 60 ? <p className="text-xs text-text-secondary">상위 60곳을 표시합니다. 검색어를 입력해 범위를 좁혀 주세요.</p> : null}
  </section>;
}

export type PublicFuelPriceControls = {
  onRefresh?: () => void; refreshing: boolean; products?: string[]; filterQuery?: string;
  activeProduct?: string; priceSummaryTarget?: HTMLDivElement | null;
  /** 가격 분포 버튼을 놓을 자리(30일 유가 제목 줄). */
  distributionTarget?: HTMLElement | null;
};

export function PlaceDetails({ place, showRailTimetable = true, showHeading = true, onShowMap, load, publicFuel }: { load?: typeof forestGet; place: Place; showRailTimetable?: boolean; showHeading?: boolean; onShowMap?: () => void; publicFuel?: PublicFuelPriceControls }) {
  const [distributionTarget, setDistributionTarget] = useState<HTMLElement | null>(null);
  return <div className="place-details grid min-w-0 gap-3 text-sm">
    <PlaceHeading place={place} showHeading={showHeading} certifications={!publicFuel} />
    {publicFuel && place.kind === "fuel_station" ? <StationAddressActions station={place} myHyundai /> : null}
    {publicFuel && place.kind === "fuel_station"
      ? <PublicFuelStationPrices key={place.id} place={place} controls={{ ...publicFuel, distributionTarget }} load={load} />
      : <PlacePrices place={place} />}
    {place.kind === "fuel_station" ? <FuelStationPriceHistory key={`${place.source}:${place.id}`} place={place} load={load} headingAction={publicFuel && <span ref={setDistributionTarget} className="fuel-history-action" />}>{publicFuel ? null : <PlaceContact place={place} onShowMap={onShowMap} />}</FuelStationPriceHistory> : <PlaceContact place={place} onShowMap={onShowMap} />}
    {place.kind === "rail_station" && showRailTimetable ? <RailTimetables placeIds={[place.id]} /> : null}
    {place.kind !== "fuel_station" ? <PlaceLocationEvidence place={place} /> : null}
    {place.kind !== "fuel_station" ? <p className="text-xs text-text-secondary">출처 {collectionSourceLabel(place.source)} · 기준정보 반영 {dateTime(place.updated_at)}</p> : null}
    {place.kind === "fuel_station" ? publicFuel ? <PublicFuelStationInfo place={place} /> : <StationAddressActions station={place} /> : null}
  </div>;
}

function PlaceHeading({ place, showHeading, certifications }: Pick<Parameters<typeof PlaceDetails>[0], "place" | "showHeading"> & { certifications: boolean }) {
  return <>
    {showHeading ? <><div className="flex items-center gap-2 text-xs font-medium text-brand"><PlaceIcon kind={place.kind} brandCode={place.brand_code} brandName={place.brand_name} /><span>{placeKindLabel(place.kind)}</span></div><h2 className="text-md leading-snug font-semibold text-text-primary">{place.name}</h2></> : null}
    {place.brand_name && (showHeading || place.kind !== "fuel_station") ? <p>{place.brand_name}</p> : null}
    {certifications && place.kind === "fuel_station" ? <FuelCertificationBadges place={place} /> : null}
    {place.line_names.length ? <div className="flex flex-wrap gap-2">{place.line_names.map((line) => <Badge variant="secondary" key={line}>{line}</Badge>)}</div> : null}
    {place.subtitle && place.kind !== "fuel_station" ? <p>{place.subtitle}</p> : null}
  </>;
}

function PublicFuelStationPrices({ place, controls, load }: { place: Place; controls: PublicFuelPriceControls; load?: typeof forestGet }) {
  const prices = place.prices?.filter(hasFuelPrice) ?? [];
  const byProduct = new Map(prices.map(row => [row.product_code, row]));
  const selected = controls.products ?? [];
  const hasPrice = (code: string) => byProduct.has(code);
  const product = controls.activeProduct ?? selected.find(hasPrice) ?? selected[0]
    ?? FUEL_CHART_ORDER.find(hasPrice) ?? prices[0]?.product_code;

  function renderPrices(grades: ReadonlyMap<string, FuelProductGrade> = new Map()) {
    const currentGrades = new Map([...grades].filter(([code, grade]) =>
      grade.scope === "sigungu" && grade.price === byProduct.get(code)?.price));
    return <>
      {controls.priceSummaryTarget && createPortal(
        <FuelPopupPriceSummary product={product} price={byProduct.get(product)} grade={currentGrades.get(product)} />,
        controls.priceSummaryTarget,
      )}
      <PublicFuelPlacePrices prices={prices} controls={controls} grades={currentGrades} />
    </>;
  }
  if (place.source !== "opinet_browser" || !load) return renderPrices();
  return <FuelStationPricePosition stationId={place.id} load={load} productCodes={[...byProduct.keys()]}
    selectedProducts={product ? [product] : []} filterQuery={controls.filterQuery} renderPrices={renderPrices} actionTarget={controls.distributionTarget} />;
}

function FuelPopupPriceSummary({ product, price, grade }: { product?: string; price?: FuelPrice; grade?: FuelProductGrade }) {
  const letter = grade?.sufficient ? grade.grade : null;
  return <p className="fuel-popup-price-summary">
    {product && <abbr title={fuelProductLabel(product)}>{shortFuelProductLabel(product)}</abbr>}{product && " "}
    {price ? `${price.price}원` : "가격 미제공"}{letter && ` (${letter})`}
  </p>;
}

function PublicFuelPlacePrices({ prices, controls, grades }: { prices: FuelPrice[]; controls: PublicFuelPriceControls; grades: ReadonlyMap<string, FuelProductGrade> }) {
  if (!prices.length) return <p className="text-xs text-text-secondary">등록된 유효 유가가 없습니다.</p>;
  const firstStale = prices.findIndex(price => isOldFuelObservation(price.observed_at));
  const graded = prices.length > 1 && grades.size > 0;
  return <dl className="price-grid fuel-current-prices public-fuel-current-prices" data-graded={graded || undefined}>
    {prices.map((price, index) => <div key={price.product_code}>
      <dt>{fuelProductLabel(price.product_code)}</dt>
      <dd>
        {money(price.price, "원/L")}
        {/* 여러 유종을 팔면 유종마다 시군구 안 등급 안내("A 저렴해요"). 한 유종이면 아래 등급 원이 같은 내용을 보인다. */}
        {graded && grades.has(price.product_code) ? <FuelProductGradeBadge grade={grades.get(price.product_code)!} /> : null}
        {isOldFuelObservation(price.observed_at) ? <span className="public-fuel-summary-stale" title={dateTime(price.observed_at)}>
          <ClockAlert size={14} aria-hidden="true" />오래됨
        </span> : null}
        <time className="sr-only" dateTime={price.observed_at}>관측 {dateTime(price.observed_at)}</time>
        {index === firstStale && controls.onRefresh ? <Button type="button" variant="outline" size="sm" loading={controls.refreshing}
          className="public-fuel-summary-refresh" onClick={controls.onRefresh}>업데이트</Button> : null}
      </dd>
    </div>)}
  </dl>;
}

function PlacePrices({ place }: { place: Place }) {
  const prices = place.kind === "fuel_station" ? place.prices?.filter(hasFuelPrice) : place.prices;
  return <>
    {prices?.length ? <>{place.kind !== "fuel_station" ? <span className="fuel-current-price-label text-xs text-text-secondary">최근 저장 가격</span> : null}<dl className={place.kind === "fuel_station" ? "price-grid fuel-current-prices" : "price-grid"}>{prices.map((price) => <div key={price.product_code}><dt>{fuelProductLabel(price.product_code)}{place.kind === "fuel_station" ? <InfoButton label={`${fuelProductLabel(price.product_code)} 가격 기준`}><p><time dateTime={price.observed_at}>관측 {dateTime(price.observed_at)}</time></p>{isOldFuelObservation(price.observed_at) ? <p>7일 이전 관측입니다. 현재 판매 가격과 다를 수 있습니다.</p> : null}</InfoButton> : null}</dt><dd>{money(price.price, "원/L")}</dd><small><time dateTime={price.observed_at}>관측 {dateTime(price.observed_at)}</time>{place.kind === "fuel_station" && isOldFuelObservation(price.observed_at) ? <span className="fuel-price-old">7일 이전 관측</span> : null}</small></div>)}</dl></> : place.kind === "fuel_station" ? <p className="text-xs text-text-secondary">등록된 유효 유가가 없습니다.</p> : null}
  </>;
}

function PlaceAddress({ place, onShowMap }: Pick<Parameters<typeof PlaceDetails>[0], "place" | "onShowMap">) {
  return place.address ? hasCoordinates(place) ? onShowMap
    ? <button type="button" className={INLINE_LINK} onClick={onShowMap}>{place.address} · 지도에서 보기</button>
    : <Link className={INLINE_LINK} href={`/${place.kind === "fuel_station" ? "fuel" : "map"}?longitude=${place.longitude}&latitude=${place.latitude}`}>{place.address} · 지도에서 보기</Link>
    : place.address : null;
}

function PlaceContact({ place, onShowMap }: Pick<Parameters<typeof PlaceDetails>[0], "place" | "onShowMap">) {
  const address = place.address ? <PlaceAddress place={place} onShowMap={onShowMap} /> : null;
  return <>
    {place.kind === "fuel_station" ? <div className="place-metadata-actions">
      {address ? <InfoButton label="주소" icon={<MapPin size={15} aria-hidden="true" />}>{address}</InfoButton> : null}
      <FuelSourceInfo place={place} />
    </div> : address ? <p>{address}</p> : null}
    {place.phone ? <p>전화 <PhoneLink phone={place.phone} /></p> : null}
    {place.kind === "ferry_port" ? <p className="text-xs text-text-secondary">항구 코드 {place.provider_id ?? "미제공"}</p> : null}
    {place.kind === "bus_terminal" ? <p className="text-xs text-text-secondary">터미널 코드 {place.provider_id ?? "미제공"}</p> : null}
    {place.facilities?.length ? <p>편의시설 · {place.facilities.join(" · ")}</p> : null}
  </>;
}

function PhoneLink({ phone }: { phone: string }) {
  return <a className={INLINE_LINK} href={`tel:${phone.replace(/[^+\d]/g, "")}`}>{phone}</a>;
}

function FuelSourceInfo({ place }: { place: Place }) {
  const prices = place.prices?.filter((price) => hasFuelPrice(price) && price.provider_updated_at);
  return <InfoButton label="데이터 출처">{collectionSourceLabel(place.source)}<p>기준정보 반영 {dateTime(place.updated_at)}</p>{prices?.map((price) => <p key={price.product_code}>{fuelProductLabel(price.product_code)} 제공기관 공시 {dateTime(price.provider_updated_at)}</p>)}</InfoButton>;
}

/** 공개 상세 맨 아래의 주소·전화·편의시설·인증. 값이 있는 줄만 보인다. */
function PublicFuelStationInfo({ place }: { place: Place }) {
  return <section className="public-fuel-info" aria-label="주유소 정보">
    <header><h3>주유소 정보</h3><FuelSourceInfo place={place} /></header>
    <dl>
      {place.address ? <div><dt><MapPin aria-hidden="true" />주소</dt><dd>{place.address}</dd></div> : null}
      {place.phone ? <div><dt><Phone aria-hidden="true" />전화</dt><dd><PhoneLink phone={place.phone} /></dd></div> : null}
      {place.facilities?.length ? <div><dt><Store aria-hidden="true" />편의시설</dt><dd><ul>{place.facilities.map((name) => <li key={name}>{name}</li>)}</ul></dd></div> : null}
      {fuelCertifications(place).length ? <div><dt><BadgeCheck aria-hidden="true" />인증</dt><dd><FuelCertificationBadges place={place} /></dd></div> : null}
    </dl>
  </section>;
}

function PlaceLocationEvidence({ place }: { place: Place }) {
  if (place.kind !== "ferry_port" && place.kind !== "bus_terminal") return null;
  return <InfoButton label="장소 위치의 근거">{locationEvidence(place)}</InfoButton>;
}

function locationEvidence(place: Place) {
  if (place.kind === "ferry_port") {
    if (!hasCoordinates(place)) return "좌표 미등록 · 목록에서 운항 정보를 확인할 수 있습니다.";
    const evidence: Record<string, string> = {
      admin_manual: "관리자가 근거를 대조해 보정한 항구 위치입니다. 실제 승선 부두는 운항사에 확인해 주세요.",
      komsa_port_call: "한국해양교통안전공단 기항지 위치입니다. 승선 부두·탑승구는 운항사에 확인해 주세요.",
    };
    return evidence[place.location_source ?? ""] ?? "지도 검색에서 확인한 항만 시설입니다. 실제 승선 장소는 운항사에 확인해 주세요.";
  }
  if (!hasCoordinates(place)) return "좌표 미등록 · 터미널 이름과 코드로 검색할 수 있습니다.";
  const evidence: Record<string, string> = {
    admin_manual: "관리자가 근거를 대조해 보정한 터미널 위치입니다. 실제 승차 홈은 운송사에 확인해 주세요.",
    vworld_place: "VWorld 시설 검색으로 확인한 터미널 위치입니다. 실제 승차 홈은 운송사에 확인해 주세요.",
    kakao_place: "카카오맵 장소 검색으로 확인한 터미널 위치입니다. 실제 승차 홈은 운송사에 확인해 주세요.",
  };
  return evidence[place.location_source ?? ""] ?? "지도에서 확인한 터미널 위치입니다. 실제 승차 홈은 운송사에 확인해 주세요.";
}

export function FerryDepartures({ timetable, name, query = "" }: { timetable: FerryTimetable; name: string; query?: string }) {
  const rows = timetable.items.filter((item) => [item.arrival_port_name, item.departure_port_name, item.vessel_name].join(" ").includes(query.trim())).sort((a, b) => (a.departure_planned_time ?? "").localeCompare(b.departure_planned_time ?? ""));
  return <section className="departures flex min-w-0 flex-col gap-3" aria-label={`${name} 운항 정보`}>
    <header className="flex flex-col gap-1"><h3 className="text-sm font-semibold text-text-primary">{name} · {timetable.service_date}</h3><p className="text-xs text-text-secondary">항구 코드 {timetable.port_id}{timetable.port_name ? ` · ${timetable.port_name}` : ""}</p><p className="text-xs text-text-secondary">저장본 확인 {dateTime(timetable.fetched_at)} · {rows.length}편</p></header>
    {rows.length ? rows.map((item) => <article className="grid grid-cols-[minmax(70px,.6fr)_minmax(0,1fr)] items-center gap-3 border-b border-border py-3 tabular-nums" key={`${item.departure_port_name}/${item.arrival_port_name}/${item.vessel_name}/${item.departure_planned_time}`}>
      <div className="grid min-w-0 gap-1 [overflow-wrap:anywhere]"><strong className="text-md font-semibold text-brand">{serviceTime(item.departure_planned_time, timetable.service_date)}</strong><span className="text-xs text-text-secondary">{item.departure_port_name ?? name}</span></div>
      <div className="grid min-w-0 gap-1 [overflow-wrap:anywhere]"><span aria-hidden="true">→</span><strong className="text-sm font-semibold">{item.arrival_port_name ?? "도착항 미제공"}</strong><small className="text-xs text-text-secondary">도착 {serviceTime(item.arrival_planned_time, timetable.service_date)}</small></div>
      <div className="col-span-2 flex flex-wrap items-center justify-between gap-2 text-sm"><strong className="font-semibold">{item.vessel_name ?? "선박명 미제공"}</strong><span>{money(item.fare)}</span></div>
    </article>) : <EmptyState size="sm" title={query ? "조건에 맞는 운항편이 없습니다." : "제공기관의 마지막 저장 응답에 등록된 운항편이 없습니다. 결항을 의미하지는 않습니다."} />}
    <p className="text-xs text-text-secondary">예정 시간·요금은 변경될 수 있습니다. 승선 전 운항사에 확인해 주세요.</p>
  </section>;
}
