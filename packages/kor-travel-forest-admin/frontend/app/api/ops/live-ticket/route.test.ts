import { createHmac } from "node:crypto";
import { NextRequest } from "next/server";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { createSessionValue, SESSION_COOKIE } from "@/lib/session";
import { POST } from "./route";

const origin = "https://ops.test";
const sub = "u_" + "a".repeat(24);
const secret = "live-only-key-".repeat(3);
const adminToken = "admin-only-key-".repeat(3);
const scopes = ["ops:read", "ops:logs", "ops:metrics"];

beforeEach(() => {
  vi.stubEnv("FOREST_UI_PASSWORD", "fixture");
  vi.stubEnv("FOREST_UI_SESSION_SECRET", "s".repeat(40));
  vi.stubEnv("FOREST_UI_PUBLIC_ORIGINS", origin);
  vi.stubEnv("FOREST_ADMIN_WRITE_TOKEN", adminToken);
  vi.stubEnv("KT_OPS_LIVE_ALLOWED_ORIGINS", origin);
  vi.stubEnv("KT_OPS_LIVE_TICKET_SECRET", secret);
  vi.stubEnv("FOREST_OPS_LIVE_URL", "wss://api.test/v1/ops/live");
  vi.stubEnv("FOREST_API_INTERNAL_URL", "http://127.0.0.1:12402");
});
afterEach(() => { vi.unstubAllEnvs(); vi.unstubAllGlobals(); });

async function request(headers: HeadersInit = {}, authenticated = true) {
  const input = new Headers({ origin, "sec-fetch-site": "same-origin", ...headers });
  if (authenticated) input.set("cookie", `${SESSION_COOKIE}=${await createSessionValue("admin")}`);
  return new NextRequest(`${origin}/api/ops/live-ticket?sub=browser-supplied`, { method: "POST", headers: input });
}

test("binds a one-use ticket to the internal principal, scope, audience and exact origin", async () => {
  const upstream = vi.fn().mockImplementation(() => Response.json({ sub, scopes, aud: "forest-ops-live" }));
  vi.stubGlobal("fetch", upstream);
  const reply = await POST(await request());
  expect(reply.status).toBe(200);
  expect(reply.headers.get("cache-control")).toContain("no-store");
  const { ticket } = await reply.json();
  const [version, payload, signature] = ticket.split(".");
  expect(version).toBe("kt1");
  const claims = JSON.parse(Buffer.from(payload, "base64url").toString("utf8"));
  expect(claims).toMatchObject({ sub, scopes, aud: "forest-ops-live", origin });
  expect(claims.exp - claims.iat).toBe(30);
  expect([payload, version + "." + payload].map(content => createHmac("sha256", secret).update(content).digest("base64url")))
    .toContain(signature);
  expect(String(upstream.mock.calls[0][0])).toBe("http://127.0.0.1:12402/v1/ops/live/session");
  expect(upstream.mock.calls[0][1].headers.get("x-forest-admin-token")).toBe(adminToken);
  expect(upstream.mock.calls[0][1].headers.get("x-forest-admin-actor")).toMatch(/^[a-f0-9]{64}$/);
});

test("rejects missing sessions, foreign origins and reused admin signing keys before forwarding", async () => {
  const upstream = vi.fn();
  vi.stubGlobal("fetch", upstream);
  expect((await POST(await request({}, false))).status).toBe(401);
  expect((await POST(await request({ origin: "https://attacker.test" }))).status).toBe(403);
  expect((await POST(await request({ "sec-fetch-site": "cross-site" }))).status).toBe(403);
  vi.stubEnv("KT_OPS_LIVE_TICKET_SECRET", adminToken);
  expect((await POST(await request())).status).toBe(404);
  expect(upstream).not.toHaveBeenCalled();
});
