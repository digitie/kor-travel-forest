// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import { FuelRegionBoundary } from "./fuel-region-boundary";

const get = vi.hoisted(() => vi.fn());
vi.mock("@/lib/public-fuel", () => ({ publicFuelGet: get }));
vi.mock("vworld-map-web", () => ({
  AdminBoundaryLayer: ({ selectedCode }: { selectedCode: string }) => <span>{selectedCode}</span>,
}));

it("선택 전과 해제 후에는 조회하지 않고 이전 응답은 새 지역을 덮지 않는다", async () => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  const host = document.createElement("div");
  const root = createRoot(host);
  const render = (id?: string) => act(async () => root.render(
    <FuelRegionBoundary region={id ? { sido_value: "01", sigungu_value: id } : undefined} />,
  ));
  const payload = (code: string) => ({ boundary: { code, data: { features: [{ properties: { __vworld_code: code } }] } } });
  let resolve!: (value: unknown) => void;
  const old = new Promise(done => { resolve = done; });
  get.mockReturnValueOnce(old).mockResolvedValueOnce(payload("11680"));
  try {
    await render();
    expect(get).not.toHaveBeenCalled();
    await render("0101");
    await render("0102");
    expect(get.mock.calls[0][1].aborted).toBe(true);
    await act(async () => resolve(payload("11110")));
    expect(host.textContent).toBe("11680");
    await render();
    expect(host.textContent).toBe("");
    expect(get).toHaveBeenCalledTimes(2);
    expect(get.mock.calls[1][1].aborted).toBe(true);
  } finally {
    await act(async () => root.unmount());
    vi.unstubAllGlobals();
  }
});
