import type { NextRequest } from "next/server";

import { adminWriteBody, proxyAdminApi } from "@/lib/admin-api";
import { isAllowedOrigin } from "@/lib/origin";

/** provider 키 상태(viewer 이상). 원문은 API가 내지 않는다. */
export async function GET(request: NextRequest) {
  return proxyAdminApi(request, "/v1/admin/settings");
}

/** provider 키 쓰기(admin, API가 판정). 빈 값은 유지다. */
export async function PATCH(request: NextRequest) {
  const body = await adminWriteBody(request, isAllowedOrigin);
  if (typeof body !== "string") return body;
  return proxyAdminApi(request, "/v1/admin/settings", { method: "PATCH", body });
}
