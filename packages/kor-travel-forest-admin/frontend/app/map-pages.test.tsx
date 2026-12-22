// @vitest-environment jsdom
import { cleanup, render } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import FerryPage from "./ferry/page";
import FuelPage from "./fuel/page";
import HighwaysPage from "./highways/page";

vi.mock("@/components/admin-shell", () => ({ PageHeader: () => null }));
vi.mock("@/components/forest-map", () => ({ ForestMap: () => <section /> }));
vi.mock("@/components/highway-journey", () => ({ HighwayJourney: () => <section /> }));
vi.mock("@/components/forest-reference-list", () => ({ ForestReferenceList: () => <section /> }));

afterEach(cleanup);

test.each([
  { Page: FuelPage, panels: ["전기차 충전소"] },
  { Page: HighwaysPage, panels: ["졸음쉼터"] },
  { Page: FerryPage, panels: ["여객선 운항 현황", "운항 예보", "여객선 제원"] },
])("지도 다음에 부가 정보를 모두 제공한다: $panels", ({ Page, panels }) => {
  const { container } = render(<Page />);
  expect(Array.from(container.querySelectorAll("section ~ details > summary"), node => node.textContent)).toEqual(panels);
});
