import type { NextRequest } from "next/server";

import { adminReply, adminWriteBody, proxyAdminApi } from "@/lib/admin-api";
import { isAllowedOrigin } from "@/lib/origin";

export type KeyParams = { params: Promise<{ id: string }> };
const UUID = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i;

export async function relay(request: NextRequest, method: "GET" | "POST" | "PATCH" | "DELETE", context?: KeyParams, usage = false) {
  if (request.nextUrl.search || request.headers.has("x-ktf-api-key")) return adminReply("인증 정보나 검색 조건을 보낼 수 없습니다.", 400);
  let path = "/v1/admin/public-api-keys";
  if (context) {
    const { id } = await context.params;
    if (!UUID.test(id)) return adminReply("키 번호가 올바르지 않습니다.", 404);
    path += "/" + id + (usage ? "/usage" : "");
  }
  if (method === "POST" || method === "PATCH") {
    const body = await adminWriteBody(request, isAllowedOrigin);
    if (typeof body !== "string") return body;
    return proxyAdminApi(request, path, { method, body });
  }
  if (method === "DELETE" && !isAllowedOrigin(request)) return adminReply("허용되지 않은 요청입니다.", 403);
  return proxyAdminApi(request, path, { method });
}
