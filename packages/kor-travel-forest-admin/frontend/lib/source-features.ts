// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
/** 숲·산 원천 자료의 관리 조회 계약(`/v1/forest/source-features/{dataset}`)과 화면 표시 규칙. */
export const SOURCE_FEATURE_DATASETS = ["krforest_recreation_forests"] as const;
export type SourceFeatureDataset = (typeof SOURCE_FEATURE_DATASETS)[number];

export type SourceFeature = {
  id: number; source_entity_id: string; name: string; latitude: number | null; longitude: number | null;
  region_name: string | null; address: string | null; phone_number: string | null; homepage_url: string | null;
  operating_status: string | null; attributes: Record<string, unknown>; revision: number;
  changed_at: string; last_seen_at: string; retired_at: string | null;
};
export type SourceFeatureList = {
  dataset: string; title: string; attribution: string; source_url: string; last_success_at: string | null;
  last_attempt_failed: boolean; total: number; regions: string[]; items: SourceFeature[];
};

const FREE = new Set(["0", "0원", "무료", "없음", "무"]);
const text = (value: unknown) => typeof value === "string" || typeof value === "number" ? String(value).trim() : "";

/** 원천 문장을 고치지 않고 보여 준다. 값이 없으면 줄을 만들지 않는다. */
export function sourceFeatureDetails({ attributes }: SourceFeature): [string, string][] {
  const fee = text(attributes.entrance_fee);
  const stay = text(attributes.accommodation_available).toUpperCase();
  return ([
    ["구분", text(attributes.forest_type)],
    ["수용 인원", attributes.capacity ? `${text(attributes.capacity)}명` : ""],
    ["입장료", FREE.has(fee) ? "무료" : fee],
    ["숙박", stay === "Y" ? "가능" : stay === "N" ? "불가" : ""],
    ["주요 시설", text(attributes.main_facilities).replaceAll("+", ", ")],
    ["관리 기관", text(attributes.institution_name)],
    ["원천 기준일", text(attributes.reference_date)],
  ] satisfies [string, string][]).filter(([, value]) => value);
}

/** 이름·주소에 검색어가 모두 있고 고른 시도인 항목. */
export function filterSourceFeatures(items: SourceFeature[], query: string, region: string): SourceFeature[] {
  const terms = query.trim().toLocaleLowerCase("ko-KR").split(/\s+/).filter(Boolean);
  return items.filter((item) => (!region || item.region_name === region)
    && terms.every((term) => `${item.name} ${item.address ?? ""}`.toLocaleLowerCase("ko-KR").includes(term)));
}

/** 새 창으로 열 수 있는 주소만 링크로 만든다. */
export function safeHomepage(value: string | null): string | null {
  return value && /^https?:\/\/[^\s]+$/i.test(value) ? value : null;
}
