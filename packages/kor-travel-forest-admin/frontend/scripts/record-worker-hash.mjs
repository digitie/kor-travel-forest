// 설치한 maplibre-gl의 지도 worker 두 파일 해시를 배포 폴더에 적는다. scripts/verify-web-runtime.cjs가 이미지의 파일과 비교한다.
import { createHash } from "node:crypto";
import { readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const lines = ["maplibre-gl-worker.mjs", "maplibre-gl-shared.mjs"].map((name) => {
  const digest = createHash("sha256").update(readFileSync(join(root, "node_modules/maplibre-gl/dist", name))).digest("hex");
  return `${digest}  ${name}\n`;
});
writeFileSync(join(root, ".next/standalone/maplibre.sha256"), lines.join(""));
