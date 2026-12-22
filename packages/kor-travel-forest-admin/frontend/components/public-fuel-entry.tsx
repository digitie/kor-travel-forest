"use client";
import dynamic from "next/dynamic";
import { useSearchParams } from "next/navigation";
import { PublicFuelStation } from "@/components/public-fuel-station";
/** 서버가 나눠 보낸 지도가 화면에 나타나기 전까지 빈 화면 대신 보인다. */
export function PublicFuelLoading(){
 return <main className="public-fuel-surface public-fuel-loading" aria-busy="true"><p role="status">화면을 불러오는 중…</p></main>;
}
const PublicFuelMap=dynamic(()=>import("@/components/public-fuel-map").then(module=>module.PublicFuelMap),{loading:PublicFuelLoading});
/** 공유 상세는 지도 전체·타일을 불러오지 않고 한 지점의 저장 정보만 읽는다. */
export function PublicFuelEntry({refreshEnabled}:{refreshEnabled?:boolean}){
 const search=useSearchParams();return search.has("station")?<PublicFuelStation/>:<PublicFuelMap refreshEnabled={refreshEnabled}/>;
}
