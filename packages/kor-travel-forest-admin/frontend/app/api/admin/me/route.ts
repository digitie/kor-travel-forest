import type { NextRequest } from "next/server";

import { proxyAdminApi } from "@/lib/admin-api";

/** rail 하단 AdminIdentity: 행위자와 역할 라벨(`GET /v1/admin/me`). */
export async function GET(request: NextRequest) {
  return proxyAdminApi(request, "/v1/admin/me");
}
