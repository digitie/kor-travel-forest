import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";
import { BackDismissRoot } from "@kor-travel/ui/back-dismiss";

import "@kor-travel/tokens/font.css";
import "./globals.css";

export const metadata: Metadata = {
  title: "숲·산 지도",
  description: "전국의 산길, 휴양림, 수목원, 국립공원 시설, 지질명소를 지도에서 찾습니다. 산길은 길이, 오르막, 높낮이로 견줄 수 있습니다.",
};

export const viewport: Viewport = { width: "device-width", initialScale: 1, viewportFit: "cover", themeColor: "#2d5a08" };

export default function RootLayout({ children }: Readonly<{ children: ReactNode }>) {
  return <html lang="ko"><body><BackDismissRoot />{children}</body></html>;
}
