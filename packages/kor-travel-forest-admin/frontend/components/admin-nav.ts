// 메뉴 정본. AdminShell(사이드바)과 PageHeader(섹션 라벨)가 같은 그룹·라우트를 쓴다.
// 이 파일에는 JSX가 없어 PageHeader와 AdminShell이 서로 순환 import하지 않는다.
import {
  BusIcon,
  ChartNoAxesCombinedIcon,
  FuelIcon,
  HomeIcon,
  MapIcon,
  ParkingCircleIcon,
  PlaneIcon,
  PlugZapIcon,
  RouteIcon,
  SettingsIcon,
  ShipWheelIcon,
  TrainFrontIcon,
  WaypointsIcon,
} from "lucide-react";

/**
 * 홈과 앱 도메인 nav 그룹 — nav·섹션 라벨·헤더 섹션 라벨의 단일 정본.
 * 메뉴 순서는 공용 `buildAdminMenu`(홈 → 도메인 → 수집 파이프라인 → 모니터링 → 앱 전용 링크(교통 운영 도구) → 시스템, common AC-1)가 정한다.
 * 시스템 그룹(설정·API 점검)은 `SYSTEM_NAV`에 둔다. 그룹 헤더는 비링크이며 href는 존치하는 화면만 가리킨다.
 */
export const NAV_GROUPS = [
  {
    group: null,
    section: "개요",
    items: [
      { href: "/", label: "홈", icon: HomeIcon },
    ],
  },
  {
    group: "교통",
    section: "교통",
    items: [
      { href: "/map", label: "교통 지도", icon: MapIcon },
      { href: "/ev-stations", label: "전기차 충전소", icon: PlugZapIcon },
    ],
  },
  {
    group: "고속도로",
    section: "고속도로",
    items: [
      { href: "/highways", label: "고속도로 지도", icon: RouteIcon },
      { href: "/highways/statistics", label: "고속도로 통계", icon: ChartNoAxesCombinedIcon },
    ],
  },
  {
    group: "유가",
    section: "유가",
    items: [
      { href: "/fuel", label: "유가 지도", icon: FuelIcon },
      { href: "/fuel/statistics", label: "유가 통계", icon: ChartNoAxesCombinedIcon },
    ],
  },
  {
    group: "주차장",
    section: "주차장",
    items: [{ href: "/parking-lots", label: "일반 주차장", icon: ParkingCircleIcon }],
  },
  {
    group: "기차",
    section: "기차",
    items: [
      { href: "/rail", label: "철도", icon: TrainFrontIcon },
      { href: "/rail/metro", label: "도시철도", icon: TrainFrontIcon },
      { href: "/rail/timetable", label: "시간표 조회", icon: TrainFrontIcon },
      { href: "/rail/mapping", label: "역 코드 매핑", icon: WaypointsIcon },
    ],
  },
  {
    group: "버스",
    section: "버스",
    items: [
      { href: "/bus/express", label: "고속버스", icon: BusIcon },
      { href: "/bus/intercity", label: "시외버스", icon: BusIcon },
    ],
  },
  {
    group: "항공·여객선",
    section: "항공·여객선",
    items: [
      { href: "/flights", label: "비행·공항", icon: PlaneIcon },
      { href: "/parking", label: "공항 주차장", icon: ParkingCircleIcon },
      { href: "/ferry", label: "배편", icon: ShipWheelIcon },
    ],
  },
] as const;

/** 시스템 그룹 항목. 라벨은 공용 `ADMIN_SYSTEM_MENU_LABELS`(설정·API 점검, 이 순서)와 같다. */
export const SECURITY_NAV = {
  audit: { href: "/settings/audit", label: "로그인·관리자 감사", icon: ChartNoAxesCombinedIcon },
  credentials: { href: "/settings/credentials", label: "비밀번호·키", icon: SettingsIcon },
} as const;

export const SYSTEM_NAV = {
  settings: { href: "/settings", label: "설정", icon: SettingsIcon },
  apiCheck: { href: "/api-test", label: "API 점검", icon: ChartNoAxesCombinedIcon },
} as const;

/** 운영 콘솔 앱 전용 링크 그룹(`ops-extensions`)의 표시 이름(common `opsMenuGroups({ extensionsLabel })`). */
export const OPS_EXTENSIONS_LABEL = "교통 운영 도구";

export const OPS_EXTENSIONS = {
  collections: { href: "/ops/x/collections", title: "수집 상태", description: "모든 제공기관의 연결·수집 상태와 Dagster 실행 기록을 확인합니다. 활성 설정과 실제 수집 성공을 구분합니다." },
  "address-refresh": { href: "/ops/x/address-refresh", title: "주소 갱신", description: "주소 갱신 실행의 상태를 확인하거나 새 실행을 예약합니다." },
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
  "/": { title: "운영 홈", description: "운영 상태를 한 화면에서 확인합니다." },
  "/map": { title: "교통 지도", description: "철도역·항구·버스 터미널·공항·일반 주차장·휴게소·도로 돌발 위치를 확인합니다." },
  "/highways": { title: "고속도로", description: "ITS 도로별 속도 지도와 저장된 도로 돌발·통제, 운전 지표를 확인합니다." },
  "/highways/statistics": { title: "고속도로 통계", description: "노선별 최근 구간 속도와 저속 구간 분포를 비교합니다." },
  "/ev-stations": { title: "전기차 충전소", description: "이름·주소·운영사·ID로 충전소를 찾아 충전기별 상태와 위치를 확인합니다." },
  "/fuel": { title: "유가 지도", description: "주유소별 최신 가격과 유종 정보를 지도에서 확인합니다." },
  "/fuel/statistics": { title: "유가 통계", description: "수집 완료 시점의 지역·고속도로별 가격과 30일·90일·1년·전체 기간 추이를 확인합니다." },
  "/parking-lots": { title: "일반 주차장", description: "전국주차장정보 표준데이터의 저장된 총면수·요금·운영시간을 확인합니다. 실시간 잔여면은 제공하지 않습니다." },
  "/rail": { title: "철도", description: "지도에서 역을 선택하고 예정 시간표와 요금을 확인합니다." },
  "/rail/metro": { title: "도시철도", description: "노선과 가까운 역을 찾고 역 위치·연락처·예정 시간표를 확인합니다." },
  "/rail/timetable": { title: "시간표 조회", description: "역과 운행 기준을 선택하고 예정 출발·도착, 첫차·막차를 확인하세요." },
  "/rail/mapping": { title: "지하철역 코드 매핑", description: "KRIC 역 코드와 저장된 역 기준정보를 대조하고, 미연결 항목을 수동으로 보정합니다." },
  "/bus/express": { title: "고속버스", description: "터미널을 검색해 출발·도착 예정 시각과 등급별 요금을 비교합니다." },
  "/bus/intercity": { title: "시외버스", description: "출발·도착 터미널을 검색하고 오늘의 운행편을 확인합니다." },
  "/flights": { title: "비행·공항", description: "공항 위치, 오늘의 출도착 예정과 저장된 주차 현황을 확인합니다." },
  "/parking": { title: "공항 주차장", description: "현재 잔여면, 관측 이력, 요일·공휴일·임계치 패턴과 공개 기준 주차요금을 확인합니다. 과거 패턴은 입차 가능성을 보장하는 예측값이 아닙니다." },
  "/ferry": { title: "배편", description: "항구를 여러 곳 선택해 오늘부터 10일간의 저장 운항편을 비교합니다. 항로·터미널 기준자료도 함께 찾아볼 수 있습니다." },
  "/ops": { title: "운영 콘솔", description: "파이프라인, 수집 신선도, API 호출과 로그를 확인합니다." },
  "/settings/audit": { title: "로그인·관리자 감사", description: "관리 화면 로그인·로그아웃 결과를 확인합니다." },
  "/settings/credentials": { title: "비밀번호·키", description: "관리자 비밀번호와 제공기관 키를 관리합니다." },
  "/settings": { title: "설정", description: "관리 화면 로그인 기록과 제공기관 키 상태를 확인하고, 관리자는 제공기관 키를 바꿉니다." },
  "/api-test": { title: "API 점검", description: "이 화면은 저장 데이터 조회 경로만 테스트합니다. 수집·백업 API와 지도 상세의 별도 좌표 보정 경로는 여기에 노출하지 않습니다." },
} as const satisfies Record<
  (typeof SECURITY_NAV)[keyof typeof SECURITY_NAV]["href"] | "/ops" | (typeof NAV_GROUPS)[number]["items"][number]["href"] | (typeof SYSTEM_NAV)[keyof typeof SYSTEM_NAV]["href"],
  { title: string; description: string }
>;

/** 현재 경로가 속한 메뉴 항목의 제목·설명(없으면 undefined). */
export function getAdminPageHeading(pathname: string | null | undefined): { title: string; description: string } | undefined {
  if (pathname === "/ops") return PAGE_HEADINGS["/ops"];
  if (pathname) {
    if (isActive(pathname, "/collections")) return OPS_EXTENSIONS.collections;
    const extension = Object.values(OPS_EXTENSIONS).find(item => isActive(pathname, item.href));
    if (extension) return extension;
  }
  const item = getActiveAdminItem(pathname);
  return item ? PAGE_HEADINGS[item.href] : undefined;
}
