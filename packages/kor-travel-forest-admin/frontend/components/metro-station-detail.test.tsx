import type { MetroTimetableResponse } from "@/lib/metro-timetable";
// @vitest-environment jsdom
import {act} from "react";
import {createRoot} from "react-dom/client";
import {afterEach,beforeEach,expect,test,vi} from "vitest";
import {renderToStaticMarkup} from "react-dom/server";
import type {Place} from "@/lib/journey";
import {RailTimetables} from "./rail-timetables";
import {MetroStationDetail,MetroStationSummary} from "./metro-station-detail";
const api=vi.hoisted(()=>({get:vi.fn()}));
vi.mock("@/lib/journey",async original=>({...await original<typeof import("@/lib/journey")>(),forestGet:api.get}));
const station={id:17,kind:"rail_station",source:"kric_station_codes",provider_id:"S/01/001",name:"성복",subtitle:"공식기관",line_names:["신분당선"],prices:[],facilities:[],longitude:null,latitude:null,updated_at:"2026-10-31T00:00:00Z"} as Place;
const row=(time:string,destination:string)=>({train_number:time,departure_time:time,arrival_time:null,origin_name:"출발역",destination_name:destination});
const data:MetroTimetableResponse={generated_at:"2026-10-31T00:00:00Z",day_code:"7",basis:"calendar",items:[{place_id:null,code_id:17,station_name:"성복",line_name:"신분당선",status:"stored",stale:false,collected_at:"2026-10-31T00:00:00Z",items:[row("090300","신사"),row("090400","광교"),row("091200","광교")]}]};
beforeEach(()=>{
 Object.assign(globalThis,{IS_REACT_ACT_ENVIRONMENT:true});api.get.mockReset();
 vi.stubGlobal("ResizeObserver",class {observe(){}unobserve(){}disconnect(){}});
 Object.defineProperty(HTMLElement.prototype,"scrollIntoView",{configurable:true,value:vi.fn()});
});
afterEach(()=>{vi.restoreAllMocks();vi.unstubAllGlobals();});
test("실제 행선지별 예정 카드를 만들고 실시간·노선순서·출구를 만들어 내지 않는다",()=>{
 const html=renderToStaticMarkup(<MetroStationSummary station={station} data={data} period="" onPeriod={()=>{}} refresh={()=>{}}/>);
 expect(html).toContain("신사행");expect(html).toContain("광교행");expect(html).toContain("3분 후 예정");expect(html).toContain("12분 후 예정");
 expect(html).toContain("실시간 도착 정보가 아닙니다");expect(html).not.toContain("노선도");expect(html).not.toContain("출구정보");expect(html).toContain("편의시설 미제공");
 expect(html).toContain('/rail/timetable?mode=metro&amp;station=17');
 expect(html).toContain('<svg');expect(html).not.toContain("↻");
 expect(html.indexOf("전체 시간표")).toBeLessThan(html.indexOf("역 편의정보"));
 // 같은 역·운행 기준의 새로고침 중에는 마지막 결과의 예정 카드를 그대로 둔다(깜빡이지 않는다).
 const refreshing=renderToStaticMarkup(<MetroStationSummary station={station} data={data} loading period="" onPeriod={()=>{}} refresh={()=>{}}/>);
 expect(refreshing).toContain("3분 후 예정");expect(refreshing).toContain("저장 시간표 새로고침 중");
 for(const props of [{failed:true},{data:{...data,basis:"selected_period" as const}},{data:{...data,items:[{...data.items[0],stale:true}]}}]){
  expect(renderToStaticMarkup(<MetroStationSummary station={station} data={data} period="" onPeriod={()=>{}} refresh={()=>{}} {...props}/>)).not.toContain("분 후 예정");
 }
});
test("코드 ID로 조회하고 전체 시간표·첫차막차를 펼친다",async()=>{
 api.get.mockResolvedValue(data);const container=document.createElement("div");document.body.append(container);const root=createRoot(container);
 try{
  await act(async()=>root.render(<MetroStationDetail station={station} timetablePage/>));
  expect(api.get.mock.calls[0][0]).toBe("forest/rail/stations/17/timetable?allow_holiday_fallback=true");
  await act(async()=>[...container.querySelectorAll("button")].find(b=>b.textContent?.includes("전체 시간표"))!.click());
  expect(container.querySelector('[aria-label="전체 예정 시간표"]')?.textContent).toContain("09:12");
  await act(async()=>[...container.querySelectorAll("button")].find(b=>b.textContent==="첫차·막차")!.click());
  expect(container.querySelector('[aria-label="저장표 첫차 막차"]')?.textContent).toContain("09:04 ~ 09:12");
 }finally{await act(async()=>root.unmount());container.remove();}
});

test("등록된 편의시설의 상세와 주소·전화만 표시한다",()=>{
 const html=renderToStaticMarkup(<MetroStationSummary station={{...station,facilities:["스크린도어","유실물 취급","환승 가능"],address:"시험시 시험로 1",phone:"02-1234-5678"}} data={data} period="" onPeriod={()=>{}} refresh={()=>{}}/>);
 expect(html).toContain('aria-label="스크린도어 있음">O');expect(html).toContain('aria-label="유실물 취급 있음">O');expect(html).not.toContain("설치가 확인");expect(html).toContain("시험시 시험로 1");expect(html).toContain('href="tel:0212345678"');
 expect(html).not.toContain("엘리베이터 설치");expect(html).not.toContain("노선도");
});

test("종착역의 도착 시각을 누락하지 않으며 출발 예정 분으로 바꾸지 않는다",()=>{
 const arrivals={...data,items:[{...data.items[0],items:[{...row("001200","성복"),departure_time:null,arrival_time:"001200"},{...row("232000","성복"),departure_time:null,arrival_time:"232000"}]}]};
 const props={station,data:arrivals,period:"",onPeriod:()=>{},refresh:()=>{},timetablePage:true};
 const all=renderToStaticMarkup(<MetroStationSummary {...props}/>);
 expect(all).toContain("00:12");expect(all).toContain("도착 ·");expect(all).not.toContain("분 후 예정");
 const ends=renderToStaticMarkup(<MetroStationSummary {...props} initialView="ends"/>);
 expect(ends).toContain("도착 시각 범위");expect(ends).toContain("00:12 ~ 23:20");
});

test("최근 제공기관 데이터 부재는 이전 저장표와 구분하고 예정 분을 숨긴다",()=>{
 const html=renderToStaticMarkup(<MetroStationSummary station={station} data={{...data,items:[{...data.items[0],collection_status:"no_data"}]}} period="" onPeriod={()=>{}} refresh={()=>{}} timetablePage/>);
 expect(html).toContain("제공기관이 시간표를 제공하지 않았습니다");expect(html).toContain("09:03");expect(html).not.toContain("분 후 예정");
});

test("기관 정본의 분 단위 시각과 익일 막차를 같은 조회 화면에서 표시한다",()=>{
 const input={...data,items:[{...data.items[0],source_name:"부산교통공사",time_precision:"minute" as const,items:[row("09:03","다대포해수욕장"),row("24:24","다대포해수욕장")]}]};
 const props={station,data:input,period:"",onPeriod:()=>{},refresh:()=>{},timetablePage:true};
 const all=renderToStaticMarkup(<MetroStationSummary {...props}/>);
 expect(all).toContain("부산교통공사");expect(all).toContain("분 단위 시각");expect(all).toContain("3분 후 예정");expect(all).toContain("익일 00:24");
 const ends=renderToStaticMarkup(<MetroStationSummary {...props} initialView="ends"/>);
 expect(ends).toContain("09:03 ~ 익일 00:24");
});


for (const [label, code] of [["평일", "8"], ["토요일", "7"], ["휴일", "9"]]) test("공통 Select에서 " + label + "을 고르면 코드 ID와 운행 기준을 보존한다", async () => {
 api.get.mockImplementation((path: string) => Promise.resolve(path.includes("day_code=") ? {...data, day_code: code, basis: "selected_period"} : data));
 const container=document.createElement("div");document.body.append(container);const root=createRoot(container);
 try {
  await act(async()=>root.render(<MetroStationDetail station={station} timetablePage/>));
  const trigger=container.querySelector<HTMLElement>('[role="combobox"][aria-label="운행 기준"]')!;
  await act(async()=>trigger.dispatchEvent(new KeyboardEvent("keydown",{key:"ArrowDown",bubbles:true})));
  const option=[...document.querySelectorAll<HTMLElement>('[role="option"]')].find(row=>row.textContent===label)!;
  expect(option).toBeTruthy();await act(async()=>option.click());
  expect(api.get.mock.calls.at(-1)?.[0]).toBe("forest/rail/stations/17/timetable?day_code="+code);
  expect(container.textContent).toContain("09:03");expect(container.textContent).not.toContain("분 후 예정");
 } finally {await act(async()=>root.unmount());container.remove();}
});
// 상태 분기: 옛 e2e(rail-timetables "예정 시간표 상태 구분")가 지키던 안내를 새 역 상세에서 고정한다.
const summary=(props:Partial<Parameters<typeof MetroStationSummary>[0]>)=>renderToStaticMarkup(<MetroStationSummary station={station} data={data} period="" onPeriod={()=>{}} refresh={()=>{}} timetablePage {...props}/>);
const withTable=(table:Partial<MetroTimetableResponse["items"][number]>)=>({...data,items:[{...data.items[0],...table}]});
for (const [status,text] of [["unlinked","저장 시간표가 아직 없습니다. 운행이 없다는 뜻은 아닙니다."],["not_collected","저장 시간표가 아직 없습니다. 운행이 없다는 뜻은 아닙니다."],["day_unresolved","선택한 운행 기준을 확인해 주세요."]] as const) test("시간표 상태 "+status+"는 빈 운행이 아니라고 안내하고 예정 분을 숨긴다",()=>{
 const html=summary({data:withTable({status,items:[]})});
 expect(html).toContain(text);expect(html).not.toContain("분 후 예정");expect(html).not.toContain("마지막 정상 응답에 시간표가 없습니다");
});
test("정상 저장본이 비면 운행 중단이 아니라고 안내한다",()=>{
 const html=summary({data:withTable({status:"stored",items:[]})});
 expect(html).toContain("마지막 정상 응답에 시간표가 없습니다. 운행 중단을 의미하지 않습니다.");expect(html).not.toContain("저장 시간표가 아직 없습니다");expect(html).not.toContain("분 후 예정");
});
test("공휴일을 확인하지 못하면 운행 기준 선택을 안내하고 예정 분을 숨긴다",()=>{
 const html=summary({data:{...data,basis:"calendar_unavailable"}});
 expect(html).toContain("공휴일 확인이 필요합니다. 운행 기준을 선택해 주세요.");expect(html).toContain("09:03");expect(html).not.toContain("분 후 예정");
});
test("조회 실패는 경고로 알리고 빈 시간표로 보이지 않는다",()=>{
 const html=summary({data:undefined,failed:true});
 expect(html).toContain('role="alert"');expect(html).toContain("시간표를 불러오지 못했습니다. 새로고침해 주세요.");
 expect(html).not.toContain("마지막 정상 응답에 시간표가 없습니다");expect(html).not.toContain("분 후 예정");
});

test("새로고침 중과 갱신 실패 뒤에도 이전 시간표·펼침 상태·키보드 위치를 유지하고 실패를 함께 알린다",async()=>{
 let fail:(()=>void)|undefined;
 api.get.mockResolvedValueOnce(data).mockImplementationOnce(()=>new Promise((_,reject)=>{fail=()=>reject(new Error("down"));}));
 const container=document.createElement("div");document.body.append(container);const root=createRoot(container);
 try{
  await act(async()=>root.render(<MetroStationDetail station={station} timetablePage/>));
  await act(async()=>[...container.querySelectorAll("button")].find(b=>b.textContent?.includes("전체 시간표"))!.click());
  const all=()=>container.querySelector('[aria-label="전체 예정 시간표"]')?.textContent;
  expect(all()).toContain("09:12");
  const refresh=container.querySelector<HTMLButtonElement>('[aria-label="역 시간표 새로고침"]')!;
  await act(async()=>refresh.click());
  expect(api.get).toHaveBeenCalledTimes(2);
  // 새로고침 중: 행선지 카드와 펼친 전체 시간표가 사라지지 않는다.
  expect(container.querySelector('[role="status"]')?.textContent).toContain("새로고침 중");
  expect(container.textContent).toContain("광교행");expect(all()).toContain("09:12");expect(all()).not.toContain("표시할 저장 시간표가 없습니다");
  await act(async()=>fail!());
  // 실패: 경고와 함께 마지막 결과를 계속 보여 준다. 오래된 결과라 예정 분은 숨긴다.
  expect(container.querySelector('[role="alert"]')?.textContent).toContain("마지막으로 불러온 결과");
  expect(container.textContent).toContain("광교행");expect(all()).toContain("09:12");expect(container.textContent).not.toContain("분 후 예정");
  expect(container.querySelector('[aria-label="성복 역 정보"]')?.getAttribute("aria-busy")).toBe("false");
  // 다시 그리지 않고 같은 노드를 유지하므로 새로고침 단추의 키보드 초점이 남는다.
  refresh.focus();await act(async()=>{});expect(document.activeElement).toBe(refresh);
 }finally{await act(async()=>root.unmount());container.remove();}
});

test("운행 기준을 바꾸면 이전 기준의 결과를 새 기준의 답처럼 보여 주지 않는다",async()=>{
 api.get.mockResolvedValueOnce(data).mockImplementationOnce(()=>new Promise(()=>{}));
 const container=document.createElement("div");document.body.append(container);const root=createRoot(container);
 try{
  await act(async()=>root.render(<MetroStationDetail station={station} timetablePage/>));
  expect(container.textContent).toContain("광교행");
  const trigger=container.querySelector<HTMLElement>('[role="combobox"][aria-label="운행 기준"]')!;
  await act(async()=>trigger.dispatchEvent(new KeyboardEvent("keydown",{key:"ArrowDown",bubbles:true})));
  await act(async()=>[...document.querySelectorAll<HTMLElement>('[role="option"]')].find(row=>row.textContent==="평일")!.click());
  expect(container.querySelector('[role="status"]')?.textContent).toBe("저장 시간표 조회 중…");
  expect(container.textContent).not.toContain("광교행");
 }finally{await act(async()=>root.unmount());container.remove();}
});

test("60초 자동 갱신 중에도 이전 시간표와 펼침 상태를 유지한다",async()=>{
 vi.useFakeTimers({toFake:["setInterval","clearInterval"]});
 Object.defineProperty(document,"visibilityState",{configurable:true,get:()=>"visible"});
 api.get.mockResolvedValueOnce(data).mockImplementationOnce(()=>new Promise(()=>{}));
 const container=document.createElement("div");document.body.append(container);const root=createRoot(container);
 try{
  await act(async()=>root.render(<MetroStationDetail station={station} timetablePage/>));
  await act(async()=>[...container.querySelectorAll("button")].find(b=>b.textContent?.includes("전체 시간표"))!.click());
  await act(async()=>{vi.advanceTimersByTime(60_000);});
  expect(api.get).toHaveBeenCalledTimes(2);
  expect(container.querySelector('[role="status"]')?.textContent).toContain("새로고침 중");
  expect(container.textContent).toContain("광교행");expect(container.textContent).toContain("3분 후 예정");
  expect(container.querySelector('[aria-label="전체 예정 시간표"]')?.textContent).toContain("09:12");
 }finally{await act(async()=>root.unmount());container.remove();vi.useRealTimers();Reflect.deleteProperty(document,"visibilityState");}
});


test("토요일에 대체한 휴일표는 두 조회 화면에서 참고용으로만 표시한다", async () => {
  const fallback: MetroTimetableResponse = {
    ...data, items: [{ ...data.items[0], place_id: 17, served_day_code: "9", day_fallback: "saturday_uses_holiday" }],
  };
  const html = renderToStaticMarkup(
    <MetroStationSummary station={station} data={fallback} period="" onPeriod={() => {}} refresh={() => {}} timetablePage />
  );
  expect(html).toContain("휴일 시간표를 참고용으로");
  expect(html).toContain("휴일 전체 시간표 (참고용)");
  const ends = summary({ data: fallback, initialView: "ends" });
  expect(ends).toContain("휴일 첫차·막차 (참고용)");
  expect(ends).toContain("09:04 ~ 09:12");
  expect(ends).not.toContain("분 후 예정");
  expect(html).toContain("09:12");
  expect(html).not.toContain("분 후 예정");

  api.get.mockResolvedValue(fallback);
  const container = document.createElement("div");
  const root = createRoot(container);
  try {
    await act(async () => root.render(<RailTimetables placeIds={[17]} />));
    expect(api.get.mock.calls[0][0]).toBe("forest/rail/timetables?place_ids=17&allow_holiday_fallback=true");
    expect(container.textContent).toContain("휴일 시간표를 참고용으로");
    expect(container.textContent).toContain("휴일 전체 시간표 (참고용)");
    expect(container.textContent).toContain("09:12");
    expect(container.textContent).not.toContain("토요일 기준");
    expect(container.textContent).not.toContain("막차 운행 여부");
  } finally {
    await act(async () => root.unmount());
  }
});
