// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { PlaceDetails } from "./journey-controls";
import type { Place } from "@/lib/journey";

beforeEach(() => { Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true }); });
afterEach(() => vi.unstubAllGlobals());

test("주유소 현재 가격은 이력 위에 있고 유효 가격·실관측 시각·오래된 관측을 구분한다", () => {
  vi.useFakeTimers(); vi.setSystemTime(new Date("2026-10-28T03:00:00Z"));
  try {
    const place: Place = { id: 1, kind: "fuel_station", source: "opinet_browser", brand_code: "SOL", name: "시험 주유소", address: "서울시 시험로 123", subtitle: "서울시 시험로 123", longitude: 127, latitude: 37, line_names: [], facilities: [], updated_at: "2026-10-28T03:00:00Z", prices: [
      { product_code: "B027", price: 1700, observed_at: "2026-10-20T03:00:00Z", provider_updated_at: "2026-10-19T03:00:00Z" },
      { product_code: "D047", price: 0, observed_at: "2026-10-28T03:00:00Z" },
    ] };
    const node = document.createElement("div"); node.innerHTML = renderToStaticMarkup(<PlaceDetails place={place} />);
    const actions = node.querySelector('[role="group"][aria-label="시험 주유소 주소와 길찾기"]')!;
    expect(actions.closest("details")).toBeNull();
    expect(actions.textContent).toContain("주소 공유");
    expect(actions.textContent).toContain("주소 복사");
    expect(node.querySelector("img")?.alt).toBe("S-OIL");
    expect(node.querySelector('[aria-label="주소 안내"]')).not.toBeNull();
    expect([...node.querySelectorAll(".place-details > p")].some((item) => item.textContent?.includes(place.address!))).toBe(false);
    expect(node.querySelectorAll(".price-grid > div")).toHaveLength(1);
    expect(node.querySelector(".price-grid time")?.getAttribute("datetime")).toBe("2026-10-20T03:00:00Z");
    expect(node.querySelector(".fuel-price-old")?.textContent).toBe("7일 이전 관측");
    expect(node.innerHTML.indexOf("price-grid")).toBeLessThan(node.innerHTML.indexOf("fuel-station-history"));
    expect(node.querySelector(".fuel-current-price-label")).toBeNull();
    expect(node.querySelector('[aria-label="휘발유 가격 기준 안내"]')).not.toBeNull();
  } finally { vi.useRealTimers(); }
});

test("공개 상세는 오래된 유가 옆에 업데이트를 한 번 제공한다", async () => {
  const refresh = vi.fn();
  const fresh = new Date().toISOString();
  const place: Place = {
    id: 4, kind: "fuel_station", source: "opinet_browser", name: "시험 주유소", line_names: [], updated_at: fresh,
    longitude: 127, latitude: 37, facilities: [],
    prices: [{ product_code: "C004", price: 1300, observed_at: "2020-01-01T00:00:00Z" },
      { product_code: "D047", price: 1520, observed_at: fresh }],
  };
  const host = document.createElement("div"); document.body.append(host); const root = createRoot(host);
  try {
    await act(async () => root.render(<PlaceDetails place={place} publicFuel={{ onRefresh: refresh, refreshing: false }} />));
    const rows = host.querySelectorAll(".public-fuel-current-prices dd");
    expect(rows[0].textContent).toContain("오래됨");
    expect(rows[1].textContent).not.toContain("오래됨");
    const button = rows[0].querySelector("button");
    expect(button?.textContent).toBe("업데이트");
    expect(rows[1].querySelector("button")).toBeNull();
    await act(async () => button!.click());
    expect(refresh).toHaveBeenCalledTimes(1);
  } finally { await act(async () => root.unmount()); host.remove(); }
});
