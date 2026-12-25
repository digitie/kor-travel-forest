import { randomUUID } from "node:crypto";
import { NextRequest, NextResponse } from "next/server";

import { adminReply } from "@/lib/admin-api";
import { deniedReply, requestAdmin } from "@/lib/auth";
import { opsAdminHeaders, opsAdminToken } from "@/lib/ops-admin";
import { fetchNoStore, forestUpstreamUrl } from "@/lib/upstream";

export async function GET(request: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  const admin = await requestAdmin(request);
  if ("status" in admin) return deniedReply(admin);
  const { path } = await context.params; const target = forestUpstreamUrl(path, request.nextUrl.searchParams);
  if (!target) return NextResponse.json({ detail: "허용되지 않은 forest API 경로입니다." }, { status: 404 });
  const token = opsAdminToken();
  const requestId = randomUUID();
  if (!token && path.join("/") !== "forest/providers") return adminReply("관리 API가 설정되지 않았습니다.", 503, requestId);
  const headers = { ...(token ? Object.fromEntries(opsAdminHeaders(admin, token, requestId)) : { "x-request-id": requestId }), accept: request.headers.get("accept") ?? "application/json" };
  try {
    // 브라우저가 이전 지도 조회를 취소하면(request.signal) upstream 요청·본문 스트림도 함께 끊는다. 30초 상한은 그대로다.
    const response = await fetchNoStore(target, { headers, signal: request.signal });
    const retryAfter = response.headers.get("retry-after");
    return new NextResponse(response.body, { status: response.status, headers: { "cache-control": "no-store, private", "content-type": response.headers.get("content-type") ?? "application/json", "retry-after": retryAfter ?? "", "x-request-id": response.headers.get("x-request-id") ?? requestId } });
  } catch { return adminReply("forest API에 연결하지 못했습니다.", 502, requestId); }
}
