import { AdminFirstPasswordPage } from "@kor-travel/ui/settings-accounts";

import { ADMIN_BRAND, ADMIN_RAIL_SERVICE } from "@/components/admin-nav";

/** 임시 비밀번호로 로그인한 계정이 먼저 오는 화면. 공개 경로가 아니다. */
export default function PasswordPage() {
  return <AdminFirstPasswordPage brand={ADMIN_BRAND} railService={ADMIN_RAIL_SERVICE} />;
}
