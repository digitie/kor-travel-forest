// @vitest-environment jsdom
import {act} from "react";
import{createRoot,type Root}from"react-dom/client";
import{afterEach,beforeEach,expect,it,vi}from"vitest";
const state=vi.hoisted(()=>({query:"station=42&latitude=37.5&longitude=127&product=D047",get:vi.fn()}));
vi.mock("next/navigation",()=>({useSearchParams:()=>new URLSearchParams(state.query)}));
vi.mock("@/lib/public-fuel",()=>({publicFuelGet:state.get}));
import{PublicFuelStation}from"./public-fuel-station";
const stamp="2026-11-28T00:00:00Z";
const station={id:42,kind:"fuel_station",source:"opinet_browser",name:"공유 주유소",address:"서울 시험길 1",brand_name:"S-OIL",latitude:37.5,longitude:127,updated_at:stamp,prices:[{product_code:"B027",price:1700,observed_at:stamp},{product_code:"D047",price:1600,observed_at:stamp},{product_code:"C004",price:1000,observed_at:stamp}]};
let host:HTMLDivElement,root:Root;
beforeEach(()=>{vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT",true);state.query="station=42&latitude=37.5&longitude=127&product=D047";state.get.mockReset().mockResolvedValue({items:[station]});host=document.createElement("div");document.body.append(host);root=createRoot(host);});
afterEach(async()=>{await act(async()=>root.unmount());host.remove();vi.unstubAllGlobals();});
const render=()=>act(async()=>root.render(<PublicFuelStation/>));
const button=(text:string)=>[...host.querySelectorAll("button")].find(b=>b.textContent===text)!;
it("로그인 없이 읽기 전용 한 지점과 네 유종을 표시하고 앱 목적지를 고정한다",async()=>{await render();expect(state.get).toHaveBeenCalledTimes(1);expect(state.get.mock.calls[0][0]).toContain("fuel/places?");expect(state.get.mock.calls[0][1]).toBeInstanceOf(AbortSignal);expect(host.textContent).toContain("공유 주유소");expect(host.textContent).toContain("1,700원/L");expect(host.textContent).not.toContain("등유");expect([...host.querySelectorAll("dd")].some(d=>d.textContent==="0원/L")).toBe(false);const anchors=[...host.querySelectorAll("a")];const naver=anchors.find(a=>a.textContent==="네이버지도")!;expect(decodeURIComponent(naver.href)).toBe("https://map.naver.com/p/search/공유 주유소 서울 시험길 1");const google=anchors.find(a=>a.textContent==="Google 지도")!;expect(new URL(google.href).searchParams.get("destination")).toBe("37.5,127");});
it("공유 링크는 지점 ID와 목적지만 포함하며 마이현대용 공유창에 장소 링크를 보낸다",async()=>{const copy=vi.fn().mockResolvedValue(undefined),share=vi.fn().mockResolvedValue(undefined);Object.defineProperty(navigator,"clipboard",{configurable:true,value:{writeText:copy}});Object.defineProperty(navigator,"share",{configurable:true,value:share});await render();await act(async()=>button("링크 복사").click());const url=new URL(copy.mock.calls[0][0]);expect(url.origin).toBe("https://forest-public.digitie.mywire.org");expect(url.searchParams.get("station")).toBe("42");expect(url.searchParams.get("latitude")).toBe("37.5");await act(async()=>button("마이현대로 위치 공유").click());expect(share.mock.calls[0][0]).toMatchObject({title:"공유 주유소",url:expect.stringContaining("https://map.kakao.com/link/map/")});expect(host.querySelector('[role="status"]')?.textContent).toContain("공유창에 위치 정보를 전달");await act(async()=>button("다른 앱으로 공유").click());expect(share.mock.calls.at(-1)![0].url).toBe(url.href);});
it("공유 성공·실패 뒤 취소하면 이전 결과가 남지 않는다",async()=>{const share=vi.fn().mockResolvedValueOnce(undefined).mockRejectedValueOnce(new DOMException("cancel","AbortError")).mockRejectedValueOnce(new Error("denied")).mockRejectedValueOnce(new DOMException("cancel","AbortError"));Object.defineProperty(navigator,"share",{configurable:true,value:share});await render();for(const expected of ["전달했습니다","취소했습니다","열지 못했습니다","취소했습니다"]){await act(async()=>button("마이현대로 위치 공유").click());expect(host.querySelector('[role="status"]')?.textContent).toContain(expected);}});
it("클립보드 거부 시 선택 가능한 링크를 제공한다",async()=>{Object.defineProperty(navigator,"clipboard",{configurable:true,value:{writeText:vi.fn().mockRejectedValue(new Error("denied"))}});await render();await act(async()=>button("링크 복사").click());const input=host.querySelector("input")!;expect(document.activeElement).toBe(input);expect(input.selectionEnd).toBe(input.value.length);expect(host.textContent).toContain("선택해서 복사");});
it("잘못된 링크는 외부 조회를 하지 않는다",async()=>{state.query="station=bad&latitude=37.5&longitude=127";await render();expect(state.get).not.toHaveBeenCalled();expect(host.textContent).toContain("공유 링크가 올바르지 않습니다");});
it("조회 실패를 노출하고 재시도로 회복한다",async()=>{state.get.mockRejectedValueOnce(new Error("private provider detail"));await render();expect(host.textContent).toContain("불러오지 못했습니다");expect(host.textContent).not.toContain("private provider");await act(async()=>button("다시 조회").click());expect(host.textContent).toContain("공유 주유소");expect(state.get).toHaveBeenCalledTimes(2);});

it("가격 읽기 모델 지연을 가격 곁에서 안내한다",async()=>{state.get.mockResolvedValueOnce({items:[station],fuel_prices_stale:true});await render();expect(host.textContent).toContain("가격 정보 갱신이 지연되고 있습니다");expect(host.textContent).toContain("1,700원/L");});

it("공유 링크 상세에서도 목적지 주소만 복사한다", async () => {
  const writeText = vi.fn().mockResolvedValue(undefined);
  Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText } });
  await render();
  await act(async () => button("주소 복사").click());
  expect(writeText).toHaveBeenCalledWith(station.address);
  expect(button("주소 공유").disabled).toBe(false);
});
