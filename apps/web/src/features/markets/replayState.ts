import type {
  ChartStudyInstanceState,
  ChartStudySessionState,
} from './chartStudyState';
import type {
  ChartStudyEvent,
  ChartStudyObject,
  ChartStudyObjectVersion,
} from './chartStudiesApi';

/**
 * 事件/对象真正“能被知道”的时间。
 *
 * - 事件：以确认时间（无确认时用观察时间）为准。anchorTime 只是事件对应 bar 的
 *   openTime，不能用来判断回放中是否已经发生。
 * - 对象：优先用版本历史里的 `at`；没有历史时退回 firstSeenAt / firstVisibleTime /
 *   anchorTime。anchorTime 是几何起点，可能远早于对象真正被识别的时间。
 */
function eventKnownAt(event: ChartStudyEvent): string {
  return event.confirmedAt ?? event.observedAt ?? event.anchorTime;
}

function objectKnownAt(obj: ChartStudyObject): string | null {
  return obj.firstSeenAt ?? obj.firstVisibleTime ?? obj.anchorTime ?? null;
}

/** 服务端时间可能带/不带毫秒（`...00Z` vs `...00.000Z`），必须按时间值比较。 */
function timeMs(value: string | null | undefined): number | null {
  if (!value) return null;
  const ms = Date.parse(value);
  return Number.isFinite(ms) ? ms : null;
}

/** 版本条目去掉 `at` 后就是渲染层使用的对象。 */
function objectFromVersion(version: ChartStudyObjectVersion): ChartStudyObject {
  const copy: Record<string, unknown> = { ...version };
  delete copy.at;
  return copy as ChartStudyObject;
}

/**
 * 用对象版本历史还原游标时的对象集合。版本在所属 bar 收盘后可用，因此
 * `at < cursor` 才算已知；deleted 墓碑之后的版本为空。
 */
function objectsAtCursor(
  inst: ChartStudyInstanceState,
  cursorMs: number,
): Record<string, ChartStudyObject> {
  if (inst.objectHistory != null) {
    const latest: Record<string, ChartStudyObject | null> = {};
    for (const version of inst.objectHistory) {
      const at = timeMs(version.at);
      if (at == null || at >= cursorMs) continue;
      latest[version.id] = version.status === 'deleted' ? null : objectFromVersion(version);
    }
    const objects: Record<string, ChartStudyObject> = {};
    for (const [id, obj] of Object.entries(latest)) {
      if (obj) objects[id] = obj;
    }
    return objects;
  }

  // 旧后端没有版本历史：尽量用首次产出时间挡住未来对象；几何仍可能来自会话终点。
  const objects: Record<string, ChartStudyObject> = {};
  for (const [id, obj] of Object.entries(inst.objects)) {
    if (obj.status === 'deleted') continue;
    const knownAt = timeMs(objectKnownAt(obj));
    if (knownAt != null && knownAt >= cursorMs) continue;
    objects[id] = obj;
  }
  return objects;
}

/**
 * 把服务端历史会话裁剪到回放游标：一次会话尽量覆盖游标前后的窗口，
 * 单步/播放只改游标，不再为每一根 K 线重建服务端会话。
 *
 * - K 线按 closeTime <= 游标（只显示已收盘）
 * - series point 按 t < 游标（游标当根尚未收盘）
 * - event 按 confirmedAt/observedAt <= 游标
 * - object 用版本历史还原“游标当时”的几何，避免把会话终点的溢价区/结构线/
 *   前日高低回填到过去；没有历史时退回 firstSeenAt 过滤。
 */
export function sliceReplayState(
  state: ChartStudySessionState,
  cursor: string,
): ChartStudySessionState {
  const cursorMs = timeMs(cursor);
  if (cursorMs == null) return { ...state, asOf: cursor };
  const studies: Record<string, ChartStudyInstanceState> = {};
  for (const [instanceId, inst] of Object.entries(state.studies)) {
    const series: ChartStudyInstanceState['series'] = {};
    for (const [seriesId, item] of Object.entries(inst.series)) {
      const points = item.points.filter((point) => {
        const t = timeMs(point.t);
        return t == null || t < cursorMs;
      });
      series[seriesId] = points.length === item.points.length ? item : { ...item, points };
    }
    const events = Object.fromEntries(
      Object.entries(inst.events).filter(([, event]) => {
        const knownAt = timeMs(eventKnownAt(event));
        return knownAt == null || knownAt <= cursorMs;
      }),
    );
    const objects = objectsAtCursor(inst, cursorMs);
    const candleColors = Object.fromEntries(
      Object.entries(inst.candleColors).filter(([time]) => {
        const t = timeMs(time);
        return t == null || t < cursorMs;
      }),
    );
    studies[instanceId] = { ...inst, series, events, objects, candleColors };
  }
  const candles = state.candles.filter((candle) => {
    const closeMs = timeMs(candle.closeTime);
    return closeMs == null || closeMs <= cursorMs;
  });
  return {
    ...state,
    asOf: cursor,
    candles,
    studies,
  };
}
