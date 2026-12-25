import { issueOpsTicket, OPS_TICKET_TTL_SECONDS } from "@kor-travel/ui/ops-ticket";
import { NextRequest, NextResponse } from "next/server";

import { requestAdmin } from "@/lib/auth";
import { opsAdminHeaders, opsAdminToken, opsApiOrigin, opsLiveUrl } from "@/lib/ops-admin";
import { isAllowedOrigin } from "@/lib/origin";

const headers = { "cache-control": "no-store, private" };
const scopes = ["ops:read", "ops:logs", "ops:metrics"];
const issued = new Map<string, { reset: number; count: number }>();

function admit(sub: string) {
  const now = Date.now();
  for (const [key, bucket] of issued) if (bucket.reset <= now) issued.delete(key);
  const bucket = issued.get(sub);
  if (bucket) return ++bucket.count <= 10;
  if (issued.size >= 512) return false;
  issued.set(sub, { reset: now + 60_000, count: 1 });
  return true;
}

function reply(status: number, code: string) {
  return NextResponse.json({ code }, { status, headers });
}

export async function POST(request: NextRequest) {
  const admin = await requestAdmin(request);
  if ("status" in admin) return reply(admin.status, admin.code);
  const origin = request.headers.get("origin");
  const origins = process.env.KT_OPS_LIVE_ALLOWED_ORIGINS?.trim();
  if (!origin || !origins || request.headers.get("sec-fetch-site") !== "same-origin" || !isAllowedOrigin(request) ||
      !isAllowedOrigin(request, origins)) {
    return reply(403, "ORIGIN_DENIED");
  }
  const upstream = opsApiOrigin();
  const token = opsAdminToken();
  const keys = (process.env.KT_OPS_LIVE_TICKET_SECRET ?? "").split(",").map(key => key.trim()).filter(Boolean);
  if (!upstream || !token || !opsLiveUrl() || !keys.length || keys.some(key =>
    Buffer.byteLength(key) < 32 || key === token || key.startsWith("<") || key.endsWith(">"))) {
    return reply(404, "LIVE_UNAVAILABLE");
  }

  try {
    const parsed = new URL(origin);
    const loopback = ["localhost", "127.0.0.1", "[::1]"].includes(parsed.hostname);
    if ((parsed.protocol !== "https:" && !(parsed.protocol === "http:" && loopback)) || origin !== parsed.origin) {
      return reply(403, "ORIGIN_DENIED");
    }
    const identity = opsAdminHeaders(admin, token);
    if (!admit(identity.get("x-kor-travel-forest-actor")!)) return NextResponse.json({ code: "RATE_LIMITED" }, {
      status: 429, headers: { ...headers, "retry-after": "60" },
    });
    const response = await fetch(new URL("/v1/ops/live/session", upstream), {
      headers: identity,
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(5000),
    });
    if (!response.ok) return reply(503, "LIVE_UNAVAILABLE");
    const data: { sub?: string; scopes?: unknown; aud?: string } = await response.json();
    if (!data.sub || !/^u_[a-f0-9]{24}$/.test(data.sub) || !data.aud || !/^[a-z][a-z0-9-]{0,31}-ops-live$/.test(data.aud) ||
        !Array.isArray(data.scopes) || data.scopes.length !== scopes.length || !scopes.every(scope => data.scopes instanceof Array && data.scopes.includes(scope))) {
      return reply(503, "LIVE_UNAVAILABLE");
    }
    const ticket = await issueOpsTicket({ key: keys[0], aud: data.aud, sub: data.sub, scopes, origin: parsed.origin });
    return NextResponse.json({ ticket, expires_in: OPS_TICKET_TTL_SECONDS }, { headers });
  } catch {
    return reply(503, "LIVE_UNAVAILABLE");
  }
}
