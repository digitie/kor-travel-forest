// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
"use strict";

// 실제 새 이미지 안에서 USER node로 실행한다. 서버·로그인·외부 요청은 시작하지 않는다.
const fs = require("node:fs");
const path = require("node:path");
const crypto = require("node:crypto");
const { pathToFileURL } = require("node:url");

function check(condition, code) {
  if (!condition) {
    const error = new Error(code);
    error.code = code;
    throw error;
  }
}

function file(root, relative) {
  const result = path.resolve(root, relative);
  check(result.startsWith(path.resolve(root) + path.sep), "RUNTIME_PATH");
  fs.accessSync(result, fs.constants.R_OK);
  return result;
}

function json(root, relative) {
  return JSON.parse(fs.readFileSync(file(root, relative), "utf8"));
}

function hash(filename) {
  return crypto.createHash("sha256").update(fs.readFileSync(filename)).digest("hex");
}

function writable(directory) {
  fs.accessSync(directory, fs.constants.R_OK | fs.constants.W_OK | fs.constants.X_OK);
  const filename = path.join(directory, ".runtime-probe-" + crypto.randomUUID());
  const value = crypto.randomBytes(16);
  fs.writeFileSync(filename, value, { flag: "wx", mode: 0o600 });
  try {
    check(fs.readFileSync(filename).equals(value), "RUNTIME_CACHE_WRITE");
  } finally {
    fs.unlinkSync(filename);
  }
}

// 빌드에만 쓰는 도구와 이미지 변환 모듈. 최종 이미지에 있으면 의존성 전체를 복사한 것이다.
const FORBIDDEN = ["eslint", "typescript", "cross-spawn", "sharp", "@img", "@playwright", "vitest", "tailwindcss"];
// Manager의 `ktdctl ui-password prepare`가 배포할 이미지 안에서 직접 불러온다.
const PASSWORD_MODULES = ["./admin-password", "./admin-password-rotation"];

function packages(root) {
  const modules = path.join(root, "node_modules");
  const names = [];
  const native = [];
  for (const entry of fs.readdirSync(modules, { recursive: true, withFileTypes: true })) {
    const relative = path.relative(modules, path.join(entry.parentPath, entry.name)).split(path.sep);
    // 중첩된 node_modules까지 본다.
    const at = relative.lastIndexOf("node_modules") + 1;
    if (entry.isDirectory() && (relative.length - at === 1)) names.push(relative[at]);
    if (entry.name.endsWith(".node")) native.push(relative.join("/"));
  }
  return { names, native };
}

function inspectFiles(root, role) {
  check(role === "forest-admin-web", "RUNTIME_ROLE");
  const pkg = json(root, "package.json");
  const next = json(root, "node_modules/next/package.json");
  check(next.version === pkg.dependencies.next, "RUNTIME_NEXT_VERSION");
  file(root, "server.js");
  check(fs.readFileSync(file(root, ".next/BUILD_ID"), "utf8").trim().length > 0, "RUNTIME_BUILD_ID");
  const chunks = fs.readdirSync(file(root, ".next/static"), { recursive: true });
  check(chunks.some((name) => name.endsWith(".js")), "RUNTIME_STATIC");
  check(chunks.some((name) => name.endsWith(".woff2")), "RUNTIME_FONT");
  json(root, ".next/routes-manifest.json");
  const { config } = json(root, ".next/required-server-files.json");
  check(config.reactStrictMode === true && config.output === "standalone", "RUNTIME_NEXT_CONFIG");
  const routes = json(root, ".next/server/app-paths-manifest.json");
  check(Object.keys(routes).length > 0, "RUNTIME_ROUTES");
  for (const entry of Object.values(routes)) {
    check(typeof entry === "string" && !entry.split("/").includes(".."), "RUNTIME_ROUTE_PATH");
    file(root, ".next/server/" + entry);
  }
  // 로그인하지 않은 요청을 막는 proxy.ts의 빌드 결과다.
  file(root, ".next/server/middleware.js");
  const installed = packages(root);
  check(!installed.names.some((name) => FORBIDDEN.includes(name)), "RUNTIME_BUILD_TOOLS");
  // 빌드한 CPU의 native 모듈은 다른 CPU의 이미지에서 돌지 않는다.
  check(installed.native.length === 0, "RUNTIME_NATIVE_MODULE");
  // 원본 해시는 빌드가 끝날 때 설치한 maplibre-gl에서 적는다(frontend/scripts/record-worker-hash.mjs). shared는 0바이트인 판도 있으므로 크기로 판정하지 않는다.
  const workers = {};
  const original = fs.readFileSync(file(root, "maplibre.sha256"), "utf8");
  for (const name of ["maplibre-gl-worker.mjs", "maplibre-gl-shared.mjs"]) {
    workers[name] = hash(file(root, "public/maplibre/" + name));
    check(original.split("\n").includes(workers[name] + "  " + name), "RUNTIME_WORKER_BYTES");
  }
  writable(path.join(root, ".next/cache"));
  return { packageName: pkg.name, next: next.version, compiledRoutes: Object.keys(routes).length, workers };
}

async function importPasswordModules(root) {
  const directory = path.join(root, "node_modules/@kor-travel/ui");
  const { exports: targets } = json(root, "node_modules/@kor-travel/ui/package.json");
  for (const name of PASSWORD_MODULES) {
    const loaded = await import(pathToFileURL(path.join(directory, targets[name].import)).href).catch(() => null);
    check(loaded !== null, "RUNTIME_PASSWORD_MODULE");
  }
}

function verifyIdentity(identity, env, pkg, expectedRevision, role) {
  check(role === "forest-admin-web", "RUNTIME_ROLE");
  check(/^[a-f0-9]{40}$/.test(expectedRevision), "RUNTIME_REVISION");
  check(identity.uid === 1000 && identity.gid === 1000, "RUNTIME_USER");
  check(env.NODE_ENV === "production", "RUNTIME_NODE_ENV");
  check(env.HOME === "/home/node", "RUNTIME_HOME");
  check(env.HOSTNAME === "0.0.0.0" && env.PORT === "12405", "RUNTIME_LISTEN");
  check(identity.node === pkg.engines.node, "RUNTIME_TOOLCHAIN");
  check(env.FOREST_ADMIN_RELEASE_SHA === expectedRevision, "RUNTIME_RELEASE");
}

async function main(argv) {
  check(argv.length === 2, "RUNTIME_ARGUMENTS");
  const [role, expectedRevision] = argv;
  const root = "/app";
  const pkg = json(root, "package.json");
  const identity = { uid: process.getuid(), gid: process.getgid(), node: process.versions.node };
  verifyIdentity(identity, process.env, pkg, expectedRevision, role);
  const facts = inspectFiles(root, role);
  await importPasswordModules(root);
  console.log(JSON.stringify({ status: "PASS", scope: "image-files-config-cache-only", role,
    ...identity, ...facts, releaseMatches: true, actualHTTPBrowserAuthClaimed: false }));
}

module.exports = { importPasswordModules, inspectFiles, verifyIdentity };
if (require.main === module) {
  main(process.argv.slice(2)).catch((error) => {
    // 입력·config·ENV·module 오류 원문에는 키가 포함될 수 있으므로 고정 코드만 남긴다.
    const code = typeof error.code === "string" && /^RUNTIME_[A-Z_]+$/.test(error.code) ? error.code : "RUNTIME_PROBE_FAILED";
    console.error(JSON.stringify({ status: "FAIL", code }));
    process.exitCode = 1;
  });
}
