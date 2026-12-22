export const FUEL_PRODUCT_LABELS: Record<string, string> = {
  B027: "휘발유",
  B034: "고급유",
  D047: "경유",
  C004: "등유",
  K015: "LPG",
};

export function fuelProductLabel(productCode: string | null | undefined) {
  if (!productCode) return "유종 미상";
  return FUEL_PRODUCT_LABELS[productCode] ?? `유종 ${productCode}`;
}

const SHORT_FUEL_LABELS: Readonly<Record<string, string>> = { B027: "휘", D047: "경", B034: "고" };

export function shortFuelProductLabel(productCode: string) {
  return SHORT_FUEL_LABELS[productCode] ?? fuelProductLabel(productCode);
}

export function collectionSourceLabel(source: string) {
  if (source.includes("krforest")) return "산림청 자연휴양림 정보";
  if (source.includes("krmount")) return "한국등산·트레킹지원센터 숲길 정보";
  if (source.includes("fuel") || source.includes("opinet")) return "전국 주유소·유가 정보";
  return source;
}

export function placeKindLabel(kind: string) {
  return ({ fuel_station: "주유소" } as Record<string, string>)[kind] ?? kind;
}
