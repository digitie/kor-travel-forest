import type { Course, Kind, Place, Source, Trail } from "./api";

export const KINDS: readonly { kind: Kind; name: string }[] = [
  { kind: "trail", name: "산길" },
  { kind: "forest", name: "휴양림·수목원" },
  { kind: "park", name: "국립공원 시설" },
  { kind: "geosite", name: "지질명소" },
  { kind: "restroom", name: "화장실" },
];
export const DEFAULT_KINDS: readonly Kind[] = ["trail", "forest", "park", "geosite"];
/** 화장실은 이 확대 단계부터 나온다(서버의 `RESTROOM_MIN_ZOOM`). */
export const RESTROOM_MIN_ZOOM = 11;

export const kindColor = (kind: Kind) => ({ "--kind": `var(--kind-${kind})` }) as React.CSSProperties;

export const km = (meters: number) => `${(meters / 1000).toFixed(1)}km`;

export function distance(a: { longitude: number; latitude: number }, b: { longitude: number; latitude: number }): number {
  const radian = Math.PI / 180;
  const x = (b.longitude - a.longitude) * Math.cos((a.latitude + b.latitude) / 2 * radian);
  return Math.hypot(x, b.latitude - a.latitude) * 111_195;
}

export const byDistance = <T extends Place>(items: T[], from: { longitude: number; latitude: number }) =>
  items.map(item => ({ item, meters: distance(from, item) })).sort((a, b) => a.meters - b.meters);

export const countText = (counts: Partial<Record<Kind, number>>) =>
  KINDS.flatMap(({ kind, name }) => counts[kind] ? [`${name} ${counts[kind]!.toLocaleString()}`] : []).join(", ");

/** 내리막이 오르막의 두 배가 넘는 길은 내리막도 적는다. 그때 오르막이 30m도 안 되면 내리막만 적는다. */
export function climb(course: Course): [string, string][] {
  const { ascent_meters: up, descent_meters: down } = course;
  if (up == null || down == null) return [];
  const falls = down > 60 && down > up * 2;
  return [...falls && up < 30 ? [] : [["오르막", `${up.toLocaleString()}m`] as [string, string]], ...falls ? [["내리막", `${down.toLocaleString()}m`] as [string, string]] : []];
}

/** 원천의 이름이 번호뿐인 길은 산 이름을 붙인다. */
const plain = (trail: Trail, course: Course) => /^\d+번 길$/.test(course.label) ? `${trail.name} ${course.label}` : course.label;
export const courseTitle = (trail: Trail, course: Course) => course.start_name ? `${course.start_name} 출발` : plain(trail, course);
export const courseSubtitle = (trail: Trail, course: Course) => course.start_name ? plain(trail, course) : trail.name;
export const courseLine = (course: Course) =>
  [course.start_name && course.label, km(course.length_meters), ...climb(course).map(pair => pair.join("\u00a0")), course.is_loop && "원점\u00a0회귀"].filter(Boolean).join(", ");

export type Sort = "start" | "short" | "easy";
export function sortsOf(trail: Trail): { value: Sort; name: string }[] {
  return [
    { value: "start", name: trail.courses.some(course => course.start_name) ? "출발지 있는 길부터" : "코스 순서" },
    { value: "short", name: "짧은 길" },
    ...trail.courses.some(course => course.ascent_meters != null) ? [{ value: "easy" as const, name: "오르막 적은 길" }] : [],
  ];
}
export function sortCourses(trail: Trail, sort: Sort): Course[] {
  const byLength = (a: Course, b: Course) => a.length_meters - b.length_meters;
  if (sort === "short") return [...trail.courses].sort(byLength);
  if (sort === "easy") return [...trail.courses].sort((a, b) => (a.ascent_meters ?? Infinity) - (b.ascent_meters ?? Infinity) || byLength(a, b));
  if (!trail.courses.some(course => course.start_name)) return trail.courses;
  return [...trail.courses].sort((a, b) => Number(Boolean(b.start_name)) - Number(Boolean(a.start_name)) || byLength(a, b));
}

export type Scale = { low: number; high: number; length: number };
/** 한 목록의 단면은 같은 눈금을 쓴다. 유난히 긴 길이 나머지를 납작하게 만들지 않게 가로는 가운데 길이의 1.5배에서 자른다. */
export function scaleOf(courses: Course[]): Scale {
  const profiles = courses.flatMap(course => course.profile ?? []);
  const lengths = courses.map(course => course.length_meters).sort((a, b) => a - b);
  const middle = lengths[Math.floor(lengths.length / 2)] ?? 1;
  return { low: Math.min(...profiles, Infinity), high: Math.max(...profiles, -Infinity), length: Math.max(1, ...lengths.filter(length => length <= middle * 1.5)) };
}
export function profilePath(course: Course, width: number, height: number, { low, high, length }: Scale): { line: string; area: string } | null {
  const values = course.profile;
  if (!values || values.length < 2) return null;
  const right = width * Math.min(1, course.length_meters / length);
  const points = values.map((value, index) =>
    `${(index / (values.length - 1) * right).toFixed(1)},${(height - 2 - (value - low) / Math.max(1, high - low) * (height - 6)).toFixed(1)}`);
  return { line: `M${points.join("L")}`, area: `M0,${height}L${points.join("L")}L${right.toFixed(1)},${height}Z` };
}

export const directionsUrl = (name: string, latitude: number, longitude: number) =>
  `https://map.kakao.com/link/to/${encodeURIComponent(name.replaceAll(",", " "))},${latitude},${longitude}`;

export function bookingName(url: string): string {
  const host = URL.canParse(url) ? new URL(url).hostname : "";
  return host === "foresttrip.go.kr" || host.endsWith(".foresttrip.go.kr") ? "숲나들e에서 예약" : "홈페이지";
}

export const dateText = (value: string) => {
  const [year, month, day] = value.slice(0, 10).split("-").map(Number);
  return `${year}년 ${month}월 ${day}일`;
};
export const sourceText = (source: Source) =>
  `출처 ${source.attribution}${source.reference_date ? `, ${dateText(source.reference_date)} 기준` : ""}`;

/** 다섯 해가 넘은 자료는 출처 줄과 별도로 알린다. */
/** 이만큼 지난 자료는 상세에 연도를 따로 적는다. */
const OLD_YEARS = 3;

export function oldSourceNote(source: Source, today = new Date()): string | null {
  const year = Number(source.reference_date?.slice(0, 4));
  return year && today.getFullYear() - year >= OLD_YEARS ? `${year}년 자료입니다. 지금과 다를 수 있습니다.` : null;
}

export function courseWarning(trail: Trail, course: Course): string {
  const park = trail.facilities.length > 0;
  return [course.part_count > 1 && `원본 기록이 ${course.part_count}조각으로 끊겨 있습니다.`, "실제 통제 구간과 다를 수 있습니다.",
    `출발 전에 ${park ? "국립공원 공지" : "통제 안내"}를 확인하세요.`].filter(Boolean).join(" ");
}

export function boundsOf(lines: [number, number][][]): [number, number, number, number] {
  const box: [number, number, number, number] = [180, 90, -180, -90];
  for (const line of lines) for (const [x, y] of line) {
    box[0] = Math.min(box[0], x); box[1] = Math.min(box[1], y); box[2] = Math.max(box[2], x); box[3] = Math.max(box[3], y);
  }
  return box;
}
