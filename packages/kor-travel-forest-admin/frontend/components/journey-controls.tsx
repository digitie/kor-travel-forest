"use client";

import Link from "next/link";
import { FuelCertificationBadges } from "./fuel-certification";
import { fuelCertifications } from "@/lib/fuel-certification";
import { InfoButton } from "./info-button";
import { BadgeCheck, ClockAlert, MapPin, Phone, Store } from "lucide-react";
import { useState } from "react";
import { createPortal } from "react-dom";
import { FUEL_CHART_ORDER } from "@/lib/fuel-chart-model";
import { dateTime, forestGet, hasCoordinates, hasFuelPrice, money, type FuelPrice, type Place } from "@/lib/journey";
import { collectionSourceLabel, fuelProductLabel, placeKindLabel, shortFuelProductLabel } from "@/lib/forest-presentation";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { FuelBrandIcon } from "./fuel-brand-icon";
import { StationAddressActions } from "./station-address-actions";
import { FuelStationPriceHistory } from "./fuel-station-history";
import { FuelProductGradeBadge, FuelStationPricePosition } from "./fuel-price-distribution";
import type { FuelProductGrade } from "@/lib/fuel-price-distribution";

// 장소 상세 안의 본문 링크(지도 보기·전화·공식 안내). 색에만 기대지 않도록 밑줄을 함께 쓴다.
const INLINE_LINK = "inline-flex items-center gap-1 text-left text-brand underline underline-offset-4";

export function PlaceIcon({ kind, brandCode, brandName }: { kind: string; brandCode?: string | null; brandName?: string | null }) {
  if (kind === "fuel_station") return <FuelBrandIcon code={brandCode} name={brandName} />;
  return <MapPin size={18} aria-hidden="true" />;
}

function isOldFuelObservation(observedAt: string) {
  const instant = Date.parse(observedAt);
  return Number.isFinite(instant) && Date.now() - instant > 168 * 3600_000;
}

export type PublicFuelPriceControls = {
  onRefresh?: () => void; refreshing: boolean; products?: string[]; filterQuery?: string;
  activeProduct?: string; priceSummaryTarget?: HTMLDivElement | null;
  /** 가격 분포 버튼을 놓을 자리(30일 유가 제목 줄). */
  distributionTarget?: HTMLElement | null;
};

export function PlaceDetails({ place, showHeading = true, onShowMap, load, publicFuel }: { load?: typeof forestGet; place: Place; showHeading?: boolean; onShowMap?: () => void; publicFuel?: PublicFuelPriceControls }) {
  const [distributionTarget, setDistributionTarget] = useState<HTMLElement | null>(null);
  return <div className="place-details grid min-w-0 gap-3 text-sm">
    <PlaceHeading place={place} showHeading={showHeading} certifications={!publicFuel} />
    {publicFuel && place.kind === "fuel_station" ? <StationAddressActions station={place} myHyundai /> : null}
    {publicFuel && place.kind === "fuel_station"
      ? <PublicFuelStationPrices key={place.id} place={place} controls={{ ...publicFuel, distributionTarget }} load={load} />
      : <PlacePrices place={place} />}
    {place.kind === "fuel_station" ? <FuelStationPriceHistory key={`${place.source}:${place.id}`} place={place} load={load} headingAction={publicFuel && <span ref={setDistributionTarget} className="fuel-history-action" />}>{publicFuel ? null : <PlaceContact place={place} onShowMap={onShowMap} />}</FuelStationPriceHistory> : <PlaceContact place={place} onShowMap={onShowMap} />}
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
    : <Link className={INLINE_LINK} href={`/fuel?longitude=${place.longitude}&latitude=${place.latitude}`}>{place.address} · 지도에서 보기</Link>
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
