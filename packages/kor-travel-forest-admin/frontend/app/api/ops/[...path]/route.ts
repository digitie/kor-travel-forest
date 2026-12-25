import { randomUUID } from "node:crypto";
import { NextRequest, NextResponse } from "next/server";

import { SESSION_COOKIE, sessionSecret } from "@/lib/session";
import { requestAdmin } from "@/lib/auth";
import { isAllowedOrigin } from "@/lib/origin";
import { opsAdminHeaders, opsAdminToken, opsApiOrigin } from "@/lib/ops-admin";

type Context = { params: Promise<{ path: string[] }> };

const UUID = "[a-f0-9]{8}-[a-f0-9]{4}-[47][a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}";
const idempotencyKey = new RegExp(`^${UUID}$`, "i");
const segment = /^[A-Za-z0-9._~:@-]{1,200}$/;
const getRoutes: Array<readonly [RegExp, string[]]> = [
  [/^(capabilities|overview|datasets|resources|dagster\/(catalog|schedules|diagnostics))$/, []],
  [/^dagster\/jobs\/[^/]+$/, []],
  [/^dagster\/runs$/, ["job_key", "status", "signature", "started_from", "started_to", "cursor", "page_size"]],
  [/^dagster\/runs\/[^/]+(?:\/stall)?$/, []],
  [/^dagster\/runs\/[^/]+\/events$/, ["cursor", "page_size", "min_level", "step_key", "errors_only"]],
  [/^collections(?:\/[^/]+)?$/, []],
  [/^collections\/[^/]+\/preview$/, ["cron", "window"]],
  [/^failures$/, ["state", "include_canceled", "cursor", "page_size"]],
  [/^failures\/[^/]+$/, []],
  [/^calls\/outbound$/, ["hours"]],
  [/^calls\/outbound\/list$/, ["target", "cursor", "page_size"]],
  [/^calls\/inbound$/, ["request_id", "cursor", "page_size"]],
  [/^calls\/[^/]+$/, []],
  [/^logs\/console$/, ["source", "minutes", "q", "min_level", "cursor", "page_size"]],
  [/^logs$/, ["source", "q", "min_level", "request_id", "run_id", "cursor", "page_size"]],
  [/^timeline\/[^/]+$/, ["local_only"]],
  [/^live\/events$/, ["subs", "max_events"]],
  [new RegExp(`^actions/${UUID}$`, "i"), []],
];
const recover = new RegExp(`^actions/${UUID}/recover$`, "i");
const NO_STORE = "no-store, private";
const MAX_BODY_BYTES = 16_384;
const MAX_QUERY_LENGTH = 24_576;

function problem(status: number, title: string, code: string, requestId: string) {
  return NextResponse.json({ type: "about:blank", title, status, code, request_id: requestId }, {
    status,
    headers: { "cache-control": NO_STORE, "content-type": "application/problem+json", "x-request-id": requestId },
  });
}

async function readBody(request: NextRequest): Promise<string | null> {
  if (Number(request.headers.get("content-length")) > MAX_BODY_BYTES) return null;
  const reader = request.body?.getReader();
  if (!reader) return "";
  const decoder = new TextDecoder("utf-8", { fatal: true });
  let size = 0;
  let result = "";
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) return result + decoder.decode();
      size += value.byteLength;
      if (size > MAX_BODY_BYTES) {
        await reader.cancel();
        return null;
      }
      result += decoder.decode(value, { stream: true });
    }
  } catch (error) {
    await reader.cancel().catch(() => undefined);
    throw error;
  } finally {
    reader.releaseLock();
  }
}

async function authorize(request: NextRequest, context: Context, allowed: (name: string) => string[] | undefined) {
  const requestId = randomUUID();
  const admin = await requestAdmin(request);
  if ("status" in admin) return problem(admin.status, admin.detail, admin.code, requestId);
  const { path } = await context.params;
  if (!path.length || path.some((part) => !segment.test(part) || part === "." || part === "..")) {
    return problem(404, "경로를 찾을 수 없습니다.", "NOT_FOUND", requestId);
  }

  const name = path.join("/");
  const permittedQuery = allowed(name);
  if (!permittedQuery) return problem(404, "경로를 찾을 수 없습니다.", "NOT_FOUND", requestId);

  const query = request.nextUrl.searchParams;
  if (request.nextUrl.search.length > MAX_QUERY_LENGTH ||
      [...query.keys()].some((key) => !permittedQuery.includes(key) || query.getAll(key).length !== 1)) {
    return problem(422, "허용되지 않은 조회 조건입니다.", "BAD_QUERY", requestId);
  }

  const token = opsAdminToken();
  if (!token) return problem(503, "운영 콘솔 연결 설정이 필요합니다.", "OPS_UNAVAILABLE", requestId);
  const headers = opsAdminHeaders(admin, token, requestId);

  return { path, name, query, headers, requestId };
}

type Authorized = Exclude<Awaited<ReturnType<typeof authorize>>, NextResponse>;

async function sessionRevision(cookie: string) {
  const key = await crypto.subtle.importKey(
    "raw", Buffer.from(sessionSecret()), { name: "HMAC", hash: "SHA-256" }, false, ["sign"],
  );
  const signature = await crypto.subtle.sign("HMAC", key, Buffer.from("forest/ops/session\0" + cookie));
  return Buffer.from(signature).toString("hex");
}

async function forward(request: NextRequest, auth: Authorized, init: RequestInit, timeout: number) {
  const { path, query, headers, requestId } = auth;


  try {
    const origin = opsApiOrigin();
    if (!origin) return problem(502, "운영 콘솔 API에 연결하지 못했습니다.", "OPS_UPSTREAM_UNAVAILABLE", requestId);
    const target = new URL(`/v1/ops/${path.map(encodeURIComponent).join("/")}`, origin);
    target.search = query.toString();
    const signal = AbortSignal.any([request.signal, AbortSignal.timeout(timeout)]);
    const upstream = await fetch(target, { ...init, headers, signal, redirect: "error", cache: "no-store" });
    const contentType = upstream.headers.get("content-type") ?? "";
    if (!/^application\/(?:problem\+)?json(?:;|$)/i.test(contentType)) {
      await upstream.body?.cancel();
      return problem(502, "운영 콘솔 응답을 확인할 수 없습니다.", "OPS_UPSTREAM_UNAVAILABLE", requestId);
    }
    const responseHeaders = new Headers({ "cache-control": NO_STORE, "content-type": contentType, "x-request-id": requestId });
    // 검증된 로그인 세션의 교체만 구분한다. 쿠키·사용자 이름은 브라우저에 노출하지 않는다.
    if (auth.name === "capabilities" && upstream.ok) {
      const revision = await sessionRevision(request.cookies.get(SESSION_COOKIE)!.value);
      responseHeaders.set("x-ops-session-revision", revision);
    }
    for (const name of ["idempotency-replayed", "retry-after"]) {
      const value = upstream.headers.get(name);
      if (value !== null) responseHeaders.set(name, value);
    }
    return new NextResponse(upstream.body, { status: upstream.status, headers: responseHeaders });
  } catch {
    return problem(502, "운영 콘솔 API에 연결하지 못했습니다.", "OPS_UPSTREAM_UNAVAILABLE", requestId);
  }
}

export async function GET(request: NextRequest, context: Context) {
  const auth = await authorize(request, context, name => getRoutes.find(([match]) => match.test(name))?.[1]);
  if (auth instanceof NextResponse) return auth;
  return forward(request, auth, {}, 30_000);
}

export async function POST(request: NextRequest, context: Context) {
  const auth = await authorize(request, context, name => name === "actions" || recover.test(name) ? [] : undefined);
  if (auth instanceof NextResponse) return auth;
  const { name, headers, requestId } = auth;
  let body: string;
  const fetchSite = request.headers.get("sec-fetch-site");
  if (!isAllowedOrigin(request) || (fetchSite !== null && fetchSite !== "same-origin")) {
    return problem(403, "허용되지 않은 요청입니다.", "ORIGIN_DENIED", requestId);
  }
  const contentType = request.headers.get("content-type")?.split(";", 1)[0].trim().toLowerCase();
  if (contentType !== "application/json") {
    return problem(415, "JSON 요청만 허용합니다.", "JSON_REQUIRED", requestId);
  }
  if (name === "actions") {
    const key = request.headers.get("idempotency-key");
    if (!key || !idempotencyKey.test(key)) {
      return problem(422, "동작의 멱등 키를 확인해 주세요.", "IDEMPOTENCY_KEY_INVALID", requestId);
    }
    headers.set("idempotency-key", key);
  }
  try {
    const raw = await readBody(request);
    if (raw === null) return problem(413, "요청 본문이 너무 큽니다.", "REQUEST_TOO_LARGE", requestId);
    const input: unknown = JSON.parse(raw);
    if (!input || typeof input !== "object" || Array.isArray(input)) {
      return problem(422, "JSON 객체를 보내 주세요.", "INVALID_REQUEST", requestId);
    }
    body = raw;
    headers.set("content-type", "application/json");
  } catch {
    return problem(422, "JSON 본문을 확인해 주세요.", "INVALID_REQUEST", requestId);
  }
  return forward(request, auth, { method: "POST", body }, 45_000);
}
