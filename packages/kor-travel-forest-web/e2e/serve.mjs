// 빌드한 정적 파일(out/)만 내는 시험용 서버. API와 지도 타일은 시험이 대신 답한다.
import { createReadStream, existsSync, statSync } from "node:fs";
import http from "node:http";
import path from "node:path";

const ROOT = path.resolve(import.meta.dirname, "../out");
const TYPES = { ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".woff2": "font/woff2" };

http.createServer((request, response) => {
  const name = decodeURIComponent(new URL(request.url, "http://local").pathname);
  const file = path.join(ROOT, name === "/" ? "index.html" : name);
  if (!file.startsWith(ROOT) || !existsSync(file) || statSync(file).isDirectory()) return response.writeHead(404).end();
  response.writeHead(200, { "Content-Type": TYPES[path.extname(file)] ?? "application/octet-stream" });
  return createReadStream(file).pipe(response);
}).listen(12407, "127.0.0.1");
