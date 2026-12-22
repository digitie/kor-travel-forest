// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
"use client";

import { useEffect, useMemo, useState } from "react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from "@/components/ui/empty";
import { Field, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { NativeSelectOption } from "@/components/ui/native-select-option";
import { Skeleton } from "@/components/ui/skeleton";
import { dateTime, forestGet } from "@/lib/journey";
import {
  filterSourceFeatures, safeHomepage, sourceFeatureDetails,
  type SourceFeature, type SourceFeatureDataset, type SourceFeatureList,
} from "@/lib/source-features";
import { SourceFeatureMap } from "./source-feature-map";

/** 숲·산 원천 자료 하나의 지도와 목록. 저장된 현재 집합만 보여 준다. */
export function SourceFeatureExplorer({ dataset, noun }: { dataset: SourceFeatureDataset; noun: string }) {
  const [data, setData] = useState<SourceFeatureList | null>(null);
  const [error, setError] = useState(false);
  const [reload, setReload] = useState(0);
  const [query, setQuery] = useState("");
  const [region, setRegion] = useState("");
  const [selectedId, setSelectedId] = useState<number | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    forestGet<SourceFeatureList>(`forest/source-features/${dataset}?limit=2000`, controller.signal)
      .then((value) => { if (!controller.signal.aborted) { setData(value); setError(false); } })
      .catch(() => { if (!controller.signal.aborted) setError(true); });
    return () => controller.abort();
  }, [dataset, reload]);
  const items = useMemo(() => filterSourceFeatures(data?.items ?? [], query, region), [data, query, region]);
  const selected = items.find((item) => item.id === selectedId) ?? null;
  const unplaced = items.filter((item) => item.longitude == null || item.latitude == null).length;

  return <section aria-label={`${noun} 자료`} className="flex min-w-0 flex-col gap-4">
    <div className="grid grid-cols-1 items-end gap-3 sm:grid-cols-[minmax(0,1fr)_14rem_auto]">
      <Field><FieldLabel htmlFor="source-feature-query">이름·주소 검색</FieldLabel>
        <Input id="source-feature-query" type="search" value={query} onChange={(event) => setQuery(event.target.value)} /></Field>
      <Field><FieldLabel htmlFor="source-feature-region">시도</FieldLabel>
        <NativeSelect id="source-feature-region" value={region} onChange={(event) => setRegion(event.target.value)}>
          <NativeSelectOption value="">전체</NativeSelectOption>
          {data?.regions.map((name) => <NativeSelectOption key={name} value={name}>{name}</NativeSelectOption>)}
        </NativeSelect></Field>
      <Button variant="outline" onClick={() => setReload((value) => value + 1)}>다시 조회</Button>
    </div>
    {error ? <Alert variant="destructive"><AlertDescription>{noun} 자료를 불러오지 못했습니다. 다시 조회해 주세요.</AlertDescription></Alert> : null}
    {data?.last_attempt_failed ? <Alert><AlertDescription>최근 수집에 실패했습니다. 마지막으로 성공한 자료를 표시합니다.</AlertDescription></Alert> : null}
    {!data && !error ? <Skeleton className="h-80 w-full" aria-label={`${noun} 자료를 읽는 중`} /> : null}
    {data && !data.items.length ? <Empty><EmptyHeader><EmptyTitle>수집 대기</EmptyTitle>
      <EmptyDescription>아직 저장한 자료가 없습니다. 운영 콘솔에서 수집을 실행하세요.</EmptyDescription></EmptyHeader></Empty> : null}
    {data?.items.length ? <>
      <p className="quiet" role="status">{items.length.toLocaleString("ko-KR")}곳{items.length < data.total ? ` / 전체 ${data.total.toLocaleString("ko-KR")}곳` : ""}
        {unplaced ? ` · 좌표가 없어 지도에 없는 곳 ${unplaced}곳` : ""} · 수집 {dateTime(data.last_success_at)}</p>
      <div className="grid min-w-0 grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1fr)_24rem]">
        <SourceFeatureMap items={items} selected={selected} noun={noun} onSelect={(feature) => setSelectedId(feature.id)} />
        <div className="flex min-w-0 flex-col gap-3 lg:h-[70dvh]">
          {selected ? <FeatureDetail feature={selected} onClose={() => setSelectedId(null)} /> : null}
          {items.length ? <ul aria-label={`${noun} 목록`} className="m-0 max-h-[60dvh] min-h-0 list-none overflow-y-auto p-0 lg:max-h-none lg:flex-1">
            {items.map((item) => <li key={item.id} className="border-b border-border">
              <button type="button" aria-pressed={item.id === selectedId} onClick={() => setSelectedId(item.id)}
                className="flex w-full min-w-0 flex-col gap-0.5 px-2 py-2.5 text-left break-words hover:bg-accent aria-pressed:bg-accent">
                <span className="flex flex-wrap items-center gap-2 text-sm font-medium">{item.name}
                  {item.operating_status ? <Badge variant="secondary">{item.operating_status}</Badge> : null}</span>
                <span className="text-xs text-text-secondary">{item.address ?? item.region_name ?? "주소 미제공"}</span>
              </button>
            </li>)}
          </ul> : <Empty><EmptyHeader><EmptyTitle>검색 결과 없음</EmptyTitle><EmptyDescription>다른 이름이나 시도로 찾아보세요.</EmptyDescription></EmptyHeader></Empty>}
        </div>
      </div>
    </> : null}
    {data ? <p className="quiet"><a href={data.source_url} target="_blank" rel="noreferrer">출처: {data.attribution}</a></p> : null}
  </section>;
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
      <dt>주소</dt><dd>{feature.address ?? "미제공"}</dd>
      {feature.phone_number ? <><dt>전화</dt><dd>{feature.phone_number}</dd></> : null}
      {sourceFeatureDetails(feature).map(([label, value]) => <div key={label} className="contents"><dt className="text-text-secondary">{label}</dt><dd className="m-0">{value}</dd></div>)}
      {homepage ? <><dt>홈페이지</dt><dd><a href={homepage} target="_blank" rel="noreferrer">열기</a></dd></> : null}
      <dt>최근 변경</dt><dd>{dateTime(feature.changed_at)}</dd>
    </dl>
  </article>;
}
