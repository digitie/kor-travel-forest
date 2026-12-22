import { describe, expect, it } from "vitest";
import { fuelDrivingCosts } from "./driver-statistics";
import { nearestPlaces } from "./nearby";

describe("운전자 통계와 가까운 장소", () => {
  it("연료 비용은 입력 가정으로 계산하고 잘못된 연비를 0원으로 만들지 않는다", () => {
    const metrics = { average_price: 1700, minimum_price: 1600, maximum_price: 1800 };
    expect(fuelDrivingCosts(metrics, 50, 10)).toMatchObject({ averageFill: 85000, minimumFill: 80000, maximumFill: 90000, saving: 5000, costPer100Km: 17000 });
    expect(fuelDrivingCosts(metrics, 0, 0)).toMatchObject({ averageFill: null, costPer100Km: null });
  });
  it("현재 위치에서 실제 좌표가 있는 장소만 거리 순으로 정렬한다", () => {
    const position = { longitude: 127, latitude: 37, accuracy: 10 };
    const rows = nearestPlaces([{ id: 1, longitude: 128, latitude: 37 }, { id: 2, longitude: null, latitude: null }, { id: 3, longitude: 127, latitude: 37.01 }], position);
    expect(rows.map((row) => row.place.id)).toEqual([3, 1]);
    expect(rows[0].distance).toBeCloseTo(1.112, 2);
  });
});
