import type { NextRequest } from "next/server";

import { proxyAdminApi } from "@/lib/admin-api";

/** 로그인 기록(최신순, `limit`·`before_id`). 기록 쓰기는 login/logout route만 서버 쪽에서 한다. */
export async function GET(request: NextRequest) {
  return proxyAdminApi(request, "/v1/admin/auth-events");
}
