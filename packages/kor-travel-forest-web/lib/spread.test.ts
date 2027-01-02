import { describe, expect, it } from "vitest";

import type { Place } from "./api";
import { bunchFacilities, closer, MAX_ZOOM, picks, trailOffsets } from "./spread";

const place = (kind: Place["kind"], name: string, longitude: number, latitude = 37): Place => ({ id: name, kind, icon: kind, name, longitude, latitude, caption: "" });
/** 확대 단계 9에서 경도 1도는 약 728px다. */
const degrees = (pixels: number) => pixels * 360 / (512 * 2 ** 9);

describe("산 표식 비켜 그리기", () => {
  it("겹치지 않으면 제자리에 둔다", () => {
    expect(trailOffsets([place("trail", "명지산", 127), place("forest", "숲", 127 + degrees(80))], [], 9).get("명지산")).toEqual([0, 0]);
  });

  it("같은 자리의 휴양림, 묶음, 다른 산과 떨어뜨린다", () => {
    const [x, y] = trailOffsets([place("trail", "축령산", 127), place("forest", "숲", 127)], [], 9).get("축령산")!;
    expect(Math.hypot(x, y)).toBeGreaterThanOrEqual(32);
    const beside = trailOffsets([place("trail", "주왕산", 127)], [{ longitude: 127, latitude: 37, count: 120, same_spot: false }], 9).get("주왕산")!;
    expect(Math.hypot(...beside)).toBeGreaterThanOrEqual(40);
    const pair = trailOffsets([place("trail", "한라산", 127), place("trail", "한라산둘레길", 127 + degrees(27))], [], 9);
    expect(pair.get("한라산")).toEqual([0, 0]);
    expect(pair.get("한라산둘레길")).not.toEqual([0, 0]);
  });

  it("봉우리와 무장애나눔길은 정확한 자리라 산길 단추에 들어도 옮기지 않는다", () => {
    const peak = { ...place("trail", "가람봉", 127), icon: "peak" };
    const offsets = trailOffsets([place("trail", "가람산", 127), peak], [], 9);
    expect(offsets.has("가람봉")).toBe(false);
    expect(offsets.get("가람산")).not.toEqual([0, 0]);
  });

  it("이름을 덮는 표식도 피하고, 확대하면 제자리로 돌아온다", () => {
    const near = [place("trail", "대야산", 127, 37), place("forest", "숲", 127, 37 - degrees(24) * .8)];
    expect(trailOffsets(near, [], 9).get("대야산")).not.toEqual([0, 0]);
    expect(trailOffsets(near, [], 11).get("대야산")).toEqual([0, 0]);
  });
});

describe("산길 화면의 시설 묶기", () => {
  const shelters = [place("park", "가", 127), place("park", "나", 127 + degrees(20)), place("park", "다", 127 + degrees(42)), place("park", "라", 127 + degrees(120))];

  it("겹치는 것끼리만 묶고 수를 잃지 않는다", () => {
    const { items, clusters } = bunchFacilities(shelters, 9);
    expect(items.map(item => [item.name, item.cluster]).sort()).toEqual([["가", 0], ["나", 0], ["다", null], ["라", null]]);
    expect(clusters).toMatchObject([{ count: 2, same_spot: false }]);
    expect(clusters[0].longitude).toBeCloseTo(127 + degrees(10), 6);
  });

  it("확대하면 풀린다", () => {
    expect(bunchFacilities(shelters, 11).clusters).toEqual([]);
  });

  it("끝까지 확대해도 겹치는 곳은 고르는 목록을 연다", () => {
    const { clusters } = bunchFacilities([place("park", "가", 127), place("park", "나", 127.00001), place("park", "다", 127)], 15);
    expect(clusters).toMatchObject([{ count: 3, same_spot: true }]);
  });

  it("몇 m씩 떨어져 줄지어 있어 끝까지 묶이는 곳도 고르는 목록을 연다", () => {
    // 첫 곳과 끝 곳은 가장 크게 확대하면 표식 하나보다 멀지만 가운데를 거쳐 하나로 묶인다.
    const step = (pixels: number) => pixels * 360 / (512 * 2 ** MAX_ZOOM);
    const row = [place("park", "가", 127), place("park", "나", 127 + step(10)), place("park", "다", 127 + step(26))];
    for (const zoom of [12, MAX_ZOOM]) expect(bunchFacilities(row, zoom).clusters).toMatchObject([{ count: 3, same_spot: true }]);
  });

  it("어느 묶음이든 몇 번 누르면 풀리거나 목록이 열린다", () => {
    const cluster = { longitude: 127, latitude: 37, count: 2, same_spot: false };
    let zoom = 6, presses = 0;
    while (!picks(cluster, zoom)) { zoom = closer(zoom); presses++; }
    expect([zoom, presses]).toEqual([MAX_ZOOM, 4]);
  });

  it("시설이 없으면 비어 있다", () => {
    expect(bunchFacilities([], 12)).toEqual({ items: [], clusters: [] });
  });
});
