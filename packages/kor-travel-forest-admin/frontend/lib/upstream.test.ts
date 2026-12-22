import { describe, expect, it } from "vitest";

import { boundedText, forestTimeoutMs, forestUpstreamUrl } from "./upstream";

describe("forest upstream URL", () => {
  it("전체 역 안내 최초 저장만 60초를 허용한다",()=>{
    expect(forestTimeoutMs(new URL("http://localhost/v1/forest/rail/general/guide"))).toBe(60_000);
    expect(forestTimeoutMs(new URL("http://localhost/v1/forest/features/places"))).toBe(30_000);
  });
  it("허용한 forest read endpoint와 반복 query를 그대로 만든다", () => {
    const url = forestUpstreamUrl(["forest", "highways", "traffic"], new URLSearchParams([["route_no", "1"], ["route_no", "10"]]));
    expect(url?.toString()).toContain("/v1/forest/highways/traffic?route_no=1&route_no=10");
  });
  it("admin write endpoint는 upstream URL을 만들지 않는다", () => {
    expect(forestUpstreamUrl(["admin", "collect"], new URLSearchParams())).toBeNull();
  });
});

describe("새 지역 유가와 공식 코드 역 조회의 운영 중계",()=>{
 it.each(["forest/fuel/regions","forest/rail/stations","forest/rail/stations/274/timetable"])("%s를 내부 읽기 API에 연결한다",path=>{
  expect(forestUpstreamUrl(path.split("/"),new URLSearchParams("day_code=7"))?.pathname).toBe(`/v1/${path}`);
 });
 it.each(["forest/rail/stations/0/timetable","forest/rail/stations/274/delete","forest/rail/stations/admin/timetable"])("%s는 허용하지 않는다",path=>{
  expect(forestUpstreamUrl(path.split("/"),new URLSearchParams())).toBeNull();
 });
});

it("길이 없는 본문은 UTF-8 바이트 한도에서 중단하고 디코딩 후 한도도 보존한다", async () => {
  function input(body: BodyInit) {
    return new Request("http://forest.test", { method: "POST", body });
  }
  expect(await boundedText(input("한"), 3)).toBe("한");
  expect(await boundedText(input("한"), 2)).toBeNull();
  expect(await boundedText(input(new Uint8Array([255])), 1)).toBeNull();
  const request = input("한글");
  expect(await boundedText(request, 3)).toBeNull();
});
