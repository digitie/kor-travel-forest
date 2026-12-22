// 배포 이미지에서만 쓴다. nginx가 요청마다 압축하지 않게 정적 파일을 미리 압축한다.
import { readdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { constants, gzipSync } from "node:zlib";

// 주소 없이 빌드하면 화면이 자기 서버에 API를 물어 아무것도 나오지 않는다.
if (!process.env.NEXT_PUBLIC_FOREST_API_URL) throw new Error("NEXT_PUBLIC_FOREST_API_URL이 필요합니다.");

const root = path.resolve(import.meta.dirname, "../out");
const files = readdirSync(root, { recursive: true }).filter(name => /\.(?:m?js|css|html|svg)$/.test(name));
for (const name of files) {
  const file = path.join(root, name);
  writeFileSync(`${file}.gz`, gzipSync(readFileSync(file), { level: constants.Z_BEST_COMPRESSION }));
}
console.log(`정적 파일 ${files.length}개를 압축했습니다.`);
