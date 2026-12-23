import { createAdminPageGate } from "@kor-travel/ui/admin-auth";
import { NextResponse, type NextRequest } from "next/server";

import { adminAuth } from "@/lib/admin-auth";
import { sanitizeLocalPath } from "@/lib/navigation";

const gate = createAdminPageGate({ ...adminAuth, sanitizeNext: sanitizeLocalPath });

export async function proxy(request: NextRequest) {
  const { pathname } = request.nextUrl;
  // `/api/`는 route마다 세션과 출처를 확인하고 자기 형식의 오류를 준다.
  if (pathname.startsWith("/api/") || pathname.startsWith("/_next/")) return NextResponse.next();
  return (await gate(request)) ?? NextResponse.next();
}

export const config = { matcher: ["/((?!favicon.ico).*)"] };
