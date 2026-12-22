import { describe, expect, it } from "vitest";

import { collectionSourceLabel, fuelProductLabel } from "./forest-presentation";

describe("화면용 표현 변환", () => {
  it("오피넷 유종 코드를 사람이 읽는 이름으로 바꾼다", () => {
    expect(fuelProductLabel("B027")).toBe("휘발유");
    expect(fuelProductLabel("K015")).toBe("LPG");
  });

  it("수집 소스를 서비스 이름으로 표시한다", () => {
    expect(collectionSourceLabel("krforest_recreation_forests")).toBe("산림청 자연휴양림 정보");
  });
});
