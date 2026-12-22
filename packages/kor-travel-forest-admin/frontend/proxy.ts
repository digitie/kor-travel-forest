import { NextResponse, type NextRequest } from "next/server";

import { SESSION_COOKIE } from "@/lib/session";

const PUBLIC_PATHS = new Set(["/login"]);

export function proxy(request: NextRequest) {
  const { pathname } = request.nextUrl;
  if (process.env.FOREST_UI_MODE === "public") {
    const api = pathname.startsWith("/api/public/forest/");
    const allowed = pathname === "/" || pathname === "/public/forest" || pathname === "/statistics" || pathname === "/public/forest/statistics" || api
      || pathname.startsWith("/_next/") || pathname.startsWith("/maplibre/")
      || pathname.startsWith("/fuel-brands/") || pathname === "/favicon.ico";
    if (!allowed) return new NextResponse(null, { status: 404 });
    const postOnly = pathname === "/api/public/forest/refresh" || pathname === "/api/public/forest/nearby";
    const methods = postOnly ? ["POST", "OPTIONS"] : ["GET", "HEAD", ...(api ? ["OPTIONS"] : [])];
    if (!methods.includes(request.method)) {
      return new NextResponse(null, { status: 405, headers: { Allow: methods.join(", ") } });
    }
    // 공개 주소는 `/`(지도)와 `/statistics`(지역별 통계)다. 실제 page는 /public/forest 아래에 있다.
    if (pathname === "/" || pathname === "/statistics") {
      const target = request.nextUrl.clone(); target.pathname = pathname === "/" ? "/public/forest" : "/public/forest/statistics";
      return NextResponse.rewrite(target);
    }
    return NextResponse.next();
  }
  if (pathname.startsWith("/api/") || pathname.startsWith("/_next/") || PUBLIC_PATHS.has(pathname)) {
    return NextResponse.next();
  }
  if (request.cookies.has(SESSION_COOKIE)) return NextResponse.next();
  const loginUrl = new URL("/login", request.url);
  loginUrl.searchParams.set("next", `${pathname}${request.nextUrl.search}`);
  return NextResponse.redirect(loginUrl);
}

export const config = { matcher: ["/((?!favicon.ico).*)"] };
