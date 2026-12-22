import { hasAdminRole } from "@/lib/admin-roles";
import type { NextRequest } from "next/server";
import { adminPasswordRotation } from "@/lib/password-rotation";
import { isAllowedOrigin } from "@/lib/origin";
import { hasAdminSession } from "@/lib/auth";

export const runtime = "nodejs";

async function handle(request: NextRequest) {
  const authenticatedSession = await hasAdminSession(request);
  if (authenticatedSession && !hasAdminRole("admin")) {
    return Response.json({ error: "FORBIDDEN" }, { status: 403, headers: { "cache-control": "no-store" } });
  }
  return adminPasswordRotation().handle(
    request,
    authenticatedSession,
    request.headers.get("sec-fetch-site") !== "cross-site" && isAllowedOrigin(request),
  );
}

export { handle as GET, handle as POST };
