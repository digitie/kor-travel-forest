import { readBoundedText } from "@kor-travel/ui/admin-request";
import { NextResponse, type NextRequest } from "next/server";

const bounds = ["min_longitude", "min_latitude", "max_longitude", "max_latitude"];
const listKeys = new Set(["q", "limit", "offset", "generation", ...bounds]);
const headers = { "cache-control": "no-store", "x-content-type-options": "nosniff" };

function validQuery(search: URLSearchParams, list: boolean) {
  if (search.size !== new Set(search.keys()).size) return false;
  for (const [key, value] of search) {
    if (key === "generation") {
      if (!/^[0-9a-f]{64}$/.test(value)) return false;
    } else if (!list || !listKeys.has(key)) return false;
  }
  const q = search.get("q") ?? "";
  if ([...q].length > 100 || q.includes("\0")) return false;
  const limit = search.get("limit") ?? "100";
  const offset = search.get("offset") ?? "0";
  if (!/^\d+$/.test(limit) || Number(limit) < 1 || Number(limit) > 1000
    || !/^\d+$/.test(offset) || Number(offset) > 10_000_000) return false;
  if (!bounds.some(key => search.has(key))) return true;
  const values = bounds.map(key => search.get(key) ?? "");
  if (!values.every(value => /^-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?$/.test(value))) return false;
  const [west, south, east, north] = values.map(Number);
  return west >= -180 && west <= east && east <= 180 && south >= -90 && south <= north && north <= 90;
}

export async function GET(request: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  if (process.env.FOREST_UI_MODE !== "ev") return new NextResponse(null, { status: 404 });
  const { path } = await context.params;
  const health = path.length === 1 && path[0] === "health";
  const list = path.length === 1 && path[0] === "stations";
  const detail = path.length === 2 && path[0] === "stations" && /^[A-Za-z0-9_-]{1,64}$/.test(path[1]);
  if (!health && !list && !detail) return new NextResponse(null, { status: 404 });
  const search = request.nextUrl.searchParams;
  if (health ? search.size !== 0 : !validQuery(search, list)) return new NextResponse(null, { status: 422, headers });

  try {
    // 관리자 백엔드로 직접 우회하지 않는다. 공개 게이트웨이로만 새 요청을 보낸다.
    const base = process.env.BACKEND_INTERNAL_URL ?? "http://127.0.0.1:12309";
    if (!/^http:\/\/127\.0\.0\.1:12309\/?$/.test(base)) throw new Error("충전소 게이트웨이 주소 오류");
    const target = new URL(health ? "/health" : "/v1/forest/ev/" + path.join("/"), base);
    target.search = search.toString();
    const response = await fetch(target, {
      headers: { accept: "application/json", "accept-encoding": "identity" },
      credentials: "omit", redirect: "error", cache: "no-store",
      signal: AbortSignal.any([request.signal, AbortSignal.timeout(30_000)]),
    });
    if (!response.ok) {
      if (response.status === 503) {
        const text = await readBoundedText(response, 64 * 1024);
        if (text && text.trimStart().startsWith("{") && JSON.parse(text)?.code === "EXPORT_NO_HISTORY") {
          return NextResponse.json({ code: "EXPORT_NO_HISTORY" }, { status: 503, headers });
        }
      } else await response.body?.cancel();
      const output = new Headers(headers);
      const retry = response.headers.get("retry-after");
      if (retry && /^\d+$/.test(retry)) output.set("retry-after", retry);
      return new NextResponse(null, { status: response.status, headers: output });
    }
    const body = await readBoundedText(response, 16 * 1024 * 1024);
    if (body === null || !response.headers.get("content-type")?.startsWith("application/json")) {
      throw new Error("충전소 응답 오류");
    }
    return new NextResponse(body, { headers: { ...headers, "content-type": "application/json" } });
  } catch {
    return new NextResponse(null, { status: 502, headers });
  }
}
