// 배포 이미지에서만 쓴다. nginx가 요청마다 압축하지 않게 정적 파일을 미리 압축한다.
import { readdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { constants, gzipSync } from "node:zlib";

// 둘 다 이미지에 박히는 값이다. 비면 장소나 배경 지도가 나오지 않는 이미지가 된다.
for (const name of ["NEXT_PUBLIC_FOREST_API_URL", "NEXT_PUBLIC_VWORLD_API_KEY"]) if (!process.env[name]?.trim()) throw new Error(`${name} 값이 필요합니다.`);

const root = path.resolve(import.meta.dirname, "../out");
const files = readdirSync(root, { recursive: true }).filter(name => /\.(?:m?js|css|html|svg)$/.test(name));
for (const name of files) {
  const file = path.join(root, name);
  writeFileSync(`${file}.gz`, gzipSync(readFileSync(file), { level: constants.Z_BEST_COMPRESSION }));
}
console.log(`정적 파일 ${files.length}개를 압축했습니다.`);
