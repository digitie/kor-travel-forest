import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { PublicEv } from "@/components/public-ev";

export const dynamic = "force-dynamic";
export const metadata: Metadata = {
  title: { absolute: "전기차 충전소 지도" },
  description: "이름과 주소로 전기차 충전소를 찾고 충전기별 출력과 수집 당시 상태를 확인하세요.",
};

export default function PublicEvPage() {
  if (process.env.FOREST_UI_MODE !== "ev") notFound();
  return <PublicEv />;
}
