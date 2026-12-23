import { pbkdf2Sync, randomBytes, randomUUID } from "node:crypto";
import { mkdtempSync, rmSync, unlinkSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { initializePasswordStore } from "@kor-travel/ui/admin-password-rotation";
import { NextRequest } from "next/server";
import { afterEach, expect, it, vi } from "vitest";

import { POST as login } from "../login/route";
import { POST as logout } from "../logout/route";
import { GET, POST } from "./route";

const origin = "https://admin.test";
const actor = "operator-test";

function request(path: string, cookie = "", body?: object) {
  return new NextRequest(origin + "/api/auth/" + path, {
    headers: { cookie, origin, "content-type": "application/json" },
    method: body ? "POST" : "GET",
    body: body && JSON.stringify(body),
  });
}

afterEach(() => vi.unstubAllEnvs());

it("관리자 세션과 Origin을 검증하고 교체 뒤 초기 해시로 돌아가지 않는다", async () => {
  const directory = mkdtempSync(join(tmpdir(), "rotation-"));
  const path = join(directory, "password.sqlite");
  const current = randomUUID();
  const next = randomUUID();
  const salt = randomBytes(16);
  const digest = pbkdf2Sync(current, salt, 100000, 32, "sha256");
  const hash = ["pbkdf2_sha256", 100000, salt.toString("base64url"), digest.toString("base64url")].join("$");
  vi.stubEnv("FOREST_UI_USER", actor);
  vi.stubEnv("FOREST_ADMIN_SESSION_ROLES", "admin");
  vi.stubEnv("FOREST_UI_SESSION_SECRET", randomUUID() + randomUUID());
  vi.stubEnv("FOREST_UI_PUBLIC_ORIGINS", origin);
  vi.stubEnv("FOREST_UI_PASSWORD", hash);
  vi.stubEnv("FOREST_UI_PASSWORD_DB", undefined);
  vi.stubEnv("FOREST_ADMIN_WRITE_TOKEN", undefined);
  const signIn = (password: string) => login(request("login", "", { username: actor, password }));
  try {
    const cookieOf = (response: Response) => response.headers.get("set-cookie")!.split(";")[0];
    const session = await signIn(current);
    expect(session.status).toBe(200);
    let cookie = cookieOf(session);
    const read = (device = cookie) => GET(request("password", device));
    const off = await read();
    expect(off.status).toBe(200);
    expect(await off.json()).toEqual({ state: "unconfigured" });
    vi.stubEnv("FOREST_UI_PASSWORD_DB", path);
    expect((await signIn(current)).status).toBe(503);
    initializePasswordStore(path, actor);
    vi.stubEnv("FOREST_UI_PASSWORD", undefined);
    vi.stubEnv("FOREST_UI_PASSWORD", current);
    expect((await signIn(current)).status).toBe(503);
    vi.stubEnv("FOREST_UI_PASSWORD", hash.replace("$100000$", "$2000001$"));
    expect((await signIn(current)).status).toBe(503);
    vi.stubEnv("FOREST_UI_PASSWORD", hash);
    expect((await GET(request("password"))).status).toBe(401);
    vi.stubEnv("FOREST_UI_USER", "other");
    expect((await read()).status).toBe(401);
    vi.stubEnv("FOREST_UI_USER", actor);
    const change = (password = current, version = 0) => request("password", cookie, {
      current_password: password, new_password: next, expected_version: version,
    });
    vi.stubEnv("FOREST_ADMIN_SESSION_ROLES", "operator");
    expect((await POST(change())).status).toBe(403);
    vi.stubEnv("FOREST_ADMIN_SESSION_ROLES", "admin");
    const missing = change();
    missing.headers.delete("origin");
    expect((await POST(missing)).status).toBe(403);
    const cross = change();
    cross.headers.set("origin", "https://other.test");
    expect((await POST(cross)).status).toBe(403);
    expect(await (await read()).json()).toEqual({ version: 0 });
    const otherDevice = cookieOf(await signIn(current));
    expect((await read(otherDevice)).status).toBe(200);
    const changed = await POST(change());
    expect(await changed.json()).toEqual({ version: 1 });
    // 바꾼 기기만 새 세션을 받고, 먼저 로그인한 기기는 모두 끊긴다.
    expect([(await read()).status, (await read(otherDevice)).status]).toEqual([401, 401]);
    cookie = cookieOf(changed);
    expect((await read()).status).toBe(200);
    expect((await POST(change())).status).toBe(409);
    expect((await signIn(current)).status).toBe(401);
    vi.stubEnv("FOREST_UI_PASSWORD", undefined);
    expect((await signIn(next)).status).toBe(200);
    for (let i = 0; i < 5; i++) {
      expect((await POST(change(randomUUID(), 1))).status).toBe(403);
    }
    expect((await POST(change(randomUUID(), 1))).status).toBe(429);
    await logout(request("logout", cookie, {}));
    expect((await read()).status).toBe(401);
    unlinkSync(path);
    vi.stubEnv("FOREST_UI_PASSWORD", hash);
    expect((await signIn(current)).status).toBe(503);
  } finally {
    rmSync(directory, { recursive: true, force: true });
  }
}, 15000);
