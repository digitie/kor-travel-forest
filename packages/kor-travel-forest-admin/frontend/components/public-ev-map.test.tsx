// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, expect, test, vi } from "vitest";
import PublicEvMap from "./public-ev-map";

const map = vi.hoisted(() => ({ on: vi.fn(), off: vi.fn(), fitBounds: vi.fn(), easeTo: vi.fn() }));
vi.mock("maplibre-gl", () => ({ setWorkerUrl: vi.fn() }));
vi.mock("vworld-map-web", async () => {
  const { useEffect } = await import("react");
  return {
    VWorldMapView({ children, onLoad }: { children: ReactNode; onLoad: (instance: typeof map) => void }) {
      useEffect(() => { onLoad(map); }, [onLoad]);
      return children;
    },
    ClusterLayer: () => null,
  };
});
vi.mock("./map-overlays", () => ({
  ZoomButtons: () => null, CollapsedAttribution: () => null, UserLocationMarker: () => null,
}));

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

test("취소된 위치 응답은 다음 위치 요청이나 해제한 지도를 건드리지 않는다", async () => {
  const callbacks: PositionCallback[] = [];
  const geolocation = { getCurrentPosition: (success: PositionCallback) => callbacks.push(success) };
  vi.stubGlobal("navigator", { geolocation });
  const props = { items: [], fit: false, select: vi.fn(), searchArea: vi.fn() };
  const view = render(<PublicEvMap {...props} request={{}} />);
  const locate = screen.getByRole("button", { name: "내 위치로 이동" });
  const respond = (index: number) => act(async () => {
    callbacks[index]({ coords: { longitude: 127, latitude: 37 } } as GeolocationPosition);
  });
  fireEvent.click(locate);
  view.rerender(<PublicEvMap {...props} request={{}} />);
  fireEvent.click(locate);
  await respond(0);
  expect(map.easeTo).not.toHaveBeenCalled();
  expect(screen.getByText("위치 확인 중…")).toBeTruthy();
  await respond(1);
  expect(map.easeTo).toHaveBeenCalledExactlyOnceWith({ center: [127, 37], zoom: 14 });
  fireEvent.click(locate);
  view.unmount();
  await respond(2);
  expect(map.easeTo).toHaveBeenCalledTimes(1);
  expect(map.off).toHaveBeenCalledWith("movestart", expect.any(Function));
});
