// 빌드한 화면을 배포 이미지와 같은 방식(server.js)으로 loopback에서 띄운다. 시험과 로컬 확인에 쓴다.
import { cpSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const standalone = join(root, ".next/standalone");
// Dockerfile과 같은 두 폴더를 옆에 둔다. Next.js는 이 둘을 standalone에 넣지 않는다.
cpSync(join(root, "public"), join(standalone, "public"), { recursive: true });
cpSync(join(root, ".next/static"), join(standalone, ".next/static"), { recursive: true });

process.env.NODE_ENV = "production";
process.env.HOSTNAME = "127.0.0.1";
process.env.PORT ??= "12405";
await import(pathToFileURL(join(standalone, "server.js")).href);
