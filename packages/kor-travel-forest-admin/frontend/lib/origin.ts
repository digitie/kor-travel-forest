import { normalizeOrigin, parseOriginList } from "@kor-travel/ui/admin-request";
import type { NextRequest } from "next/server";

/**
 * 상태 변경 요청의 Origin이 설정한 공개 출처인가. 출처 정규화는 `@kor-travel/ui/admin-request`가 정본이다.
 * 설정이 비었으면 개발에서만 요청 자신의 출처를 허용한다(운영은 거절).
 */
export function isAllowedOrigin(
  request: NextRequest,
  configuredOrigins = process.env.FOREST_UI_PUBLIC_ORIGINS ?? process.env.FOREST_UI_PUBLIC_ORIGIN ?? "",
) {
  const origin = normalizeOrigin(request.headers.get("origin") ?? "");
  if (!origin) return false;
  if (configuredOrigins.trim()) return parseOriginList(configuredOrigins).includes(origin);
  return process.env.NODE_ENV !== "production" && origin === request.nextUrl.origin;
}
