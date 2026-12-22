import { describe, expect, it } from "vitest";

import { isAllowedForestPath } from "./forest";

describe("isAllowedForestPath", () => {
  it("수집 상태와 공개 조회 API만 허용한다", () => {
    expect(isAllowedForestPath(["forest", "providers"])).toBe(true);
    expect(isAllowedForestPath(["forest", "source-features", "krforest_recreation_forests"])).toBe(true);
    expect(isAllowedForestPath(["forest", "source-features", "krforest_recreation_forests", "collect"])).toBe(false);
    expect(isAllowedForestPath(["admin", "backups"])).toBe(false);
  });
  it("삭제한 교통 자료 경로는 열지 않는다", () => {
    for (const path of ["forest/fuel/stations", "forest/features/places", "forest/collector-status", "forest/rail/stations", "forest/bus/terminals", "forest/ports/timetables", "forest/highways/traffic", "forest/ev/stations", "forest/parking-lots", "forest/parking-lots/12", "forest/mobility/parking", "forest/mobility/ev", "parking/current", "dashboard/bootstrap", "admin/collector-status"]) {
      expect(isAllowedForestPath(path.split("/"))).toBe(false);
    }
  });
});
