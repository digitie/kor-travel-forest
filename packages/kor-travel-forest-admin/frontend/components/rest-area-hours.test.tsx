import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";
import type { Place } from "@/lib/journey";
import { PlaceInspector } from "./place-inspector";

const area: Place = {
  id: 1, name: "중앙휴게소", source: "krex_rest_area", kind: "rest_area",
  longitude: 127, latitude: 37.5, prices: [], facilities: ["전기차 충전"], line_names: [],
  updated_at: "2026-12-11T16:00:00Z",
};

test.each([
  [{ open: "00:00", close: "23:59" }, "00:00 ~ 23:59"],
  [{ open: null, close: "02:00" }, "시작 미제공 ~ 02:00"],
  [undefined, "미제공"],
] as const)("휴게소 지도 상세는 운영 요일과 매장 영업 여부를 단정하지 않는다 (%j)", (opening_hours, expected) => {
  const html = renderToStaticMarkup(<PlaceInspector place={{ ...area, opening_hours }} onClose={() => {}} />);
  expect(html).toContain('aria-label="중앙휴게소 운영시간"');
  expect(html).toContain(expected);
  expect(html).toContain("전국휴게소정보 표준데이터");
  expect(html).toContain("개별 매장");
  expect(html).not.toMatch(/24시간|운영 중|휴무/);
});
