import { describe, expect, it } from "vitest";

import { isAllowedForestPath } from "./forest";

describe("isAllowedForestPath", () => {
  it("수집 상태와 공개 조회 API만 허용한다", () => {
    expect(isAllowedForestPath(["forest", "collector-status"])).toBe(true);
    expect(isAllowedForestPath(["forest", "source-features", "krforest_recreation_forests"])).toBe(true);
    expect(isAllowedForestPath(["forest", "source-features", "krforest_recreation_forests", "collect"])).toBe(false);
    expect(isAllowedForestPath(["admin", "backups"])).toBe(false);
  });
  it("가격 이력은 정확한 양수 주유소 ID의 읽기 경로만 허용한다", () => {
    expect(isAllowedForestPath(["forest", "fuel", "stations", "12", "price-history"])).toBe(true);
    for (const id of ["0", "-1", "01", "12/collect", "1e2"]) expect(isAllowedForestPath(["forest", "fuel", "stations", id, "price-history"])).toBe(false);
    expect(isAllowedForestPath(["forest", "fuel", "stations", "12", "collect"])).toBe(false);
    expect(isAllowedForestPath(["forest", "fuel", "stations", "12", "price-history", "extra"])).toBe(false);
  });
  it("삭제한 교통 자료 경로는 열지 않는다", () => {
    for (const path of ["forest/rail/stations", "forest/bus/terminals", "forest/ports/timetables", "forest/highways/traffic", "forest/ev/stations", "forest/parking-lots", "forest/parking-lots/12", "forest/mobility/parking", "forest/mobility/ev", "parking/current", "dashboard/bootstrap", "admin/collector-status"]) {
      expect(isAllowedForestPath(path.split("/"))).toBe(false);
    }
  });
});
