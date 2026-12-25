import { randomUUID } from "node:crypto";
import { NextResponse, type NextRequest } from "next/server";

import { deniedReply, requestAdmin } from "./auth";
import { adminHeaders, opsAdminToken } from "./ops-admin";
import { boundedText, fetchNoStore } from "./upstream";

const NO_STORE = { "cache-control": "no-store, private" };

export const adminReply = (detail: string, status: number, requestId?: string) =>
  NextResponse.json({ detail, ...requestId && { request_id: requestId } }, { status, headers: { ...NO_STORE, ...requestId && { "x-request-id": requestId } } });

/**
 * 관리 API(`/v1/admin/*`) 중계. 세션 확인 → 관리자 토큰·로그인한 계정의 이름과 권한을 BFF가 직접 싣는다.
 * 브라우저가 보낸 같은 이름의 헤더는 전달하지 않는다(새 헤더만 만든다). 역할 판정은 API가 한다(403을 그대로 돌려준다).
 */
export async function proxyAdminApi(request: NextRequest, path: string, init: { method?: string; body?: string } = {}) {
  const admin = await requestAdmin(request);
  if ("status" in admin) return deniedReply(admin);
  const token = opsAdminToken();
  const requestId = randomUUID();
  if (!token) return adminReply("관리 API가 설정되지 않았습니다.", 503, requestId);
  const base = process.env.FOREST_API_INTERNAL_URL ?? "http://127.0.0.1:12402";
  const target = new URL(path, base);
  request.nextUrl.searchParams.forEach((value, key) => target.searchParams.append(key, value));
  try {
    const response = await fetchNoStore(target, {
      method: init.method ?? "GET",
      headers: {
        accept: "application/json, application/problem+json",
        "x-request-id": requestId,
        // 한글 등 Latin-1 밖 이름도 HTTP 헤더에 실을 수 있게 퍼센트 인코딩한다(API가 표시용으로 되돌린다).
        ...adminHeaders({ token, actor: encodeURIComponent(admin.actor), roles: admin.roles }),
        ...(init.body !== undefined ? { "content-type": "application/json" } : {}),
      },
      ...(init.body !== undefined ? { body: init.body } : {}),
    });
    return new NextResponse(response.body, {
      status: response.status,
      headers: { ...NO_STORE, "content-type": response.headers.get("content-type") ?? "application/json", "x-request-id": response.headers.get("x-request-id") ?? requestId },
    });
  } catch {
    return adminReply("관리 API에 연결하지 못했습니다.", 502, requestId);
  }
}

/** 쓰기 요청 공통 검사: 같은 출처, JSON, 본문 상한. 통과하면 본문 문자열, 아니면 응답. */
export async function adminWriteBody(request: NextRequest, isAllowedOrigin: (request: NextRequest) => boolean, maxBytes = 16_384) {
  if (!isAllowedOrigin(request)) return adminReply("허용되지 않은 요청입니다.", 403);
  if (!request.headers.get("content-type")?.startsWith("application/json")) return adminReply("JSON 요청만 허용합니다.", 415);
  const raw = await boundedText(request, maxBytes);
  if (raw === null) return adminReply("요청 본문이 너무 큽니다.", 413);
  return raw;
}
