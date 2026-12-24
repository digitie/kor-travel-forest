// 메뉴 정본. AdminShell(사이드바)과 PageHeader(섹션 라벨)가 같은 그룹·라우트를 쓴다.
// 이 파일에는 JSX가 없어 PageHeader와 AdminShell이 서로 순환 import하지 않는다.
import { ADMIN_HOME_MENU_LABEL } from "@kor-travel/ui/admin-menu";
import { OPS_COLLECTIONS_LABEL } from "@kor-travel/ui/ops";
import {
  ListChecksIcon,
  MapPinIcon,
  RouteIcon,
  TentTreeIcon,
  TreesIcon,
} from "lucide-react";

/** 로그인, 첫 비밀번호, 메뉴가 같은 이름과 색을 쓴다. */
export const ADMIN_BRAND = "kor-travel-forest admin";
export const ADMIN_RAIL_SERVICE = "forest";

/**
 * 홈과 앱 도메인 nav 그룹 — nav·섹션 라벨·헤더 섹션 라벨의 단일 정본.
 * 메뉴 순서는 공용 `buildAdminMenu`(홈 → 도메인 → 수집 파이프라인 → 모니터링 → 앱 전용 링크(숲·산 운영 도구) → 시스템, common AC-1)가 정한다.
 * 시스템 그룹(설정·API 점검)은 `SYSTEM_NAV`에 둔다. 그룹 헤더는 비링크이며 href는 존치하는 화면만 가리킨다.
 */
export const NAV_GROUPS = [
  {
    group: null,
    section: "개요",
    items: [
      { href: "/", label: ADMIN_HOME_MENU_LABEL },
    ],
  },
  {
    group: "숲·산",
    section: "숲·산",
    items: [
      { href: "/forests/recreation", label: "자연휴양림", icon: TreesIcon },
      { href: "/forests/courses", label: "숲길 코스", icon: RouteIcon },
      { href: "/forests/points", label: "숲길 지점", icon: MapPinIcon },
      { href: "/forests/facilities", label: "휴양·공원 시설", icon: TentTreeIcon },
      { href: "/forests/lists", label: "추천 명단", icon: ListChecksIcon },
    ],
  },
] as const;

/** 시스템 그룹 항목. 라벨은 공용 `ADMIN_SYSTEM_MENU_LABELS`(설정·API 점검, 이 순서)와 같다. 아이콘은 공용 기본값을 쓴다. */
export const SECURITY_NAV = {
  audit: { href: "/settings/audit", label: "로그인·관리자 감사" },
  credentials: { href: "/settings/credentials", label: "비밀번호·키" },
} as const;

export const SYSTEM_NAV = {
  settings: { href: "/settings", label: "설정" },
  apiCheck: { href: "/api-test", label: "API 점검" },
} as const;

/** 운영 콘솔 앱 전용 링크 그룹(`ops-extensions`)의 표시 이름(common `opsMenuGroups({ extensionsLabel })`). */
export const OPS_EXTENSIONS_LABEL = "숲·산 운영 도구";

/** 수집 일정. 메뉴 이름과 자리는 공용 `opsMenuGroups({ collections })`가 정한다. */
export const COLLECTION_SCHEDULES = { href: "/ops/x/schedules", title: OPS_COLLECTIONS_LABEL, description: "언제 무엇을 받는지, 다른 작업과 겹치는지, 메모리와 DB를 얼마나 쓰는지 보고 받는 날짜와 시각을 바꿉니다." };

export const OPS_EXTENSIONS = {
  collections: { href: "/ops/x/collections", title: "수집 상태", description: "모든 제공기관의 연결·수집 상태와 Dagster 실행 기록을 확인합니다. 활성 설정과 실제 수집 성공을 구분합니다." },
} as const;

const navItems = [
  ...NAV_GROUPS.flatMap((group) => group.items.map((item) => ({ ...item, section: group.section as string }))),
  ...Object.values(SECURITY_NAV).map((item) => ({ ...item, section: "보안·감사" })),
  ...Object.values(SYSTEM_NAV).map((item) => ({ ...item, section: "시스템" })),
];

function isActive(pathname: string, href: string) {
  if (href === "/") {
    return pathname === "/";
  }
  return pathname === href || pathname.startsWith(`${href}/`);
}

/** 현재 경로가 속한 가장 긴 메뉴 항목(없으면 undefined). PageHeader의 섹션 라벨도 같은 규칙을 쓴다. */
export function getActiveAdminItem(pathname: string | null | undefined) {
  // 테스트처럼 라우터 밖에서 렌더하면 usePathname이 null을 준다.
  if (!pathname) return undefined;
  return navItems
    .filter((item) => isActive(pathname, item.href))
    .sort((a, b) => b.href.length - a.href.length)[0];
}

/**
 * 메뉴 href별 기본 제목·설명. 운영 콘솔 안에서는 선택한 화면의 공통 라벨로 제목을 바꾼다.
 */
export const PAGE_HEADINGS = {
  "/": { title: ADMIN_HOME_MENU_LABEL, description: "운영 상태를 한 화면에서 확인합니다." },
  "/forests/recreation": { title: "자연휴양림", description: "전국휴양림표준데이터로 받은 휴양림의 위치와 이용 정보를 확인합니다." },
  "/forests/courses": { title: "숲길 코스", description: "한국등산·트레킹지원센터 GPX로 받은 등산·둘레길 코스의 선을 확인합니다." },
  "/forests/points": { title: "숲길 지점", description: "숲길 주변의 전망·편의·안내 지점을 확인합니다." },
  "/forests/facilities": { title: "휴양·공원 시설", description: "수목원, 산림복지시설, 국립공원 시설, 지질명소의 위치와 이용 정보를 확인합니다." },
  "/forests/lists": { title: "추천 명단", description: "한국관광 100선, 수목원·정원 스탬프투어처럼 다른 기관이 고른 명단에 든 숲·산 장소를 확인합니다." },
  "/ops": { title: "운영 콘솔", description: "파이프라인, 수집 신선도, API 호출과 로그를 확인합니다." },
  "/settings/audit": { title: "로그인·관리자 감사", description: "관리 화면 로그인·로그아웃 결과를 확인합니다." },
  "/settings/credentials": { title: "비밀번호·키", description: "관리자 계정, 비밀번호, 제공기관 키를 관리합니다." },
  "/settings": { title: "설정", description: "관리 화면 로그인 기록과 제공기관 키 상태를 확인하고, 관리자는 제공기관 키를 바꿉니다." },
  "/api-test": { title: "API 점검", description: "이 화면은 저장 데이터 조회 경로만 테스트합니다. 수집·백업 API는 여기에 노출하지 않습니다." },
} as const satisfies Record<
  (typeof SECURITY_NAV)[keyof typeof SECURITY_NAV]["href"] | "/ops" | (typeof NAV_GROUPS)[number]["items"][number]["href"] | (typeof SYSTEM_NAV)[keyof typeof SYSTEM_NAV]["href"],
  { title: string; description: string }
>;

/** 현재 경로가 속한 메뉴 항목의 제목·설명(없으면 undefined). */
export function getAdminPageHeading(pathname: string | null | undefined): { title: string; description: string } | undefined {
  if (pathname === "/ops") return PAGE_HEADINGS["/ops"];
  if (pathname) {
    if (isActive(pathname, "/collections")) return OPS_EXTENSIONS.collections;
    const extension = [...Object.values(OPS_EXTENSIONS), COLLECTION_SCHEDULES].find(item => isActive(pathname, item.href));
    if (extension) return extension;
  }
  const item = getActiveAdminItem(pathname);
  return item ? PAGE_HEADINGS[item.href] : undefined;
}
