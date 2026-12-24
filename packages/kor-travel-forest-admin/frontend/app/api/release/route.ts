import { NextRequest, NextResponse } from "next/server";

import { deniedReply, requestAdmin } from "@/lib/auth";

export const dynamic = "force-dynamic";

// 배포 candidate와 실제 실행 이미지를 대조하는 live E2E 전용 인증 API다.
export async function GET(request: NextRequest) {
  const admin = await requestAdmin(request);
  if ("status" in admin) return deniedReply(admin);
  return NextResponse.json({ releaseSha: process.env.FOREST_ADMIN_RELEASE_SHA ?? "unknown" }, {
    headers: { "cache-control": "no-store, private" },
  });
}
