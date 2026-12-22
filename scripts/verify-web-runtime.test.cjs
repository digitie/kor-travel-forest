// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { importPasswordModules, inspectFiles, verifyIdentity } = require("./verify-web-runtime.cjs");

function fixture(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "forest-runtime-contract-"));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const entries = {
    "package.json": JSON.stringify({ name: "fixture-only", dependencies: { next: "16.5.3" } }),
    "server.js": "fixture-not-a-server",
    ".next/BUILD_ID": "fixture-build",
    ".next/routes-manifest.json": "{}",
    ".next/required-server-files.json": JSON.stringify({ config: { reactStrictMode: true, output: "standalone" } }),
    ".next/server/app-paths-manifest.json": JSON.stringify({ "/page": "app/page.js" }),
    ".next/server/app/page.js": "module.exports = {};",
    ".next/server/middleware.js": "module.exports = {};",
    ".next/static/chunks/main.js": "",
    ".next/static/media/font.woff2": "",
    "node_modules/next/package.json": JSON.stringify({ name: "next", version: "16.5.3" }),
    "node_modules/@kor-travel/ui/package.json": JSON.stringify({ type: "module", exports: {
      "./admin-password": { import: "./dist/admin-password.js" },
      "./admin-password-rotation": { import: "./dist/admin-password-rotation.js" } } }),
    "node_modules/@kor-travel/ui/dist/admin-password.js": "export const verifyAdminPassword = 1;",
    "node_modules/@kor-travel/ui/dist/admin-password-rotation.js":
      'import "./admin-password.js"; export const initializePasswordStore = 1;',
    "public/maplibre/maplibre-gl-worker.mjs": "export const fixtureWorker = true;",
    // maplibre-gl 6.17.0의 실제 파일도 0바이트다.
    "public/maplibre/maplibre-gl-shared.mjs": "",
  };
  entries["maplibre.sha256"] = ["maplibre-gl-worker.mjs", "maplibre-gl-shared.mjs"].map((name) =>
    crypto.createHash("sha256").update(entries["public/maplibre/" + name]).digest("hex") + "  " + name + "\n").join("");
  for (const [name, content] of Object.entries(entries)) {
    const target = path.join(root, name);
    fs.mkdirSync(path.dirname(target), { recursive: true });
    fs.writeFileSync(target, content);
  }
  fs.mkdirSync(path.join(root, ".next/cache"), { recursive: true });
  return root;
}

test("실제 fixture 파일을 읽고 cache를 쓰고 거둔다. 이미지 수용 결과가 아니다", (t) => {
  const root = fixture(t);
  const facts = inspectFiles(root, "forest-admin-web");
  assert.equal(facts.compiledRoutes, 1);
  assert.equal(Object.keys(facts.workers).length, 2);
  assert.deepEqual(fs.readdirSync(path.join(root, ".next/cache")), []);
});
for (const missing of ["server.js", ".next/server/middleware.js", ".next/static/chunks/main.js",
  ".next/static/media/font.woff2", "public/maplibre/maplibre-gl-shared.mjs", "maplibre.sha256", ".next/server/app/page.js"]) {
  test("누락 runtime 파일 거절: " + missing, (t) => {
    const root = fixture(t);
    fs.unlinkSync(path.join(root, missing));
    assert.throws(() => inspectFiles(root, "forest-admin-web"));
  });
}
for (const name of ["maplibre-gl-worker.mjs", "maplibre-gl-shared.mjs"]) {
  test("원본과 다른 지도 파일 거절: " + name, (t) => {
    const root = fixture(t);
    fs.appendFileSync(path.join(root, "public/maplibre", name), "// 다른 판");
    assert.throws(() => inspectFiles(root, "forest-admin-web"), { code: "RUNTIME_WORKER_BYTES" });
  });
}
for (const extra of ["eslint", "typescript", "next/node_modules/cross-spawn", "@img/sharp-linux-x64"]) {
  test("빌드 도구가 남으면 거절: " + extra, (t) => {
    const root = fixture(t);
    fs.mkdirSync(path.join(root, "node_modules", extra), { recursive: true });
    assert.throws(() => inspectFiles(root, "forest-admin-web"), { code: "RUNTIME_BUILD_TOOLS" });
  });
}
test("native 모듈이 섞이면 거절", (t) => {
  const root = fixture(t);
  fs.writeFileSync(path.join(root, "node_modules/next/fixture.node"), "");
  assert.throws(() => inspectFiles(root, "forest-admin-web"), { code: "RUNTIME_NATIVE_MODULE" });
});
test("비밀번호 저장소 모듈을 이미지 안에서 불러온다", async (t) => {
  const root = fixture(t);
  await importPasswordModules(root);
  const other = fixture(t);
  fs.unlinkSync(path.join(other, "node_modules/@kor-travel/ui/dist/admin-password.js"));
  await assert.rejects(importPasswordModules(other), { code: "RUNTIME_PASSWORD_MODULE" });
});
test("non-root 사용자가 쓸 수 없는 cache는 거절", (t) => {
  const root = fixture(t);
  const cache = path.join(root, ".next/cache");
  fs.chmodSync(cache, 0o555);
  try {
    assert.throws(() => inspectFiles(root, "forest-admin-web"), { code: "EACCES" });
  } finally {
    fs.chmodSync(cache, 0o755);
  }
});
test("non-root 사용자가 읽을 수 없는 server.js는 거절", (t) => {
  const root = fixture(t);
  fs.chmodSync(path.join(root, "server.js"), 0o000);
  assert.throws(() => inspectFiles(root, "forest-admin-web"), { code: "EACCES" });
});
const sha = "a".repeat(40);
const goodEnv = { NODE_ENV: "production", HOME: "/home/node", HOSTNAME: "0.0.0.0", PORT: "12405",
  FOREST_ADMIN_RELEASE_SHA: sha };
const goodIdentity = { uid: 1000, gid: 1000, node: "26.13.1" };
const pkg = { engines: { node: "26.13.1" } };
test("실제 관측 필드의 정상 profile 허용", () => {
  verifyIdentity(goodIdentity, goodEnv, pkg, sha, "forest-admin-web");
});
for (const [name, identity, env] of [
  ["root", { ...goodIdentity, uid: 0 }, goodEnv],
  ["root group", { ...goodIdentity, gid: 0 }, goodEnv],
  ["other node", { ...goodIdentity, node: "24.0.0" }, goodEnv],
  ["container id as host", goodIdentity, { ...goodEnv, HOSTNAME: "3f2a" }],
  ["stale revision", goodIdentity, { ...goodEnv, FOREST_ADMIN_RELEASE_SHA: "b".repeat(40) }],
  ["root HOME", goodIdentity, { ...goodEnv, HOME: "/root" }],
]) {
  test("잘못된 실제 profile 거절: " + name, () => {
    assert.throws(() => verifyIdentity(identity, env, pkg, sha, "forest-admin-web"));
  });
}
