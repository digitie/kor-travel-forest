// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
"use client";

import { useEffect, useState } from "react";
import { ErrorText } from "@kor-travel/ui/request-id-note";

import { EmptyState } from "@/components/empty-state";
import { SectionCard } from "@/components/section-card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { forestGet } from "@/lib/forest-request";

type Item = { place_id: string; name: string; place_name: string; dataset_title: string; address: string | null; retired: boolean };
type PlaceList = { key: string; title: string; source_name: string; source_url: string; items: Item[] };

/** 다른 기관이 고른 명단에 든 숲·산 장소. 내용은 저장소의 파일로만 바꾸므로 여기서는 보기만 한다. */
export function PlaceLists() {
  const [lists, setLists] = useState<PlaceList[] | null>(null);
  const [error, setError] = useState("");
  const [reload, setReload] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    forestGet<{ lists: PlaceList[] }>("forest/place-lists", controller.signal).then(
      (body) => { setLists(body.lists); setError(""); },
      (cause: unknown) => { if (!controller.signal.aborted) setError(cause instanceof Error ? cause.message : "명단을 불러오지 못했습니다."); },
    );
    return () => controller.abort();
  }, [reload]);

  if (error) return <div className="flex flex-col items-start gap-3">
    <p className="text-sm text-destructive" role="alert"><ErrorText>{error}</ErrorText></p>
    <Button type="button" variant="outline" onClick={() => setReload((value) => value + 1)}>다시 불러오기</Button>
  </div>;
  if (!lists) return <p className="text-sm text-text-secondary" role="status">명단을 불러오는 중입니다.</p>;
  if (!lists.length) return <EmptyState title="등록한 명단이 없습니다." />;
  return <div className="flex min-w-0 flex-col gap-4">
    {lists.map((list) => <SectionCard key={list.key} title={list.title} ariaLabel={list.title}>
      <p className="text-sm text-text-secondary">숲·산 장소 {list.items.length}곳 · <a className="text-brand underline-offset-4 hover:underline" href={list.source_url} rel="noreferrer" target="_blank">{list.source_name}</a></p>
      <ul className="mt-3 grid gap-x-6 sm:grid-cols-2" aria-label={`${list.title} 장소`}>
        {list.items.map((item) => <li className="min-w-0 border-t border-border py-2 text-sm" key={item.place_id}>
          <p className="font-medium text-text-primary">{item.place_name}{item.retired && <Badge className="ml-2" variant="outline">원천에서 사라짐</Badge>}</p>
          <p className="text-text-secondary">{[item.dataset_title, item.address, item.name !== item.place_name && `명단에는 ${item.name}`].filter(Boolean).join(" · ")}</p>
        </li>)}
      </ul>
    </SectionCard>)}
  </div>;
}
