import type { NextRequest } from "next/server";

import { adminReply, proxyAdminApi } from "@/lib/admin-api";
import { isAllowedOrigin } from "@/lib/origin";

export function POST(request: NextRequest) {
  if (!isAllowedOrigin(request)) return adminReply("허용되지 않은 요청입니다.", 403);
  return proxyAdminApi(request, "/v1/admin/api-checks/database", { method: "POST" });
}
