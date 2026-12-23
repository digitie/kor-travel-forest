/** 지도 위에 겹쳐 연 것. 뒤로 가기는 마지막 것부터 하나씩 닫는다. */
export type View = { type: "place"; id: string } | { type: "trail"; id: string } | { type: "course"; id: string; trail: string } | { type: "sources" };

export const viewKey = (view: View) => `${view.type}:${view.type === "sources" ? "" : view.id}`;

export function viewsFromQuery(query: string): View[] {
  const params = new URLSearchParams(query);
  const place = params.get("place"), trail = params.get("trail"), course = params.get("course");
  if (place) return [{ type: "place", id: place }];
  if (!trail) return [];
  return course ? [{ type: "trail", id: trail }, { type: "course", id: course, trail }] : [{ type: "trail", id: trail }];
}

/** 나눌 수 있는 주소. 출처 화면은 주소에 남기지 않는다. */
export function queryOf(view: View | undefined): string {
  if (!view || view.type === "sources") return "";
  const params: Record<string, string> = view.type === "place" ? { place: view.id } : view.type === "trail" ? { trail: view.id } : { trail: view.trail, course: view.id };
  return `?${new URLSearchParams(params)}`;
}
