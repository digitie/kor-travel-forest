import { adminHomeItem, buildAdminMenu } from "@kor-travel/ui/admin-menu";
import type { AppMenuGroup } from "@kor-travel/ui/app-menu";

import { NAV_GROUPS, SECURITY_NAV, SYSTEM_NAV } from "@/components/admin-nav";

const [HOME, ...DOMAINS] = NAV_GROUPS;
type NavLink = (typeof DOMAINS)[number]["items"][number];
const menuItem = ({ href, label, icon: Icon }: NavLink) => ({ id: href, href, label, icon: <Icon aria-hidden="true" className="size-4" /> });

// 표준 항목의 이름과 아이콘은 공용이 채운다.
const standardItem = ({ href }: { href: string }) => ({ id: href, href });

const DOMAIN_GROUPS: AppMenuGroup[] = DOMAINS.map((group) => ({
  id: `domain-${group.section}`, label: group.group, items: group.items.map(menuItem),
}));
const SYSTEM = {
  settings: standardItem(SYSTEM_NAV.settings),
  apiCheck: standardItem(SYSTEM_NAV.apiCheck),
};

/** 공용 표준 순서(홈 → 도메인 → 수집 파이프라인 → 모니터링 → 앱 전용 링크(숲·산 운영 도구) → 시스템, common AC-1). */
export function forestMenuGroups(opsGroups: readonly AppMenuGroup[]): AppMenuGroup[] {
  // 운영 메뉴 조회 실패 안내는 ops 그룹이 아니므로 표준 순서 밖에서 시스템 앞에 둔다.
  const recovery = opsGroups.filter(group => group.id === "menu-recovery");
  const groups = buildAdminMenu({
    home: HOME.items.map(item => adminHomeItem(standardItem(item))), domains: DOMAIN_GROUPS,
    security: { audit: standardItem(SECURITY_NAV.audit), credentials: standardItem(SECURITY_NAV.credentials) },
    ops: opsGroups.filter(group => group.id !== "menu-recovery"), system: SYSTEM,
  });
  if (recovery.length) groups.splice(groups.findIndex(group => group.id === "system"), 0, ...recovery);
  return groups;
}
