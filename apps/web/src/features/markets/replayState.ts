import type {
  ChartStudyInstanceState,
  ChartStudySessionState,
} from './chartStudyState';
import type { ChartStudyObject } from './chartStudiesApi';

/**
 * 把服务端历史会话裁剪到回放游标：一次会话尽量覆盖游标前后的窗口，
 * 单步/播放只改游标，不再为每一根 K 线重建服务端会话。
 *
 * - K 线按 closeTime <= 游标（只显示已收盘）
 * - series point / event 按 t/anchorTime < 游标（游标当根尚未收盘）
 * - object 按 firstVisibleTime / anchorTime < 游标；invalidateTime <= 游标 视为已失效
 */
export function sliceReplayState(
  state: ChartStudySessionState,
  cursor: string,
): ChartStudySessionState {
  const studies: Record<string, ChartStudyInstanceState> = {};
  for (const [instanceId, inst] of Object.entries(state.studies)) {
    const series: ChartStudyInstanceState['series'] = {};
    for (const [seriesId, item] of Object.entries(inst.series)) {
      const points = item.points.filter((point) => point.t < cursor);
      series[seriesId] = points.length === item.points.length ? item : { ...item, points };
    }
    const events = Object.fromEntries(
      Object.entries(inst.events).filter(([, event]) => event.anchorTime < cursor),
    );
    const objects: Record<string, ChartStudyObject> = {};
    for (const [id, obj] of Object.entries(inst.objects)) {
      const start = obj.firstVisibleTime ?? obj.anchorTime;
      if (start != null && start >= cursor) continue;
      if (obj.invalidateTime != null && obj.invalidateTime <= cursor) continue;
      objects[id] = obj;
    }
    const candleColors = Object.fromEntries(
      Object.entries(inst.candleColors).filter(([time]) => time < cursor),
    );
    studies[instanceId] = { ...inst, series, events, objects, candleColors };
  }
  const candles = state.candles.filter((candle) => candle.closeTime <= cursor);
  return {
    ...state,
    asOf: cursor,
    candles,
    studies,
  };
}
