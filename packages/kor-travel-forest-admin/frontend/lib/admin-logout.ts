import { createOpsSessionEvents } from "@kor-travel/ui/ops";

// 로그아웃 알림은 화면 폐기용이다. 권한은 항상 BFF에서 다시 확인한다.
export const {
  invalidate: discardAdminView, logout: notifyAdminLogout, subscribe: onAdminLogout,
} = createOpsSessionEvents("kor-travel-forest:admin-logout");
