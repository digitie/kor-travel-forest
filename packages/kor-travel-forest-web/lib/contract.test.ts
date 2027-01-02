import { readFileSync } from "node:fs";
import path from "node:path";
import { expect, it } from "vitest";

import { TRAIL_ZOOM } from "./spread";

const ROOT = path.resolve(__dirname, "../../..");
const schemas = JSON.parse(readFileSync(path.join(ROOT, "docs/openapi.json"), "utf8")).components.schemas as Record<string, { properties: Record<string, unknown> }>;
const source = readFileSync(path.join(__dirname, "api.ts"), "utf8");

/** `api.ts`의 타입 하나가 적은 이름. 중첩한 객체의 이름은 뺀다. */
function names(type: string): string[] {
  let body = source.split(`export type ${type} = `)[1].split(/;\n(?:export|const|\/\*\*|\n)/)[0];
  for (let last = ""; last !== body;) { last = body; body = body.replace(/(?<=:[^;]*)\{[^{}]*\}/g, "{}"); }
  return [...body.matchAll(/(?:^|[{;])\s*(\w+):/g)].map(match => match[1]);
}

it.each([
  ["Place", "PublicPlace"], ["Cluster", "PublicCluster"], ["MapData", "PublicMap"], ["Source", "PublicSource"], ["PlaceDetail", "PublicPlaceDetail"],
  ["Course", "PublicCourse"], ["Trail", "PublicTrail"], ["SearchResult", "PublicSearchResult"], ["Found", "PublicSearchItem"],
  ["Section", "PublicSection"], ["Control", "PublicControl"], ["Controls", "PublicControls"], ["ParkLink", "PublicPark"], ["ParkTrail", "PublicParkTrail"], ["Hidden", "PublicHidden"],
])("%s는 서버의 %s와 같은 이름을 쓴다", (type, schema) => {
  expect(names(type).sort()).toEqual(Object.keys(schemas[schema].properties).sort());
});

it("산을 묶지 않는 확대 단계가 서버와 같다", () => {
  const catalog = readFileSync(path.join(ROOT, "backend/app/services/public_catalog.py"), "utf8");
  expect(catalog).toMatch(new RegExp(`^TRAIL_MIN_ZOOM = ${TRAIL_ZOOM}(\\.0)?$`, "m"));
});
