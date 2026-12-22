// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
import { vworldApiKey } from "@/lib/vworld-presentation";
// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// MapLibre는 WebGL이 필요하다. 라이브러리(vworld-map-web) 위에 얹은 교통 지도 부품의 동작만 보도록
// maplibre-gl 생성자·카메라·마커·팝업을 대역으로 바꾼다(vitest.config가 라이브러리를 inline해 대역이 닿는다).
type Handler = (event?: unknown) => void;
const state = vi.hoisted(() => ({
  throwOnCreate: false,
  instances: [] as Array<{ easeTo: ReturnType<typeof vi.fn>; jumpTo: ReturnType<typeof vi.fn>; handlers: Map<string, Handler[]> }>,
  popups: [] as Array<{ element: HTMLElement }>,
}));
vi.mock("maplibre-gl/dist/maplibre-gl.css", () => ({}));
vi.mock("maplibre-gl", () => {
  class FakeMap {
    easeTo = vi.fn();
    jumpTo = vi.fn();
    handlers = new Map<string, Handler[]>();
    container = document.createElement("div");
    constructor() {
      if (state.throwOnCreate) throw new Error("Failed to initialize WebGL with https://api.vworld.kr/req/wmts/1.0.0/SECRET-KEY/Base/7/1/2.png");
      state.instances.push(this);
    }
    on(type: string, handler: Handler) { this.handlers.set(type, [...(this.handlers.get(type) ?? []), handler]); return this; }
    off() { return this; }
    addControl() { return this; }
    removeControl() { return this; }
    getContainer() { return this.container; }
    remove() {}
    resize() {}
    setStyle() {}
    setMinZoom() {}
    setMaxZoom() {}
    setMaxBounds() {}
    setTransformRequest() {}
    isMoving() { return false; }
    getZoom() { return 7; }
    getMaxZoom() { return 19; }
  }
  class FakeMarker {
    element: HTMLElement;
    constructor({ element }: { element?: HTMLElement }) { this.element = element ?? document.createElement("div"); this.element.classList.add("maplibregl-marker"); }
    setLngLat(lngLat: unknown) { this.element.dataset.lngLat = JSON.stringify(lngLat); return this; }
    setOffset() { return this; }
    addTo() { document.body.append(this.element); return this; }
    getElement() { return this.element; }
    remove() { this.element.remove(); }
  }
  class FakePopup {
    element = document.createElement("div");
    constructor() { this.element.className = "maplibregl-popup"; state.popups.push(this); }
    setLngLat() { return this; }
    setMaxWidth() { return this; }
    setOffset() { return this; }
    setDOMContent(node: HTMLElement) { this.element.append(node); return this; }
    addTo() { document.body.append(this.element); return this; }
    getElement() { return this.element; }
    on() { return this; }
    off() { return this; }
    remove() { this.element.remove(); }
  }
  class Control {}
  return { Map: FakeMap, NavigationControl: Control, ScaleControl: Control, GeolocateControl: Control, Marker: FakeMarker, Popup: FakePopup, addProtocol: () => {} };
});

import { VWorldMapView } from "vworld-map-web";
import { MapOverlapPicker } from "@kor-travel/ui/map-presentation";
import { mapErrorFallback } from "@/lib/map-error-fallback";
import { CameraRequest, ClusterBubble, MapMarkerButton, MarkerBadge, OverlapPopup, UserLocationMarker, type CameraTarget } from "./map-overlays";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let host: HTMLDivElement;
let root: Root;
beforeEach(() => {
  state.throwOnCreate = false; state.instances.length = 0; state.popups.length = 0;
  host = document.createElement("div"); document.body.append(host);
  root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); document.body.replaceChildren(); });

function render(children?: React.ReactNode, apiKey = "test-key") {
  act(() => root.render(<VWorldMapView apiKey={apiKey} center={[127.8, 36.2]} zoom={7} navigation={false} geolocate={false} scale={false}>{children}</VWorldMapView>));
}
function emit(type: string, event?: unknown) {
  act(() => { for (const handler of state.instances[0].handlers.get(type) ?? []) handler(event); });
}

describe("지도 카메라 요청", () => {
  const camera = (id: string): CameraTarget => ({ center: [127, 37], zoom: 11, id });
  it("지도 준비 뒤 첫 요청은 바로 옮기고, 같은 위치라도 새 요청이면 다시 이동한다", () => {
    render(<CameraRequest target={camera("rail_station:3:1")} />);
    emit("load");
    const map = state.instances[0];
    expect(map.jumpTo).toHaveBeenCalledWith({ center: [127, 37], zoom: 11 });
    render(<CameraRequest target={camera("rail_station:3:2")} />);
    expect(map.easeTo).toHaveBeenCalledTimes(1);
    expect(map.easeTo).toHaveBeenLastCalledWith({ center: [127, 37], zoom: 11 });
  });
  it("같은 요청의 재렌더는 사용자가 옮긴 화면을 되돌리지 않는다", () => {
    render(<CameraRequest target={camera("a")} />);
    emit("load");
    render(<CameraRequest target={camera("a")} />);
    expect(state.instances[0].easeTo).not.toHaveBeenCalled();
    expect(state.instances[0].jumpTo).toHaveBeenCalledTimes(1);
  });
});

describe("내 위치 점", () => {
  it("위치가 생기면 점 하나를 주유소 마커 위에 만들고, 이동하면 같은 점을 옮기며, 위치가 사라지거나 언마운트되면 지운다", () => {
    render(<UserLocationMarker position={undefined} />);
    emit("load");
    expect(document.querySelectorAll(".user-location-marker")).toHaveLength(0);
    render(<UserLocationMarker position={[128.7, 36.5]} />);
    const dots = () => document.querySelectorAll<HTMLElement>(".user-location-marker");
    expect(dots()).toHaveLength(1);
    expect(dots()[0].getAttribute("aria-label")).toBe("내 위치");
    expect(dots()[0].style.zIndex).toBe("6");
    expect(dots()[0].dataset.lngLat).toBe("[128.7,36.5]");
    render(<UserLocationMarker position={[128.71, 36.51]} />);
    expect(dots()).toHaveLength(1);
    expect(dots()[0].dataset.lngLat).toBe("[128.71,36.51]");
    render(<UserLocationMarker position={undefined} />);
    expect(dots()).toHaveLength(0);
    render(<UserLocationMarker position={[128.7, 36.5]} />);
    expect(dots()).toHaveLength(1);
    act(() => root.unmount());
    expect(dots()).toHaveLength(0);
    root = createRoot(host);
  });
});

describe("지도 초기화 실패(공용 MapStatusOverlay, vworld-map-web 1.1.0 errorFallback)", () => {
  const show = (apiKey: string, listAvailable = true) => act(() => root.render(<VWorldMapView apiKey={apiKey} center={[127.8, 36.2]} zoom={7}
    navigation={false} geolocate={false} scale={false} errorFallback={mapErrorFallback(listAvailable)} />));
  const overlay = () => host.querySelector<HTMLElement>('[data-slot="map-status-overlay"]');
  it.each(["", "  ", "CHANGE_ME", "replace-with-vworld-browser-key", undefined])("키가 %j이면 지도를 만들지 않고 공용 판으로 목록 보기를 안내한다", (key) => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    try {
      show(vworldApiKey(key) ?? "");
      expect(state.instances).toHaveLength(0);
      expect(overlay()?.dataset.code).toBe("missing-api-key");
      expect(overlay()?.dataset.state).toBe("error");
      expect(host.textContent).toContain("지도 키가 설정되지 않았습니다");
      expect(host.textContent).toContain("목록 보기에서 장소를 확인할 수 있습니다.");
      expect(warn).toHaveBeenCalledWith("[ForestMap] 지도를 표시할 수 없습니다", "missing-api-key");
    } finally { warn.mockRestore(); }
  });
  it("목록 보기가 없는 화면은 목록 보기를 안내하지 않는다", () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    try {
      show("");
      act(() => root.render(<p>다른 화면</p>));
      show("", false);
      expect(overlay()?.dataset.code).toBe("missing-api-key");
      expect(host.textContent).not.toContain("목록 보기");
    } finally { warn.mockRestore(); }
  });
  it("지도를 만들 수 없으면 페이지를 깨지 않고 실패 판을 보이며 원본 오류(키 포함 URL)는 남기지 않는다", () => {
    state.throwOnCreate = true;
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    const error = vi.spyOn(console, "error").mockImplementation(() => {});
    try {
      expect(() => show("test-key")).not.toThrow();
      expect(overlay()?.dataset.state).toBe("error");
      expect(overlay()?.getAttribute("role") ?? overlay()?.querySelector('[role="alert"]')).toBeTruthy();
      expect(host.querySelector("[data-testid=vworld-map-container]")).toBeNull();
      const logged = JSON.stringify([...warn.mock.calls, ...error.mock.calls]);
      expect(logged).not.toContain("SECRET-KEY");
      expect(host.innerHTML).not.toContain("SECRET-KEY");
    } finally { warn.mockRestore(); error.mockRestore(); }
  });
});

describe("마커와 팝업 접근성", () => {
  it("선택 상태를 마커 요소의 aria-pressed로 알리고, 포인터를 통과시키며, 누른 마커 요소를 넘긴다", () => {
    const onClick = vi.fn();
    render(<>
      <MapMarkerButton lngLat={[127, 37]} ariaLabel="철도역 서울역 상세 보기" interactionId="rail_station:1" className="forest-map-marker rail_station" pressed passThrough zIndex={4} onClick={onClick}><span /></MapMarkerButton>
      <MapMarkerButton lngLat={[127.1, 37]} ariaLabel="묶음" interactionId="cluster:1" className="map-cluster" isCluster onClick={onClick}><span /></MapMarkerButton>
    </>);
    emit("load");
    const selected = document.querySelector<HTMLElement>("[aria-label='철도역 서울역 상세 보기']")!;
    expect(selected.classList.contains("maplibregl-marker")).toBe(true);
    expect(selected.getAttribute("role")).toBe("button");
    expect(selected.getAttribute("aria-pressed")).toBe("true");
    expect(document.querySelector("[aria-label='묶음']")!.hasAttribute("aria-pressed")).toBe(false);
    expect(selected.style.zIndex).toBe("4");
    expect(selected.style.pointerEvents).toBe("none");
    act(() => selected.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true })));
    expect(onClick).toHaveBeenCalledWith(selected);
  });
  it("누른 묶음 원이 라이브러리 bring-to-front로 선택 마커를 덮지 않는다(선택 4 > 묶음 3 > 일반)", async () => {
    const markers = (onClick = vi.fn()) => <>
      <MapMarkerButton lngLat={[127, 37]} ariaLabel="묶음" interactionId="cluster:1" className="map-cluster" zIndex={3} isCluster onClick={onClick}><span /></MapMarkerButton>
      <MapMarkerButton lngLat={[127, 37]} ariaLabel="선택" interactionId="rail_station:1" className="forest-map-marker" zIndex={4} pressed passThrough onClick={onClick}><span /></MapMarkerButton>
      <MapMarkerButton lngLat={[127.2, 37]} ariaLabel="일반" interactionId="rail_station:2" className="forest-map-marker" onClick={onClick}><span /></MapMarkerButton>
    </>;
    render(markers());
    emit("load");
    const z = (label: string) => document.querySelector<HTMLElement>(`[aria-label='${label}']`)!.style.zIndex;
    const settle = () => act(async () => { await Promise.resolve(); });
    // 라이브러리 Marker는 누른 마커를 전역 카운터(1001+)로 올린다. 겹친 지점 팝업을 연 묶음 원이 그 경우다.
    act(() => document.querySelector<HTMLElement>("[aria-label='묶음']")!.click());
    await settle();
    act(() => document.querySelector<HTMLElement>("[aria-label='일반']")!.click());
    await settle();
    expect([z("선택"), z("묶음"), z("일반")]).toEqual(["4", "3", ""]);
    // 부모가 다시 그려도(라이브러리 상태 effect가 다시 돈다) 올린 값으로 돌아가지 않는다.
    render(markers(vi.fn()));
    await settle();
    expect([z("선택"), z("묶음"), z("일반")]).toEqual(["4", "3", ""]);
  });
  it("Escape로 팝업을 닫는다(목록 버튼에 포커스가 있어도)", () => {
    const onClose = vi.fn();
    render(<OverlapPopup lngLat={[127, 37]} onClose={onClose}>
      <MapOverlapPicker items={["시험항"]} itemKey={name => name} renderItem={name => name}
        onSelect={vi.fn()} onDismiss={onClose} popupRoot={panel => panel.closest<HTMLElement>(".maplibregl-popup")} />
    </OverlapPopup>);
    emit("load");
    const button = state.popups[0].element.querySelector("button")!;
    act(() => { button.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, isComposing: true })); });
    expect(onClose).not.toHaveBeenCalled();
    act(() => { button.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })); });
    expect(onClose).toHaveBeenCalledTimes(1);
    act(() => { document.body.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })); });
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});

describe("공용 지도 마커 규격", () => {
  it.each([
    [1, "곳", "1곳", 13], [9999, "곳", "9999곳", 12], [12066, "곳", "1.2만곳", 11], [230000, "건", "23만건", 13],
  ] as const)("묶음 %i%s의 지름과 원 안 표기", (count, unit, text, fontSize) => {
    act(() => root.render(<ClusterBubble count={count} unit={unit} />));
    const circle = host.querySelector<HTMLElement>(`[data-feature-count="${count}"]`)!;
    expect(circle.dataset.slot).toBe("map-cluster-bubble");
    expect(circle.getAttribute("aria-hidden")).toBe("true");
    expect(circle.textContent).toBe(text);
    expect([circle.style.width, circle.style.height, circle.style.fontSize]).toEqual(["44px", "44px", `${fontSize}px`]);
  });

  it("일반 장소와 도로 돌발의 배지·글리프 크기를 구분하고 선택 표시를 남긴다", () => {
    act(() => root.render(<>
      <MarkerBadge markerIcon="parking" markerColor="P-04" incident={false} />
      <MarkerBadge markerIcon="roadblock" markerColor="P-13" incident selected />
    </>));
    const badges = [...host.querySelectorAll<HTMLElement>("[data-marker-icon]")];
    expect(badges.map(({ style }) => [style.width, style.height, style.fontSize])).toEqual([
      ["33px", "33px", "19.5px"], ["36px", "36px", "21px"],
    ]);
    expect(badges[1].style.outlineOffset).toBe("2px");
  });
});
