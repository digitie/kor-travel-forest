export function fuelDrivingCosts(metrics: { average_price: number; minimum_price: number; maximum_price: number }, liters: number, kmPerLiter: number) {
  const volume = Number.isFinite(liters) && liters > 0 && liters <= 1000 ? liters : null;
  const efficiency = Number.isFinite(kmPerLiter) && kmPerLiter > 0 && kmPerLiter <= 100 ? kmPerLiter : null;
  return {
    averageFill: volume === null ? null : metrics.average_price * volume,
    minimumFill: volume === null ? null : metrics.minimum_price * volume,
    maximumFill: volume === null ? null : metrics.maximum_price * volume,
    saving: volume === null ? null : (metrics.average_price - metrics.minimum_price) * volume,
    savingPercent: metrics.average_price > 0 ? (metrics.average_price - metrics.minimum_price) / metrics.average_price * 100 : null,
    costPer100Km: efficiency === null ? null : metrics.average_price * 100 / efficiency,
    minimumCostPer100Km: efficiency === null ? null : metrics.minimum_price * 100 / efficiency,
  };
}
