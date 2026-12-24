// 웹 이미지 안에서 비밀번호 저장소를 만들고 로그인, 비밀번호 변경, 계정 추가까지 되는지 본다. 네트워크와 백엔드는 필요 없다.
// 사용: docker run --rm -i --network none --entrypoint node <이미지> --input-type=module - < scripts/check-image-login.mjs
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { randomBytes } from "node:crypto";
import { mkdirSync } from "node:fs";
import { setTimeout as sleep } from "node:timers/promises";

import { hashAdminPassword } from "@kor-travel/ui/admin-password";
import { initializePasswordStore } from "@kor-travel/ui/admin-password-rotation";

const [first, next, secret] = Array.from({ length: 3 }, () => randomBytes(24).toString("base64url"));
const origin = "http://127.0.0.1:12405";
process.umask(0o077);
mkdirSync("/tmp/auth");
initializePasswordStore("/tmp/auth/password.sqlite", "admin");
const server = spawn(process.execPath, ["server.js"], {
  stdio: ["ignore", "inherit", "inherit"],
  env: {
    ...process.env,
    HOSTNAME: "127.0.0.1",
    PORT: "12405",
    FOREST_API_INTERNAL_URL: "http://127.0.0.1:9",
    FOREST_UI_USER: "admin",
    FOREST_UI_PASSWORD: await hashAdminPassword(first),
    FOREST_UI_PASSWORD_DB: "/tmp/auth/password.sqlite",
    FOREST_UI_SESSION_SECRET: secret,
    FOREST_UI_PUBLIC_ORIGINS: origin,
  },
});

const get = (path, cookie = "") => fetch(origin + path, { redirect: "manual", headers: { cookie } });
const post = (path, body, cookie = "") => fetch(origin + path, {
  method: "POST", headers: { "content-type": "application/json", origin, cookie }, body: JSON.stringify(body),
});
const login = (password, username = "admin") => post("/api/auth/login", { username, password });
const cookieOf = (response) => response.headers.get("set-cookie")?.split(";")[0] ?? "";

try {
  for (let left = 60; (await get("/login").catch(() => null))?.status !== 200; left -= 1) {
    assert(left > 0 && server.exitCode === null, "화면 서버가 뜨지 않는다");
    await sleep(500);
  }
  assert.equal((await get("/collections")).status, 307, "로그인 전에는 로그인 화면으로 보낸다");
  assert.equal((await login(next)).status, 401, "틀린 비밀번호");
  const signedIn = await login(first);
  assert.equal(signedIn.status, 200, "로그인");
  assert.equal((await get("/collections", cookieOf(signedIn))).status, 200, "로그인한 화면");
  const changed = await post("/api/auth/password", { current_password: first, new_password: next, expected_version: 0 }, cookieOf(signedIn));
  assert.equal(changed.status, 200, "비밀번호 변경");
  assert.equal((await login(first)).status, 401, "이전 비밀번호");
  const admin = cookieOf(await login(next));
  assert.equal((await (await get("/api/auth/accounts", admin)).json()).state, "ready", "계정 저장소");
  const created = await post("/api/auth/accounts",
    { action: "create", username: "second", roles: ["operator"], current_password: next }, admin);
  assert.equal(created.status, 200, "계정 추가");
  const second = await login((await created.json()).temporary, "second");
  assert.equal((await second.json()).next, "/password", "임시 비밀번호로 로그인");
  assert.equal((await get("/password", cookieOf(second))).status, 200, "비밀번호를 정하는 화면");
  assert.equal((await get("/collections", cookieOf(second))).headers.get("location"), "/password", "먼저 비밀번호를 정한다");
  console.log("이미지 안 로그인, 비밀번호 변경, 계정 추가 확인");
} finally {
  server.kill();
}
