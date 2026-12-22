// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
import { describe, expect, it } from "vitest";
import { PLACE_MARKER_STYLE, placeMarkerColor, placeMarkerStyle, priceMarkerLabel, priceSpeech } from "./place-marker-style";
import { getMakiGlyph, PALETTE } from "./vendor/map-marker-react";

const observed = "2026-10-08T00:00:00Z";
const prices = [
  { product_code: "C004", price: 1300, observed_at: observed },
  { product_code: "B034", price: 1900, observed_at: observed },
  { product_code: "D047", price: 1550, observed_at: observed },
  { product_code: "B027", price: 1650, observed_at: observed },
  { product_code: "K015", price: null, observed_at: observed },
];

describe("Map 마커 매핑", () => {
  it("Map provider가 같은 데이터에 쓰는 maki·팔레트를 그대로 쓴다", () => {
    expect(PLACE_MARKER_STYLE.fuel_station).toEqual({ markerIcon: "fuel", markerColor: "P-08" });
    expect(PLACE_MARKER_STYLE.rest_area).toEqual({ markerIcon: "fast-food", markerColor: "P-06" });
    expect(PLACE_MARKER_STYLE.highway_incident).toEqual({ markerIcon: "roadblock", markerColor: "P-13" });
    expect(PLACE_MARKER_STYLE.airport).toEqual({ markerIcon: "airport", markerColor: "P-10" });
  });
  it("모든 종류가 첫 글자 배지가 아닌 maki 글리프와 서로 다른 색을 받는다", () => {
    // highway_incident의 "roadblock"은 Map #1311(bcbd14c2) 전까지 글리프가 없어 "R" 배지로 떨어졌다.
    for (const kind of Object.keys(PLACE_MARKER_STYLE)) expect(getMakiGlyph(placeMarkerStyle(kind).markerIcon), kind).not.toBeNull();
    const colors = Object.values(PLACE_MARKER_STYLE).map((style) => style.markerColor);
    expect(new Set(colors).size).toBe(colors.length);
    expect(placeMarkerColor("rail_station")).toBe(PALETTE["P-01"]);
  });
  it("모르는 종류는 Map 기본 마커로 떨어진다", () => expect(placeMarkerStyle("unknown")).toEqual({ markerIcon: "marker", markerColor: null }));
});

describe("가격 라벨", () => {
  it("Map과 같은 짧은 표기·순서로 한 줄에 한 유종을 쓰고 값 없는 행은 뺀다", () => expect(priceMarkerLabel(prices)).toBe("휘 1,650\n경 1,550\n고 1,900\n등유 1,300"));
  it("표시 유종 필터를 따른다", () => expect(priceMarkerLabel(prices, ["D047"])).toBe("경 1,550"));
  it("공개 단일 유종 마커는 가격만 쓰고 낭독 이름을 유지한다", () => {
    expect(priceMarkerLabel(prices, ["C004"], false)).toBe("1,300");
    expect(priceSpeech(prices, ["C004"])).toBe("등유 1,300원");
  });
  it("표시할 가격이 없으면 라벨을 만들지 않는다", () => {
    expect(priceMarkerLabel([])).toBeNull();
    expect(priceMarkerLabel(prices, ["K015"])).toBeNull();
  });
  it("화면 낭독기에는 유종 이름과 단위를 준다", () => expect(priceSpeech(prices, ["B027", "B034"])).toBe("휘발유 1,650원, 고급유 1,900원"));
});
