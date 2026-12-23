import type { NextConfig } from "next";

// 정적 파일로 내보내 nginx가 제공한다. 서버에서 도는 Node가 없다.
const nextConfig: NextConfig = {
  output: "export",
  reactStrictMode: true,
  // AGENTS.md는 저장소가 직접 관리한다.
  agentRules: false,
  experimental: { agentUpgrade: false },
};

export default nextConfig;
