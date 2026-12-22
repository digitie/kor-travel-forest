import { NextResponse, type NextRequest } from "next/server";

import { SESSION_COOKIE } from "@/lib/session";

const PUBLIC_PATHS = new Set(["/login"]);

export function proxy(request: NextRequest) {
  const { pathname } = request.nextUrl;
  if (process.env.FOREST_UI_MODE === "ev") {
    const api = /^\/api\/public\/ev\/(?:health|stations(?:\/[A-Za-z0-9_-]{1,64})?)$/.test(pathname);
    const asset = pathname.startsWith("/_next/static/") || pathname.startsWith("/maplibre/")
      || (process.env.NODE_ENV === "development" && pathname === "/_next/webpack-hmr");
    if (!api && !asset && pathname !== "/" && pathname !== "/public/ev") return new NextResponse(null, { status: 404 });
    const methods = api ? ["GET", "HEAD", "OPTIONS"] : ["GET", "HEAD"];
    if (!methods.includes(request.method)) {
      return new NextResponse(null, { status: 405, headers: { Allow: methods.join(", ") } });
    }
    if (pathname !== "/") return NextResponse.next();
    const target = request.nextUrl.clone();
    target.pathname = "/public/ev";
    return NextResponse.rewrite(target);
  }
  if (process.env.FOREST_UI_MODE === "fuel") {
    const api = pathname.startsWith("/api/public/fuel/");
    const allowed = pathname === "/" || pathname === "/public/fuel" || pathname === "/statistics" || pathname === "/public/fuel/statistics" || api
      || pathname.startsWith("/_next/") || pathname.startsWith("/maplibre/")
      || pathname.startsWith("/fuel-brands/") || pathname === "/favicon.ico";
    if (!allowed) return new NextResponse(null, { status: 404 });
    const postOnly = pathname === "/api/public/fuel/refresh" || pathname === "/api/public/fuel/nearby";
    const methods = postOnly ? ["POST", "OPTIONS"] : ["GET", "HEAD", ...(api ? ["OPTIONS"] : [])];
    if (!methods.includes(request.method)) {
      return new NextResponse(null, { status: 405, headers: { Allow: methods.join(", ") } });
    }
    // 공개 주소는 `/`(지도)와 `/statistics`(지역별 통계)다. 실제 page는 /public/fuel 아래에 있다.
    if (pathname === "/" || pathname === "/statistics") {
      const target = request.nextUrl.clone(); target.pathname = pathname === "/" ? "/public/fuel" : "/public/fuel/statistics";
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
