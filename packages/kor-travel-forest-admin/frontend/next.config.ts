import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  // AGENTS.md는 저장소가 직접 관리한다. `next dev`가 규칙·업그레이드 블록을 써넣지 않게 한다.
  agentRules: false,
  experimental: { agentUpgrade: false },
  // 이미지에는 실행에 쓰는 파일만 넣는다. 최종 이미지는 `.next/standalone`의 server.js로 띄운다.
  output: "standalone",
  outputFileTracingRoot: process.cwd(),
  // next/image를 쓰지 않는다. 이미지 변환 모듈(sharp)을 넣지 않는다.
  images: { unoptimized: true },
  outputFileTracingExcludes: { "*": ["./node_modules/sharp/**/*", "./node_modules/@img/**/*"] },
  // Manager의 `ktdctl ui-password prepare`가 배포할 이미지 안에서 이 두 모듈을 직접 불러온다. 묶인 코드로는 부를 수 없다.
  outputFileTracingIncludes: {
    "/api/auth/password": [
      "./node_modules/@kor-travel/ui/package.json",
      "./node_modules/@kor-travel/ui/dist/admin-password.js",
      "./node_modules/@kor-travel/ui/dist/admin-password-rotation.js",
    ],
  },
};

export default nextConfig;
