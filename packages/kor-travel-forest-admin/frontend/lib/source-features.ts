// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
import type { MarkerColorCode } from "@kor-travel/ui/map-markers";

import { dateTime } from "@/lib/forest-request";

/** 숲·산 원천 자료의 관리 조회 계약(`/v1/forest/source-features/{dataset}`)과 화면 표시 규칙. */
/** 한 화면에서 골라 보는 시설 자료. 순서는 고르는 목록의 순서다. */
export const FACILITY_DATASETS = [
  "krforest_arboretums", "krforest_welfare", "knps_visitor_centers", "knps_shelters", "knps_campgrounds", "knps_restrooms", "knps_geosites",
  "knps_trails", "knps_protected_areas", "krforest_mountain_trails", "krforest_dulle_trails", "krforest_landslide_forecast_issues",
  "knps_trail_controls", "knps_visit_courses", "knps_trail_sections", "knps_camp_shelters", "knps_visitor_offices", "knps_park_overviews",
  "knps_reservation_units", "knps_scenic_resources", "knps_viewpoints", "krforest_recreation_details", "krforest_arboretum_details",
  "krforest_healing_forests", "krforest_barrier_free_trails", "krforest_gardens", "krforest_kid_forests", "krforest_renowned_forests",
  "krforest_ecotour_places", "krforest_top_mountains", "krforest_trail_grades", "krforest_mountain_infos", "krforest_dulle_sections",
  "krmount_trail_facilities", "krmount_peaks",
] as const;
export const SOURCE_FEATURE_DATASETS = ["krforest_recreation_forests", "krmount_courses", "krmount_points", ...FACILITY_DATASETS] as const;
export type SourceFeatureDataset = (typeof SOURCE_FEATURE_DATASETS)[number];
/** 한 번에 받는 상한. 이보다 많은 자료는 조건을 서버에 보내 좁힌다. */
export const SOURCE_FEATURE_LIMIT = 2000;

type DatasetView = {
  noun: string; unit: "곳" | "개"; searchLabel: string;
  /** 그림은 Map과 같은 이름이고, 색은 공용 색표(`MARKER_PALETTE`)의 번호다. */
  marker: { markerIcon: string; markerColor: MarkerColorCode };
  /** 자료가 많아 검색과 거르기를 서버가 한다. 처음 고르는 자료 번호나 시도다. */
  serverFilter?: { by: "subset" | "region"; first: string };
  /** 항목을 고르면 선이나 경계를 불러온다. */
  route?: boolean;
};
export const SOURCE_FEATURE_VIEWS: Record<SourceFeatureDataset, DatasetView> = {
  krforest_recreation_forests: { noun: "휴양림", unit: "곳", searchLabel: "이름·주소 검색", marker: { markerIcon: "park", markerColor: "P-05" } },
  krmount_courses: { noun: "숲길 코스", unit: "개", searchLabel: "코스·산 이름 검색", marker: { markerIcon: "mountain", markerColor: "P-06" }, serverFilter: { by: "subset", first: "15098177" }, route: true },
  krmount_points: { noun: "숲길 지점", unit: "곳", searchLabel: "지점·숲길 이름 검색", marker: { markerIcon: "mountain", markerColor: "P-06" }, serverFilter: { by: "subset", first: "15097947" } },
  krforest_arboretums: { noun: "수목원·휴양림", unit: "곳", searchLabel: "이름·주소 검색", marker: { markerIcon: "garden", markerColor: "P-05" } },
  krforest_welfare: { noun: "산림복지시설", unit: "곳", searchLabel: "이름·주소 검색", marker: { markerIcon: "park", markerColor: "P-05" } },
  knps_visitor_centers: { noun: "국립공원 탐방안내소", unit: "곳", searchLabel: "이름·주소 검색", marker: { markerIcon: "information", markerColor: "P-06" } },
  knps_shelters: { noun: "국립공원 대피소", unit: "곳", searchLabel: "이름·주소 검색", marker: { markerIcon: "shelter", markerColor: "P-06" } },
  knps_campgrounds: { noun: "국립공원 야영장", unit: "곳", searchLabel: "이름·주소 검색", marker: { markerIcon: "campsite", markerColor: "P-06" } },
  knps_restrooms: { noun: "국립공원 화장실", unit: "곳", searchLabel: "이름·주소 검색", marker: { markerIcon: "toilet", markerColor: "P-06" } },
  knps_geosites: { noun: "지질명소", unit: "곳", searchLabel: "이름·주소 검색", marker: { markerIcon: "mountain", markerColor: "P-06" } },
  knps_trails: { noun: "국립공원 탐방로", unit: "개", searchLabel: "이름 검색", marker: { markerIcon: "mountain", markerColor: "P-06" }, route: true },
  knps_protected_areas: { noun: "국립공원·보호지역 경계", unit: "곳", searchLabel: "이름 검색", marker: { markerIcon: "park", markerColor: "P-06" }, route: true },
  krforest_mountain_trails: { noun: "등산로", unit: "개", searchLabel: "산·노선 이름 검색", marker: { markerIcon: "mountain", markerColor: "P-05" }, serverFilter: { by: "region", first: "서울특별시" }, route: true },
  krforest_dulle_trails: { noun: "지리산 둘레길", unit: "개", searchLabel: "이름 검색", marker: { markerIcon: "mountain", markerColor: "P-05" }, route: true },
  krforest_landslide_forecast_issues: { noun: "산사태 예보", unit: "개", searchLabel: "시군구 이름 검색", marker: { markerIcon: "warning", markerColor: "P-15" } },
  knps_trail_controls: { noun: "국립공원 탐방로 통제 이력·공지", unit: "개", searchLabel: "이름 검색", marker: { markerIcon: "mountain", markerColor: "P-06" } },
  knps_visit_courses: { noun: "국립공원 탐방코스", unit: "개", searchLabel: "이름 검색", marker: { markerIcon: "mountain", markerColor: "P-06" } },
  knps_trail_sections: { noun: "국립공원 탐방로 구간", unit: "개", searchLabel: "이름 검색", marker: { markerIcon: "mountain", markerColor: "P-06" } },
  knps_camp_shelters: { noun: "국립공원 야영장·대피소 현황", unit: "곳", searchLabel: "이름 검색", marker: { markerIcon: "campsite", markerColor: "P-06" } },
  knps_visitor_offices: { noun: "국립공원 탐방안내소 현황", unit: "곳", searchLabel: "이름 검색", marker: { markerIcon: "information", markerColor: "P-06" } },
  knps_park_overviews: { noun: "국립공원 개요", unit: "곳", searchLabel: "이름 검색", marker: { markerIcon: "park", markerColor: "P-06" } },
  knps_reservation_units: { noun: "국립공원 예약시설", unit: "곳", searchLabel: "이름 검색", marker: { markerIcon: "campsite", markerColor: "P-06" } },
  knps_scenic_resources: { noun: "국립공원 경관자원", unit: "곳", searchLabel: "이름 검색", marker: { markerIcon: "mountain", markerColor: "P-06" } },
  knps_viewpoints: { noun: "국립공원 조망점", unit: "곳", searchLabel: "이름 검색", marker: { markerIcon: "mountain", markerColor: "P-06" } },
  krforest_recreation_details: { noun: "국립자연휴양림 시설·예약 정책", unit: "개", searchLabel: "이름 검색", marker: { markerIcon: "park", markerColor: "P-05" } },
  krforest_arboretum_details: { noun: "수목원 관람정보", unit: "곳", searchLabel: "이름 검색", marker: { markerIcon: "garden", markerColor: "P-05" } },
  krforest_healing_forests: { noun: "치유의숲", unit: "곳", searchLabel: "이름 검색", marker: { markerIcon: "park", markerColor: "P-05" } },
  krforest_barrier_free_trails: { noun: "무장애나눔길", unit: "개", searchLabel: "이름 검색", marker: { markerIcon: "mountain", markerColor: "P-05" }, route: true },
  krforest_gardens: { noun: "정원", unit: "곳", searchLabel: "이름 검색", marker: { markerIcon: "garden", markerColor: "P-05" } },
  krforest_kid_forests: { noun: "유아숲체험원", unit: "곳", searchLabel: "이름 검색", marker: { markerIcon: "park", markerColor: "P-05" } },
  krforest_renowned_forests: { noun: "국유림 명품숲", unit: "곳", searchLabel: "이름 검색", marker: { markerIcon: "park", markerColor: "P-05" } },
  krforest_ecotour_places: { noun: "생태관광지", unit: "곳", searchLabel: "이름 검색", marker: { markerIcon: "park", markerColor: "P-05" } },
  krforest_top_mountains: { noun: "100대 명산 소개", unit: "개", searchLabel: "이름 검색", marker: { markerIcon: "mountain", markerColor: "P-05" } },
  krforest_trail_grades: { noun: "국가숲길 이용등급", unit: "개", searchLabel: "이름 검색", marker: { markerIcon: "mountain", markerColor: "P-05" } },
  krforest_mountain_infos: { noun: "산 정보", unit: "개", searchLabel: "이름 검색", marker: { markerIcon: "mountain", markerColor: "P-05" }, serverFilter: { by: "region", first: "서울특별시" } },
  krforest_dulle_sections: { noun: "둘레길 구간 소개", unit: "개", searchLabel: "이름 검색", marker: { markerIcon: "mountain", markerColor: "P-05" } },
  krmount_trail_facilities: { noun: "숲길 편의·안내시설", unit: "곳", searchLabel: "이름 검색", marker: { markerIcon: "information", markerColor: "P-06" }, serverFilter: { by: "subset", first: "15125108" } },
  krmount_peaks: { noun: "100대 명산 봉우리", unit: "곳", searchLabel: "이름 검색", marker: { markerIcon: "mountain", markerColor: "P-06" } },
};

export type SourceFeature = {
  id: number; subset?: string | null; source_entity_id: string; name: string; latitude: number | null; longitude: number | null;
  region_name: string | null; address: string | null; phone_number: string | null; homepage_url: string | null;
  operating_status: string | null; attributes: Record<string, unknown>; revision: number;
  changed_at: string; last_seen_at: string; retired_at: string | null;
};
export type SourceFeatureList = {
  dataset: string; title: string; attribution: string; source_url: string; reference_date: string | null; last_success_at: string | null;
  last_applied_at?: string | null; partially_unread?: boolean; last_attempt_failed: boolean; total: number; regions: string[]; subsets: Record<string, string>; items: SourceFeature[];
};
export type SourceGeometry =
  | { type: "LineString"; coordinates: [number, number][] }
  | { type: "MultiLineString" | "Polygon"; coordinates: [number, number][][] }
  | { type: "MultiPolygon"; coordinates: [number, number][][][] };
export type SourceFilter = { query: string; region: string; subset: string };

const FREE = new Set(["0", "0원", "무료", "없음", "무"]);
const text = (value: unknown) => typeof value === "string" || typeof value === "number" ? String(value).trim() : "";
const meters = (value: unknown) => typeof value === "number" ? `${Math.round(value).toLocaleString("ko-KR")}m` : "";

/** 1km 이상은 km로, 그보다 짧으면 m로 쓴다. */
export function lengthLabel(value: unknown): string {
  if (typeof value !== "number") return "";
  return value >= 1000 ? `${(value / 1000).toLocaleString("ko-KR", { maximumFractionDigits: 1 })}km` : meters(value);
}

const DIFFICULTIES: Record<string, string> = { easy: "쉬움", moderate: "보통", hard: "어려움" };
const list = (value: unknown) => Array.isArray(value) ? value.map(text).filter(Boolean).join(", ") : "";
const SHAPES: Record<string, string> = { loop: "출발점으로 돌아옴", network: "갈림길이 있거나 끊어짐" };
const minutes = (value: unknown) => typeof value === "number" ? `${value.toLocaleString("ko-KR")}분` : "";

/** 원천 문장을 고치지 않고 보여 준다. 값이 없으면 줄을 만들지 않는다. */
export function sourceFeatureDetails({ attributes }: SourceFeature): [string, string][] {
  const fee = text(attributes.entrance_fee);
  const stay = text(attributes.accommodation_available).toUpperCase();
  const area = attributes.area_kind !== undefined, number = text(attributes.designation_number);
  const go = minutes(attributes.duration_minutes), back = minutes(attributes.return_minutes);
  const up = minutes(attributes.ascent_minutes), down = minutes(attributes.descent_minutes);
  const begin = text(attributes.begin_name), end = text(attributes.end_name);
  const low = meters(attributes.elevation_min), high = meters(attributes.elevation_max);
  return ([
    ["구분", text(attributes.forest_type) || text(attributes.category) || text(attributes.facility_type)],
    ["운영 주체", text(attributes.owner_type)],
    ["지질공원", text(attributes.geopark_name)],
    [area ? "지정" : "인증", `${text(attributes.designation)}${number ? ` 제${number}호` : ""}`],
    ["지정 연도", text(attributes.designated_year)],
    ["넓이", typeof attributes.area_square_meters === "number" ? `${(attributes.area_square_meters / 1e6).toLocaleString("ko-KR", { maximumFractionDigits: 2 })}㎢` : ""],
    ["구간", begin && end ? `${begin} → ${end}` : ""],
    ["관리 사무소", text(attributes.park_office_name)],
    ["야영 자리", typeof attributes.site_count === "number" ? `${attributes.site_count.toLocaleString("ko-KR")}동` : ""],
    ["요금", attributes.fee_charged === true ? "있음" : attributes.fee_charged === false ? "없음" : ""],
    ["장애인 화장실", attributes.wheelchair_accessible === true ? "있음" : attributes.wheelchair_accessible === false ? "없음" : ""],
    ["지은 해", text(attributes.built_year)],
    ["수용 인원", attributes.capacity ? `${text(attributes.capacity)}명` : ""],
    ["입장료", FREE.has(fee) ? "무료" : fee],
    ["숙박", stay === "Y" ? "가능" : stay === "N" ? "불가" : ""],
    ["주요 시설", text(attributes.main_facilities).replaceAll("+", ", ")],
    ["관리 기관", text(attributes.institution_name)],
    ["원천 기준일", text(attributes.reference_date)],
    ["산", text(attributes.mountain_name)],
    ["대표 코스", attributes.is_representative === true ? "이 산의 대표" : ""],
    ["길이", lengthLabel(attributes.length_meters)],
    ["걷는 시간", go && back ? `가는 길 ${go}, 오는 길 ${back}` : go],
    ["오르막 시간", up], ["내리막 시간", down],
    ["난이도", DIFFICULTIES[text(attributes.difficulty)] ?? ""],
    ["노면", list(attributes.surfaces)], ["위험 안내", list(attributes.risks)], ["주요 지점", list(attributes.main_points)],
    ["같은 길", text((attributes.duplicate_of as { name?: unknown } | null)?.name)],
    ["발령", text(attributes.issued_at) && dateTime(text(attributes.issued_at))],
    [attributes.is_end_assumed ? "끝난 것으로 보는 시각" : "해제", text(attributes.ends_at) && dateTime(text(attributes.ends_at))],
    ["길 모양", SHAPES[text(attributes.course_shape)] ?? ""],
    ["끊어진 구간", !attributes.course_shape && typeof attributes.part_count === "number" && attributes.part_count > 1 ? `${attributes.part_count}개로 나뉨` : ""],
    ["고도", low && high ? `${low} ~ ${high}` : ""],
    ["원본 파일", text(attributes.member)],
    ["숲길", text(attributes.trail_name)],
    ["종류", text(attributes.place_type)],
    ["해발", meters(attributes.altitude) || meters(attributes.elevation)],
    ["설명", text(attributes.description)],
  ] satisfies [string, string][]).filter(([, value]) => value);
}

/** 목록 둘째 줄. 주소가 없는 자료는 산이나 숲길 이름을 쓴다. */
export function sourceFeatureCaption({ address, region_name, attributes }: SourceFeature): string {
  const parts = [text(attributes.mountain_name) || text(attributes.trail_name), text(attributes.place_type), lengthLabel(attributes.length_meters),
    attributes.area_kind ? text(attributes.designation) : ""];
  return address ?? region_name ?? (parts.filter(Boolean).join(" · ") || "주소 미제공");
}

/** 이름·주소에 검색어가 모두 있고 고른 시도인 항목. */
export function filterSourceFeatures(items: SourceFeature[], query: string, region: string): SourceFeature[] {
  const terms = query.trim().toLocaleLowerCase("ko-KR").split(/\s+/).filter(Boolean);
  return items.filter((item) => (!region || item.region_name === region)
    && terms.every((term) => `${item.name} ${item.address ?? ""}`.toLocaleLowerCase("ko-KR").includes(term)));
}

export function sourceFeaturePath(dataset: SourceFeatureDataset, filter: SourceFilter): string {
  const params = new URLSearchParams({ limit: String(SOURCE_FEATURE_LIMIT) });
  if (SOURCE_FEATURE_VIEWS[dataset].serverFilter) {
    if (filter.query.trim()) params.set("q", filter.query.trim());
    if (filter.subset) params.set("subset", filter.subset);
    if (filter.region) params.set("region", filter.region);
  }
  return `forest/source-features/${dataset}?${params}`;
}

/** 도형을 이루는 선. 경계는 바깥 선과 구멍의 선이다. */
export const geometryLines = (geometry: SourceGeometry): [number, number][][] => geometry.type === "LineString" ? [geometry.coordinates]
  : geometry.type === "MultiPolygon" ? geometry.coordinates.flat() : geometry.coordinates;

/** 도형 전체의 [서, 남, 동, 북]. */
export function geometryBounds(geometry: SourceGeometry): [number, number, number, number] {
  const bounds: [number, number, number, number] = [Infinity, Infinity, -Infinity, -Infinity];
  for (const line of geometryLines(geometry)) for (const [lng, lat] of line) {
    bounds[0] = Math.min(bounds[0], lng); bounds[1] = Math.min(bounds[1], lat);
    bounds[2] = Math.max(bounds[2], lng); bounds[3] = Math.max(bounds[3], lat);
  }
  return bounds;
}

/** 새 창으로 열 수 있는 주소만 링크로 만든다. */
export function safeHomepage(value: string | null): string | null {
  return value && /^https?:\/\/[^\s]+$/i.test(value) ? value : null;
}
