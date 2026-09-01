export type CrosshairPoint = { x: number; y: number };

export type CrosshairEvent<TTime> = {
  time?: TTime;
  point?: CrosshairPoint;
};

type CrosshairSeries = {
  coordinateToPrice: (coordinate: number) => number | null;
  data: () => readonly unknown[];
};

type CrosshairTarget<TTime, TSeries extends CrosshairSeries> = {
  setCrosshairPosition: (price: number, time: TTime, series: TSeries) => void;
  clearCrosshairPosition: () => void;
};

/** Keep a second chart's vertical crosshair at the source chart's time. */
export function syncCrosshairToChart<TTime, TSeries extends CrosshairSeries>(
  target: CrosshairTarget<TTime, TSeries>,
  targetSeries: TSeries,
  event: CrosshairEvent<TTime>,
): boolean {
  if (event.time == null || event.point == null || targetSeries.data().length === 0) {
    target.clearCrosshairPosition();
    return false;
  }

  const targetPrice = targetSeries.coordinateToPrice(0);
  target.setCrosshairPosition(
    targetPrice != null && Number.isFinite(targetPrice) ? targetPrice : 0,
    event.time,
    targetSeries,
  );
  return true;
}
