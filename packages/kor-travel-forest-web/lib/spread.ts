import type { Cluster, Place } from "./api";

/** 이 확대 단계부터 산을 묶지 않고 이름을 적는다. 서버의 TRAIL_MIN_ZOOM과 같다. */
export const TRAIL_ZOOM = 9;
export const PIN = 30;
export const bunchPixels = (count: number) => count > 99 ? 46 : count > 19 ? 40 : count > 5 ? 34 : 30;

type Mark = { x: number; y: number; radius: number };
type Box = { left: number; right: number; top: number; bottom: number };

/** 이름은 표식 가운데에서 16px 아래에 15px 높이로 적는다. 너비는 글자 수로 어림한다. */
const nameBox = (x: number, y: number, name: string): Box => ({ left: x - name.length * 6.5, right: x + name.length * 6.5, top: y + 16, bottom: y + 31 });
const between = (box: Box, mark: Mark) => Math.hypot(Math.max(box.left - mark.x, 0, mark.x - box.right), Math.max(box.top - mark.y, 0, mark.y - box.bottom)) - mark.radius;
const apart = (a: Box, b: Box) => Math.max(b.left - a.right, a.left - b.right, b.top - a.bottom, a.top - b.bottom);

const GAP = 2, NEAR = 200;
const STEPS: [number, number][] = [[0, 0], ...[8, 16, 24, 32, 40, 48, 56, 64, 80, 96].flatMap(length =>
  Array.from({ length: 16 }, (_, turn): [number, number] => [Math.round(length * Math.cos(turn * Math.PI / 8)), Math.round(length * Math.sin(turn * Math.PI / 8))]))];

/**
 * 산 표식과 이름이 다른 표식과 겹치면 가까운 빈자리로 비켜 그릴 거리(px).
 * 휴양림과 시설은 정확한 자리라 옮기지 않는다. 산 표식은 산길들의 가운데라 대략의 자리다. 확대하면 거리가 벌어져 제자리로 돌아온다.
 */
export function trailOffsets(places: Place[], clusters: Cluster[], zoom: number): Map<string, [number, number]> {
  const scale = 512 * 2 ** zoom;
  const at = ({ longitude, latitude }: { longitude: number; latitude: number }) => {
    const sine = Math.sin(latitude * Math.PI / 180);
    return { x: (longitude / 360 + .5) * scale, y: (.5 - Math.log((1 + sine) / (1 - sine)) / (4 * Math.PI)) * scale };
  };
  const marks: Mark[] = [
    ...places.filter(place => place.kind !== "trail").map(place => ({ ...at(place), radius: PIN / 2 })),
    ...clusters.map(cluster => ({ ...at(cluster), radius: bunchPixels(cluster.count) / 2 }))];
  const names: Box[] = [], offsets = new Map<string, [number, number]>();
  for (const trail of places.filter(place => place.kind === "trail").sort((a, b) => a.id < b.id ? -1 : 1)) {
    const { x, y } = at(trail);
    const nearMarks = marks.filter(mark => Math.abs(mark.x - x) < NEAR && Math.abs(mark.y - y) < NEAR);
    const nearNames = names.filter(box => box.left < x + NEAR && box.right > x - NEAR && Math.abs(box.top - y) < NEAR);
    let best = STEPS[0], room = -Infinity;
    for (const step of STEPS) {
      const mark = { x: x + step[0], y: y + step[1], radius: PIN / 2 }, box = nameBox(mark.x, mark.y, trail.name);
      const clear = Math.min(
        ...nearMarks.map(other => Math.min(Math.hypot(other.x - mark.x, other.y - mark.y) - other.radius - mark.radius, between(box, other))),
        ...nearNames.map(other => Math.min(between(other, mark), apart(other, box))));
      if (clear > room) { best = step; room = clear; }
      if (clear >= GAP) break;
    }
    marks.push({ x: x + best[0], y: y + best[1], radius: PIN / 2 });
    names.push(nameBox(x + best[0], y + best[1], trail.name));
    offsets.set(trail.id, best);
  }
  return offsets;
}
