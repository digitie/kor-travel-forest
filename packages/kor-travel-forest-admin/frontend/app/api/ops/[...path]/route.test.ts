import { createHmac } from "node:crypto";
import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { adminSession, SESSION_COOKIE } from "@/lib/session";
import { GET, POST } from "./route";

const origin = "https://forest-admin.test";
const token = "t".repeat(40);
const key = "b97219fd-c37a-4725-b76a-bf5747be2013";
const context = (path: string) => ({ params: Promise.resolve({ path: path.split("/") }) });

beforeEach(() => {
  vi.stubEnv("FOREST_UI_PASSWORD", "password");
  vi.stubEnv("FOREST_UI_SESSION_SECRET", "s".repeat(40));
  vi.stubEnv("FOREST_UI_PUBLIC_ORIGIN", origin);
  vi.stubEnv("FOREST_UI_PUBLIC_ORIGINS", origin);
  vi.stubEnv("FOREST_API_INTERNAL_URL", "http://127.0.0.1:12402");
  vi.stubEnv("FOREST_ADMIN_WRITE_TOKEN", token);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

async function adminRequest(path: string, init: NonNullable<ConstructorParameters<typeof NextRequest>[1]> = {}) {
  const headers = new Headers(init.headers);
  const cookie = await adminSession().issue("admin");
  headers.set("cookie", `${SESSION_COOKIE}=${cookie}`);
  return new NextRequest(`${origin}/api/ops/${path}`, { ...init, headers });
}

describe("Ops BFF", () => {
  it("저장 로그의 허용된 조건만 전달하고 중복·추가 조건은 거절한다", async () => {
    const fetchMock = vi.fn().mockResolvedValue(Response.json({ data: { items: [] } }));
    vi.stubGlobal("fetch", fetchMock);
    const path = "logs/console";
    const params = new URLSearchParams({
      source: "all", minutes: "60", q: "IC 50%_&+", min_level: "ERROR", cursor: "first.1+/=", page_size: "9",
    });
    const response = await GET(await adminRequest(path + "?" + params), context(path));
    expect(response.status).toBe(200);
    const [url, init] = fetchMock.mock.calls[0] as [URL, RequestInit];
    expect(url.pathname).toBe("/v1/ops/logs/console");
    expect(url.searchParams.toString()).toBe(params.toString());
    expect(init.cache).toBe("no-store");
    for (const query of ["minutes=15&minutes=60", "actor=other", "run_id=x", "request_id=x"]) {
      expect((await GET(await adminRequest(path + "?" + query), context(path))).status).toBe(422);
    }
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("forwards only a session-derived actor, server request ID and allowed query", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response("{}", {
      headers: { "content-type": "application/json", "set-cookie": "bad=data", "x-secret": token },
    }));
    vi.stubGlobal("fetch", fetchMock);
    const request = await adminRequest("logs?source=system&page_size=10",
      { headers: { "x-request-id": "browser", "x-forest-admin-token": "fake", "x-forest-admin-actor": "fake", "x-forest-admin-actor-name": "fake" } });
    const response = await GET(request, context("logs"));
    expect(response.status).toBe(200);
    const [url, init] = fetchMock.mock.calls[0] as [URL, RequestInit];
    expect(url.href).toBe("http://127.0.0.1:12402/v1/ops/logs?source=system&page_size=10");
    expect(init.redirect).toBe("error");
    expect(init.cache).toBe("no-store");
    const headers = new Headers(init.headers);
    expect(headers.get("x-forest-admin-token")).toBe(token);
    expect(headers.get("x-forest-admin-actor")).toMatch(/^[a-f0-9]{64}$/);
    expect(headers.get("x-forest-admin-actor-name")).toBe("admin");
    // 옛 이름과 새 이름을 같은 값으로 함께 보낸다. 브라우저가 보낸 값은 어느 이름으로도 넘어가지 않는다.
    for (const [legacy, name] of [["token", "admin-proxy-secret"], ["actor", "actor"], ["actor-name", "actor-name"], ["roles", "roles"]]) {
      expect(headers.get(`x-kor-travel-forest-${name}`)).toBe(headers.get(`x-forest-admin-${legacy}`));
    }
    expect(headers.get("x-request-id")).not.toBe("browser");
    expect(headers.get("cookie")).toBeNull();
    expect(response.headers.get("x-request-id")).toBe(headers.get("x-request-id"));
    expect(response.headers.get("set-cookie")).toBeNull();
    expect(response.headers.get("x-secret")).toBeNull();
  });

  it("blocks unauthenticated requests, path escapes, extra query names and repeated keys", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    expect((await GET(new NextRequest(`${origin}/api/ops/overview`), context("overview"))).status).toBe(401);
    expect((await GET(await adminRequest("overview"), context("../admin/backups"))).status).toBe(404);
    const injected = { params: Promise.resolve({ path: ["dagster", "runs", "a/b"] }) };
    expect((await GET(await adminRequest("overview"), injected)).status).toBe(404);
    expect((await GET(await adminRequest("dagster/catalog?query=raw"), context("dagster/catalog"))).status).toBe(422);
    expect((await GET(await adminRequest("logs?source=system&source=audit"), context("logs"))).status).toBe(422);
    expect((await GET(await adminRequest("live"), context("live"))).status).toBe(404);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it.each(["dagster/diagnostics", "resources"])("permits only an authenticated, query-free GET for %s", async path => {
    const upstream = vi.fn().mockResolvedValue(Response.json({ data: {} }));
    vi.stubGlobal("fetch", upstream);
    const anonymous = new NextRequest(`${origin}/api/ops/${path}`);
    expect((await GET(anonymous, context(path))).status).toBe(401);
    expect((await GET(await adminRequest(`${path}?location=foreign`), context(path))).status).toBe(422);
    expect((await POST(await adminRequest(path, { method: "POST" }), context(path))).status).toBe(404);
    expect((await GET(await adminRequest(path), context(path))).status).toBe(200);
    expect(upstream).toHaveBeenCalledTimes(1);
    expect(String(upstream.mock.calls[0][0])).toBe(`http://127.0.0.1:12402/v1/ops/${path}`);
    expect(upstream.mock.calls[0][1].headers.get("x-forest-admin-token")).toBe(token);
  });

  it("forwards a cron with spaces to the collection preview and nothing else", async () => {
    const upstream = vi.fn().mockResolvedValue(Response.json({ data: {} }));
    vi.stubGlobal("fetch", upstream);
    const path = "collections/shelter_collection_job_schedule";
    expect((await GET(await adminRequest(`${path}/preview?cron=30+2+20+*+*&window=w-1`), context(`${path}/preview`))).status).toBe(200);
    expect(upstream.mock.calls[0][0].searchParams.get("cron")).toBe("30 2 20 * *");
    expect((await GET(await adminRequest(`${path}?cron=x`), context(path))).status).toBe(422);
    expect((await GET(await adminRequest(`${path}/edit`), context(`${path}/edit`))).status).toBe(404);
    expect(upstream).toHaveBeenCalledTimes(1);
  });

  it("requires first-party JSON actions and forwards idempotency and replay", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response("{}", {
      status: 202, headers: { "content-type": "application/json", "idempotency-replayed": "true", "retry-after": "2" },
    }));
    vi.stubGlobal("fetch", fetchMock);
    const write = { method: "POST", body: JSON.stringify({ action: "job.launch" }) };
    const baseHeaders = { "content-type": "application/json", "idempotency-key": key, origin };
    expect((await POST(await adminRequest("actions", {
      ...write, headers: { ...baseHeaders, origin: "https://unrelated.test" },
    }), context("actions"))).status).toBe(403);
    expect((await POST(await adminRequest("actions", {
      ...write, headers: { ...baseHeaders, "sec-fetch-site": "same-site" },
    }), context("actions"))).status).toBe(403);
    expect((await POST(await adminRequest("actions", {
      ...write, headers: { ...baseHeaders, "idempotency-key": "bad" },
    }), context("actions"))).status).toBe(422);
    const response = await POST(await adminRequest("actions", {
      ...write, headers: { ...baseHeaders, "sec-fetch-site": "same-origin" },
    }), context("actions"));
    expect(response.status).toBe(202);
    expect(new Headers(fetchMock.mock.calls[0][1].headers).get("idempotency-key")).toBe(key);
    expect(fetchMock.mock.calls[0][1].body).toBe(write.body);
    expect(response.headers.get("idempotency-replayed")).toBe("true");
    expect(response.headers.get("retry-after")).toBe("2");
  });

  it("rejects oversized actions and does not send a write to a read route", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const init = { method: "POST", body: JSON.stringify({ reason: "한".repeat(10_000) }),
      headers: { "content-type": "application/json", "idempotency-key": key, origin } };
    expect((await POST(await adminRequest("actions", init), context("actions"))).status).toBe(413);
    expect((await POST(await adminRequest("overview", init), context("overview"))).status).toBe(404);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("uses the saved action path for recovery without sending a second idempotency key", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response("{}", {
      status: 409, headers: { "content-type": "application/problem+json" },
    }));
    vi.stubGlobal("fetch", fetchMock);
    const path = `actions/${key}/recover`;
    const response = await POST(await adminRequest(path, { method: "POST", body: "{}",
      headers: { "content-type": "application/json", "idempotency-key": "ignored", origin } }), context(path));
    expect(response.status).toBe(409);
    expect(response.headers.get("content-type")).toBe("application/problem+json");
    expect(new Headers(fetchMock.mock.calls[0][1].headers).get("idempotency-key")).toBeNull();
  });

  it("does not expose upstream HTML, response cookies or redirects", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("<html>private</html>", {
      status: 503, headers: { "content-type": "text/html" },
    })));
    const response = await GET(await adminRequest("overview"), context("overview"));
    expect(response.status).toBe(502);
    expect(await response.text()).not.toContain("<html>");
  });
});

it("권한 응답은 새 요청 ID와 별개로 같은 로그인에 같은 불투명 기준을 준다", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => Response.json({ data: {} })));
  const request = await adminRequest("capabilities");
  const first = await GET(request, context("capabilities"));
  const second = await GET(request, context("capabilities"));
  const key = first.headers.get("x-ops-session-revision");
  const cookie = request.cookies.get(SESSION_COOKIE)!.value;
  const expected = createHmac("sha256", "s".repeat(40)).update("forest/ops/session\0").update(cookie).digest("hex");
  expect(key).toBe(expected);
  expect(second.headers.get("x-ops-session-revision")).toBe(key);
  expect(second.headers.get("x-request-id")).not.toBe(first.headers.get("x-request-id"));
  expect(first.headers.has("set-cookie")).toBe(false);
  const other = await GET(await adminRequest("overview"), context("overview"));
  expect(other.headers.has("x-ops-session-revision")).toBe(false);
});
