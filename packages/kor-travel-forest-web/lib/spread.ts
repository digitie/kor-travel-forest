import { mapClusterSize } from "@kor-travel/ui/map-shell";

import type { Cluster, MapItem, Place } from "./api";

/** 이 확대 단계부터 산을 묶지 않고 이름을 적는다. 서버의 TRAIL_MIN_ZOOM과 같다. */
export const TRAIL_ZOOM = 9;
export const PIN = 30;

type Mark = { x: number; y: number; radius: number };
type Box = { left: number; right: number; top: number; bottom: number };

/** 이름은 표식 가운데에서 16px 아래에 15px 높이로 적는다. 너비는 글자 수로 어림한다. */
const nameBox = (x: number, y: number, name: string): Box => ({ left: x - name.length * 6.5, right: x + name.length * 6.5, top: y + 16, bottom: y + 31 });
/** 산길들의 가운데에 둔 산 표식. 봉우리와 무장애나눔길도 산길 단추에 들지만 정확한 자리라 옮기지 않는다. */
export const isMountain = ({ icon }: Pick<Place, "icon">) => icon === "trail";
const between = (box: Box, mark: Mark) => Math.hypot(Math.max(box.left - mark.x, 0, mark.x - box.right), Math.max(box.top - mark.y, 0, mark.y - box.bottom)) - mark.radius;
const apart = (a: Box, b: Box) => Math.max(b.left - a.right, a.left - b.right, b.top - a.bottom, a.top - b.bottom);

/** 경위도를 그 확대 단계의 화면 픽셀로 바꾼다. */
const pixels = (zoom: number) => {
  const scale = 512 * 2 ** zoom;
  return ({ longitude, latitude }: { longitude: number; latitude: number }) => {
    const sine = Math.sin(latitude * Math.PI / 180);
    return { x: (longitude / 360 + .5) * scale, y: (.5 - Math.log((1 + sine) / (1 - sine)) / (4 * Math.PI)) * scale };
  };
};

const GAP = 2, NEAR = 200;
const STEPS: [number, number][] = [[0, 0], ...[8, 16, 24, 32, 40, 48, 56, 64, 80, 96].flatMap(length =>
  Array.from({ length: 16 }, (_, turn): [number, number] => [Math.round(length * Math.cos(turn * Math.PI / 8)), Math.round(length * Math.sin(turn * Math.PI / 8))]))];

/**
 * 산 표식과 이름이 다른 표식과 겹치면 가까운 빈자리로 비켜 그릴 거리(px).
 * 휴양림과 시설은 정확한 자리라 옮기지 않는다. 산 표식은 산길들의 가운데라 대략의 자리다. 확대하면 거리가 벌어져 제자리로 돌아온다.
 */
export function trailOffsets(places: Place[], clusters: Cluster[], zoom: number): Map<string, [number, number]> {
  const at = pixels(zoom);
  const marks: Mark[] = [
    ...places.filter(place => !isMountain(place)).map(place => ({ ...at(place), radius: PIN / 2 })),
    ...clusters.map(cluster => ({ ...at(cluster), radius: mapClusterSize(cluster.count) / 2 }))];
  const names: Box[] = [], offsets = new Map<string, [number, number]>();
  for (const trail of places.filter(isMountain).sort((a, b) => a.id < b.id ? -1 : 1)) {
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

/** 산길 화면의 시설 표식 지름(px). 길을 덜 가리도록 첫 화면의 표식보다 작다. */
export const SMALL_PIN = 22;
/** 지도를 가장 크게 확대한 단계. */
export const MAX_ZOOM = 18;

/** 묶음을 누르면 이만큼 확대한다. 가장 큰 단계까지 가므로 그래도 풀리지 않는 묶음은 목록으로 고른다. */
export const closer = (zoom: number) => Math.min(MAX_ZOOM, zoom + 3);
export const picks = (cluster: Cluster, zoom: number) => cluster.same_spot || zoom > MAX_ZOOM - .05;

type Group = { longitude: number; latitude: number; members: Place[] };

/** 가장 가까운 둘부터 합치고, 남은 표식이 모두 떨어지면 끝난다. */
function grouped(places: Place[], zoom: number): Group[] {
  const size = SMALL_PIN + GAP, at = pixels(zoom);
  const groups = places.map(place => ({ longitude: place.longitude, latitude: place.latitude, members: [place] }));
  for (;;) {
    let pair: [number, number] | null = null, least = size;
    for (let a = 0; a < groups.length; a++) for (let b = a + 1; b < groups.length; b++) {
      const one = at(groups[a]), other = at(groups[b]), gap = Math.hypot(one.x - other.x, one.y - other.y);
      if (gap < least) { least = gap; pair = [a, b]; }
    }
    if (!pair) return groups;
    const [kept] = groups.splice(pair[1], 1), into = groups[pair[0]];
    const total = into.members.length + kept.members.length;
    for (const axis of ["longitude", "latitude"] as const) into[axis] = (into[axis] * into.members.length + kept[axis] * kept.members.length) / total;
    into.members.push(...kept.members);
  }
}

/** 산길 화면의 시설을 서로 겹치지 않게 묶는다. 끝까지 확대해도 풀리지 않는 묶음은 `same_spot`이고, 누르면 고르는 목록이 열린다. */
export function bunchFacilities(places: Place[], zoom: number): { items: MapItem[]; clusters: Cluster[] } {
  const clusters: Cluster[] = [], items: MapItem[] = [];
  for (const { longitude, latitude, members } of grouped(places, zoom)) {
    items.push(...members.map(place => ({ ...place, cluster: members.length > 1 ? clusters.length : null })));
    if (members.length > 1) clusters.push({ longitude, latitude, count: members.length, same_spot: grouped(members, MAX_ZOOM).length === 1 });
  }
  return { items, clusters };
}
