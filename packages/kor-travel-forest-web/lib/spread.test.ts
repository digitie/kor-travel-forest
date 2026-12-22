import { describe, expect, it } from "vitest";

import type { Place } from "./api";
import { trailOffsets } from "./spread";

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

  it("이름을 덮는 표식도 피하고, 확대하면 제자리로 돌아온다", () => {
    const near = [place("trail", "대야산", 127, 37), place("forest", "숲", 127, 37 - degrees(24) * .8)];
    expect(trailOffsets(near, [], 9).get("대야산")).not.toEqual([0, 0]);
    expect(trailOffsets(near, [], 11).get("대야산")).toEqual([0, 0]);
  });
});
