// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
"use client";

import { RequestIdNote } from "@kor-travel/ui/request-id-note";
import { useEffect, useMemo, useState } from "react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/empty-state";
import { Field, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { NativeSelectOption } from "@/components/ui/native-select-option";
import { Skeleton } from "@/components/ui/skeleton";
import { dateTime, ForestRequestError, forestGet, requestIdFrom } from "@/lib/forest-request";
import {
  SOURCE_FEATURE_VIEWS, filterSourceFeatures, safeHomepage, sourceFeatureCaption, sourceFeatureDetails, sourceFeaturePath,
  type SourceFeature, type SourceFeatureDataset, type SourceFeatureList, type SourceFilter, type SourceGeometry,
} from "@/lib/source-features";
import { SourceFeatureMap } from "./source-feature-map";

/** 저장된 현재 집합을 읽는다. 조건이 바뀌면 잠시 기다렸다가 마지막 조건만 보낸다. */
function useSourceFeatures(path: string) {
  const [data, setData] = useState<SourceFeatureList | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [reload, setReload] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    const timer = setTimeout(() => {
      forestGet<SourceFeatureList>(path, controller.signal)
        .then((value) => { if (!controller.signal.aborted) { setData(value); setError(null); } })
        .catch((cause: unknown) => { if (!controller.signal.aborted) setError(cause instanceof ForestRequestError ? cause.requestId ?? "" : ""); });
    }, 250);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [path, reload]);
  return { data, error, refresh: () => setReload((value) => value + 1) };
}

/** 고른 코스의 선이나 경계. 다른 항목으로 바꾸면 이전 도형을 쓰지 않는다. */
function useRoute(dataset: SourceFeatureDataset, id: number | null) {
  const [route, setRoute] = useState<{ id: number; geometry: SourceGeometry | null; requestId?: string | null } | null>(null);
  const wanted = SOURCE_FEATURE_VIEWS[dataset].route ? id : null;
  useEffect(() => {
    if (wanted === null) return;
    const controller = new AbortController();
    forestGet<SourceGeometry>(`forest/source-features/${dataset}/${wanted}/geometry`, controller.signal)
      .then((geometry) => { if (!controller.signal.aborted) setRoute({ id: wanted, geometry }); })
      .catch((cause: unknown) => { if (!controller.signal.aborted) setRoute({ id: wanted, geometry: null, requestId: requestIdFrom(cause) }); });
    return () => controller.abort();
  }, [dataset, wanted]);
  const current = route !== null && route.id === wanted ? route : null;
  return { geometry: current?.geometry ?? null, failed: current !== null && current.geometry === null, requestId: current?.requestId };
}

/** 숲·산 원천 자료 하나의 지도와 목록. */
export function SourceFeatureExplorer({ dataset }: { dataset: SourceFeatureDataset }) {
  const { noun, serverFilter } = SOURCE_FEATURE_VIEWS[dataset];
  const [filter, setFilter] = useState<SourceFilter>({
    query: "", region: serverFilter?.by === "region" ? serverFilter.first : "", subset: serverFilter?.by === "subset" ? serverFilter.first : "" });
  const { data, error, refresh } = useSourceFeatures(sourceFeaturePath(dataset, filter));
  const items = useMemo(() => serverFilter ? data?.items ?? [] : filterSourceFeatures(data?.items ?? [], filter.query, filter.region),
    [data, filter, serverFilter]);

  return <section aria-label={`${noun} 자료`} className="flex min-w-0 flex-col gap-4">
    <FilterBar dataset={dataset} data={data} filter={filter} onChange={setFilter} onRefresh={refresh} />
    {error !== null ? <Alert variant="destructive"><AlertDescription>{noun} 자료를 불러오지 못했습니다. 다시 조회해 주세요.{error ? <RequestIdNote id={error} /> : null}</AlertDescription></Alert> : null}
    {data?.last_attempt_failed ? <Alert><AlertDescription>{data.partially_unread
      ? "원천의 일부를 읽지 못했습니다. 읽은 것까지 반영했습니다. 원천에서 사라진 것이 아직 보일 수 있습니다."
      : "최근 수집에 실패했습니다. 마지막으로 성공한 자료를 표시합니다."}</AlertDescription></Alert> : null}
    {data ? <Results dataset={dataset} data={data} items={items} />
      : error !== null ? null : <Skeleton className="h-80 w-full" aria-label={`${noun} 자료를 읽는 중`} />}
  </section>;
}

function FilterBar({ dataset, data, filter, onChange, onRefresh }: {
  dataset: SourceFeatureDataset; data: SourceFeatureList | null; filter: SourceFilter;
  onChange: (filter: SourceFilter) => void; onRefresh: () => void;
}) {
  const { searchLabel, serverFilter } = SOURCE_FEATURE_VIEWS[dataset];
  return <div className="grid grid-cols-1 items-end gap-3 sm:grid-cols-[minmax(0,1fr)_14rem_auto]">
    <Field><FieldLabel htmlFor="source-feature-query">{searchLabel}</FieldLabel>
      <Input id="source-feature-query" type="search" maxLength={80} value={filter.query} onChange={(event) => onChange({ ...filter, query: event.target.value })} /></Field>
    {serverFilter?.by === "subset" ? <Field><FieldLabel htmlFor="source-feature-subset">자료</FieldLabel>
      <NativeSelect id="source-feature-subset" value={filter.subset} onChange={(event) => onChange({ ...filter, subset: event.target.value })}>
        <NativeSelectOption value="">전체</NativeSelectOption>
        {Object.entries(data?.subsets ?? {}).map(([number, title]) => <NativeSelectOption key={number} value={number}>{title}</NativeSelectOption>)}
      </NativeSelect></Field>
      : <Field><FieldLabel htmlFor="source-feature-region">시도</FieldLabel>
        <NativeSelect id="source-feature-region" value={filter.region} onChange={(event) => onChange({ ...filter, region: event.target.value })}>
          <NativeSelectOption value="">전체</NativeSelectOption>
          {data?.regions.map((name) => <NativeSelectOption key={name} value={name}>{name}</NativeSelectOption>)}
        </NativeSelect></Field>}
    <Button variant="outline" onClick={onRefresh}>다시 조회</Button>
  </div>;
}

function countLabel(data: SourceFeatureList, items: SourceFeature[], unit: string, serverFilter: boolean): string {
  const count = (value: number) => `${value.toLocaleString("ko-KR")}${unit}`;
  if (items.length === data.total) return count(items.length);
  return serverFilter ? `조건에 맞는 ${count(data.total)} 중 앞의 ${count(items.length)}만 표시합니다. 이름으로 좁혀 보세요`
    : `${count(items.length)} / 전체 ${count(data.total)}`;
}

function Results({ dataset, data, items }: { dataset: SourceFeatureDataset; data: SourceFeatureList; items: SourceFeature[] }) {
  const { noun, unit, serverFilter } = SOURCE_FEATURE_VIEWS[dataset];
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const selected = items.find((item) => item.id === selectedId) ?? null;
  const { geometry, failed, requestId } = useRoute(dataset, selected?.id ?? null);
  const unplaced = items.filter((item) => item.longitude == null || item.latitude == null).length;
  if ((data.last_applied_at ?? data.last_success_at) === null && !data.items.length) return <EmptyState title="수집 대기"
    description="아직 저장한 자료가 없습니다. 운영 콘솔에서 수집을 실행하세요." />;
  return <>
    <p className="quiet" role="status">{countLabel(data, items, unit, Boolean(serverFilter))}
      {unplaced ? ` · 좌표가 없어 지도에 없는 곳 ${unplaced}곳` : ""} · 수집 {dateTime(data.last_applied_at ?? data.last_success_at)}
      {data.reference_date ? ` · ${data.reference_date.slice(0, 4)}년 자료` : ""}</p>
    {failed ? <Alert><AlertDescription>선을 불러오지 못했습니다. 위치만 표시합니다.{requestId ? <RequestIdNote id={requestId} /> : null}</AlertDescription></Alert> : null}
    <div className="grid min-w-0 grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1fr)_24rem]">
      <SourceFeatureMap dataset={dataset} items={items} selected={selected} geometry={geometry} onSelect={(feature) => setSelectedId(feature.id)} />
      <div className="flex min-w-0 flex-col gap-3 lg:h-[70dvh]">
        {selected ? <FeatureDetail feature={selected} onClose={() => setSelectedId(null)} /> : null}
        <FeatureList items={items} noun={noun} selectedId={selectedId} onSelect={setSelectedId} />
      </div>
    </div>
    <p className="quiet"><a href={data.source_url} target="_blank" rel="noreferrer">출처: {data.attribution}{data.reference_date ? ` (${data.reference_date} 기준)` : ""}</a></p>
  </>;
}

function FeatureList({ items, noun, selectedId, onSelect }: {
  items: SourceFeature[]; noun: string; selectedId: number | null; onSelect: (id: number) => void;
}) {
  if (!items.length) return <EmptyState title="검색 결과 없음" description="다른 이름이나 조건으로 찾아보세요." />;
  return <ul aria-label={`${noun} 목록`} className="m-0 max-h-[60dvh] min-h-0 list-none overflow-y-auto p-0 lg:max-h-none lg:flex-1">
    {items.map((item) => <li key={item.id} className="border-b border-border [contain-intrinsic-size:auto_3.75rem] [content-visibility:auto]">
      <button type="button" aria-pressed={item.id === selectedId} onClick={() => onSelect(item.id)}
        className="flex w-full min-w-0 flex-col gap-0.5 px-2 py-2.5 text-left break-words hover:bg-accent aria-pressed:bg-accent">
        <span className="flex flex-wrap items-center gap-2 text-sm font-medium">{item.name}
          {item.operating_status ? <Badge variant="secondary">{item.operating_status}</Badge> : null}
          {item.attributes.is_representative === true ? <Badge variant="secondary">대표</Badge> : null}</span>
        <span className="text-xs text-text-secondary">{sourceFeatureCaption(item)}</span>
      </button>
    </li>)}
  </ul>;
}

function FeatureDetail({ feature, onClose }: { feature: SourceFeature; onClose: () => void }) {
  const homepage = safeHomepage(feature.homepage_url);
  return <article aria-label={`${feature.name} 상세`} className="flex min-w-0 shrink-0 flex-col gap-2 rounded-control border border-border bg-card p-3 break-words lg:max-h-1/2 lg:overflow-y-auto">
    <div className="flex items-start justify-between gap-2">
      <h2 className="m-0 text-base font-semibold">{feature.name}</h2>
      <Button variant="ghost" size="sm" onClick={onClose}>닫기</Button>
    </div>
    <dl className="m-0 grid grid-cols-[5.5rem_minmax(0,1fr)] gap-x-3 gap-y-1 text-sm [&>dd]:m-0 [&>dt]:text-text-secondary">
      {feature.operating_status ? <><dt>운영 상태</dt><dd>{feature.operating_status}</dd></> : null}
      {feature.subset ? null : <><dt>주소</dt><dd>{feature.address ?? "미제공"}</dd></>}
      {feature.phone_number ? <><dt>전화</dt><dd>{feature.phone_number}</dd></> : null}
      {sourceFeatureDetails(feature).map(([label, value]) => <div key={label} className="contents"><dt className="text-text-secondary">{label}</dt><dd className="m-0">{value}</dd></div>)}
      {homepage ? <><dt>홈페이지</dt><dd><a href={homepage} target="_blank" rel="noreferrer">열기</a></dd></> : null}
      <dt>최근 변경</dt><dd>{dateTime(feature.changed_at)}</dd>
    </dl>
  </article>;
}
