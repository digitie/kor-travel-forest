import { describe, expect, it } from "vitest";

import { boundedText, forestUpstreamUrl } from "./upstream";

describe("forest upstream URL", () => {
  it("허용한 forest read endpoint와 반복 query를 그대로 만든다", () => {
    const url = forestUpstreamUrl(["forest", "fuel", "stations"], new URLSearchParams([["product_code", "B027"], ["product_code", "D047"]]));
    expect(url?.toString()).toContain("/v1/forest/fuel/stations?product_code=B027&product_code=D047");
  });
  it("admin write endpoint는 upstream URL을 만들지 않는다", () => {
    expect(forestUpstreamUrl(["admin", "collect"], new URLSearchParams())).toBeNull();
  });
});

it("숲·산 원천 조회와 지역 유가를 내부 읽기 API에 연결하고 삭제한 교통 경로는 막는다", () => {
  for (const path of ["forest/fuel/regions", "forest/source-features/krforest_recreation_forests"])
    expect(forestUpstreamUrl(path.split("/"), new URLSearchParams())?.pathname).toBe(`/v1/${path}`);
  for (const path of ["forest/rail/stations", "forest/highways/traffic", "forest/bus/terminals"])
    expect(forestUpstreamUrl(path.split("/"), new URLSearchParams())).toBeNull();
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
