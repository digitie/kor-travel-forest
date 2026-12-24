import type { Metadata } from "next";
import { ADMIN_HOME_MENU_LABEL } from "@kor-travel/ui/admin-menu";

import { OperationsHome } from "@/components/operations-home";

// 최상위 layout의 제목 틀은 같은 폴더의 화면에 적용되지 않아 모두 적는다.
export const metadata: Metadata = { title: `${ADMIN_HOME_MENU_LABEL} · kor-travel-forest admin` };

export default function HomePage() { return <OperationsHome />; }
