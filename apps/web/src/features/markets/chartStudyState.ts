import type {
  ChartCandleRow,
  ChartPatchFrame,
  ChartPatchOp,
  ChartStudyEvent,
  ChartStudyFillDecl,
  ChartStudyObject,
  ChartStudyPoint,
  ChartStudySeriesDecl,
  ChartStudySnapshot,
  ChartStudySourceRef,
} from './chartStudiesApi';

/**
 * 图表会话的纯状态机：快照替换 + patch 归并。
 * 不依赖 DOM / lightweight-charts，可被 node --test 直接加载。
 */

export type ChartStudySessionStatus = 'loading' | 'live' | 'resyncing' | 'error';

export type ChartStudySeriesState = {
  decl: ChartStudySeriesDecl;
  /** 按 t 升序保持。 */
  points: ChartStudyPoint[];
};

export type ChartStudyInstanceState = {
  instanceId: string;
  paneId: string;
  sourceRef: ChartStudySourceRef | null;
  sourceDigest: string | null;
  /** 快照内该 study 的计算状态（ready/warmingUp），区别于会话级 status。 */
  studyStatus: 'ready' | 'warmingUp';
  params: Record<string, number>;
  /** 声明顺序即快照顺序；键为 seriesId。 */
  series: Record<string, ChartStudySeriesState>;
  fills: ChartStudyFillDecl[];
  /** 键为事件 id。 */
  events: Record<string, ChartStudyEvent>;
  /** 键为对象 id：同 id 在历史页/快照里出现即整体替换（生命周期状态以最新为准）。 */
  objects: Record<string, ChartStudyObject>;
  /** 逐 bar 着色（AC-09）：openTime → #RRGGBB。 */
  candleColors: Record<string, string>;
};

export type ChartStudySessionState = {
  sessionId: string;
  epoch: string;
  revision: number;
  streamable: boolean;
  asOf: string | null;
  dataAsOf: string | null;
  /** 按 openTime 升序。 */
  candles: ChartCandleRow[];
  /** 发布窗口之前是否还有可翻的历史（服务端 page.hasMore / 历史页 nextCursor）。 */
  hasMore: boolean;
  /** 键为 instanceId（插入序 = 快照 study 顺序）。 */
  studies: Record<string, ChartStudyInstanceState>;
  status: ChartStudySessionStatus;
};

function cmpIso(a: string, b: string): number {
  // 服务端对外时间统一为整秒 UTC 字符串，字典序即时间序
  if (a < b) return -1;
  if (a > b) return 1;
  return 0;
}

function sortCandles(candles: ChartCandleRow[]): ChartCandleRow[] {
  return [...candles].sort((a, b) => cmpIso(a.openTime, b.openTime));
}

function sortPoints(points: ChartStudyPoint[]): ChartStudyPoint[] {
  return [...points].sort((a, b) => cmpIso(a.t, b.t));
}

/** 用快照整体替换状态。 */
export function applySnapshot(
  _prev: ChartStudySessionState | null,
  snapshot: ChartStudySnapshot,
): ChartStudySessionState {
  const studies: Record<string, ChartStudyInstanceState> = {};
  for (const st of snapshot.studies) {
    const series: Record<string, ChartStudySeriesState> = {};
    for (const s of st.series) {
      series[s.id] = { decl: s, points: sortPoints(s.points) };
    }
    const events: Record<string, ChartStudyEvent> = {};
    for (const ev of st.events) events[ev.id] = ev;
    const objects: Record<string, ChartStudyObject> = {};
    for (const obj of st.objects ?? []) {
      if (obj && typeof obj.id === 'string' && obj.status !== 'deleted') objects[obj.id] = obj;
    }
    studies[st.instanceId] = {
      instanceId: st.instanceId,
      paneId: st.paneId,
      sourceRef: st.sourceRef ?? null,
      sourceDigest: st.sourceDigest ?? null,
      studyStatus: st.status,
      params: st.params ?? {},
      series,
      fills: st.fills ?? [],
      events,
      objects,
      candleColors: { ...(st.candleColors ?? {}) },
    };
  }
  return {
    sessionId: snapshot.sessionId,
    epoch: snapshot.epoch,
    revision: snapshot.revision,
    streamable: snapshot.streamable,
    asOf: snapshot.asOf ?? null,
    dataAsOf: snapshot.dataAsOf ?? null,
    candles: sortCandles(snapshot.candles ?? []),
    hasMore: snapshot.page?.hasMore === true,
    studies,
    status: 'live',
  };
}

/** 覆盖会话级状态（loading/resyncing/error），数据保持不变。 */
export function withStatus(
  state: ChartStudySessionState,
  status: ChartStudySessionStatus,
): ChartStudySessionState {
  return { ...state, status };
}

export type HistoryMergeResult = {
  /** 页与当前会话的 sessionId/epoch 不一致时拒绝合并（调用方应重建会话）。 */
  accepted: boolean;
  /** 实际并入的 bar 数（去重后）。 */
  candlesAdded: number;
  /** 该页之后是否还有更早的历史（nextCursor 非空）。 */
  hasMore: boolean;
  state: ChartStudySessionState;
};

/**
 * 把一页历史并入当前会话状态（纯函数）。
 *
 * 约定（API 文档「历史翻页与释放」）：历史页只补旧数据——已经存在的 bar/点/事件保持实时侧
 * 的值（它们可能已被后续修订覆盖），历史页里同 key 的记录不覆盖现有值。合并后仍按时间升序，
 * revision/asOf/dataAsOf 不变（历史页不代表新版本）。
 */
export function mergeHistoryPage(
  state: ChartStudySessionState,
  page: {
    sessionId: string;
    epoch: string;
    nextCursor: string | null;
    candles: ChartCandleRow[];
    studies: Array<{
      instanceId: string;
      points: Record<string, ChartStudyPoint[]>;
      events: ChartStudyEvent[];
      /** 历史页同样会带回对象（页面窗口内重算的结果），按 id 合并。 */
      objects?: ChartStudyObject[];
    }>;
  },
): HistoryMergeResult {
  if (page.sessionId !== state.sessionId || page.epoch !== state.epoch) {
    return { accepted: false, candlesAdded: 0, hasMore: false, state };
  }
  const existingTimes = new Set(state.candles.map((c) => c.openTime));
  const olderCandles = page.candles.filter((c) => !existingTimes.has(c.openTime));
  const candles = olderCandles.length === 0
    ? state.candles
    : sortCandles([...olderCandles, ...state.candles]);

  const studies: Record<string, ChartStudyInstanceState> = { ...state.studies };
  for (const incoming of page.studies) {
    const current = studies[incoming.instanceId];
    if (!current) {
      // 只补已有实例：历史页不引入新 study（会话的两个视图必须同源）
      continue;
    }
    const series: Record<string, ChartStudySeriesState> = { ...current.series };
    for (const [seriesId, points] of Object.entries(incoming.points ?? {})) {
      const decl = series[seriesId];
      if (!decl) continue;
      const known = new Set(decl.points.map((p) => p.t));
      const fresh = points.filter((p) => !known.has(p.t));
      if (fresh.length === 0) continue;
      series[seriesId] = { decl: decl.decl, points: sortPoints([...fresh, ...decl.points]) };
    }
    const events: Record<string, ChartStudyEvent> = { ...current.events };
    for (const ev of incoming.events ?? []) {
      if (!(ev.id in events)) events[ev.id] = ev;
    }
    // 对象：实时侧同 id 更新更新（较新状态优先），历史页补入实时快照里没有的对象；
    // 历史页把对象标成 deleted 时同样移除（历史更正的一致性）。
    const objects: Record<string, ChartStudyObject> = { ...(current.objects ?? {}) };
    for (const obj of incoming.objects ?? []) {
      if (!obj || typeof obj.id !== 'string') continue;
      if (obj.status === 'deleted') delete objects[obj.id];
      else if (!(obj.id in objects)) objects[obj.id] = obj;
    }
    studies[incoming.instanceId] = { ...current, series, events, objects };
  }
  return {
    accepted: true,
    candlesAdded: olderCandles.length,
    hasMore: page.nextCursor != null && page.nextCursor !== '',
    state: {
      ...state,
      candles,
      studies,
      hasMore: page.nextCursor != null && page.nextCursor !== '',
    },
  };
}

function emptyInstance(instanceId: string): ChartStudyInstanceState {
  return {
    instanceId,
    paneId: 'main',
    sourceRef: null,
    sourceDigest: null,
    studyStatus: 'ready',
    params: {},
    series: {},
    fills: [],
    events: {},
    objects: {},
    candleColors: {},
  };
}

function ensureInstance(
  studies: Record<string, ChartStudyInstanceState>,
  instanceId: string,
): ChartStudyInstanceState {
  const existing = studies[instanceId];
  if (existing) return existing;
  const created = emptyInstance(instanceId);
  studies[instanceId] = created;
  return created;
}

function upsertCandle(candles: ChartCandleRow[], row: ChartCandleRow): ChartCandleRow[] {
  const idx = candles.findIndex((c) => c.openTime === row.openTime);
  if (idx >= 0) {
    const next = candles.slice();
    next[idx] = row;
    return next;
  }
  const next = [...candles, row];
  return sortCandles(next);
}

function deleteCandle(candles: ChartCandleRow[], openTime: string): ChartCandleRow[] {
  return candles.filter((c) => c.openTime !== openTime);
}

function upsertPoint(series: ChartStudySeriesState, row: ChartStudyPoint): ChartStudySeriesState {
  const idx = series.points.findIndex((p) => p.t === row.t);
  let points: ChartStudyPoint[];
  if (idx >= 0) {
    points = series.points.slice();
    points[idx] = row;
  } else {
    points = sortPoints([...series.points, row]);
  }
  return { ...series, points };
}

function deletePoint(series: ChartStudySeriesState, t: string): ChartStudySeriesState {
  return { ...series, points: series.points.filter((p) => p.t !== t) };
}

function applyOp(studies: Record<string, ChartStudyInstanceState>, op: ChartPatchOp): void {
  switch (op.op) {
    case 'candle.upsert':
    case 'candle.delete':
      return; // candles 在 applyPatch 外层处理
    case 'series.point.upsert': {
      const inst = ensureInstance(studies, op.instanceId);
      const series = inst.series[op.seriesId] ?? {
        decl: { id: op.seriesId, kind: 'line' as const, visible: true, gapPolicy: 'segments' },
        points: [],
      };
      inst.series[op.seriesId] = upsertPoint(series, op.row);
      return;
    }
    case 'series.point.delete': {
      const inst = ensureInstance(studies, op.instanceId);
      const series = inst.series[op.seriesId];
      if (series) inst.series[op.seriesId] = deletePoint(series, op.t);
      return;
    }
    case 'event.upsert': {
      const inst = ensureInstance(studies, op.instanceId);
      inst.events[op.row.id] = op.row;
      return;
    }
    case 'event.delete': {
      const inst = ensureInstance(studies, op.instanceId);
      delete inst.events[op.id];
      return;
    }
    case 'object.upsert': {
      // 对象层（AC-08）实时增量：按 id 整体替换，status=deleted 即移除
      const inst = ensureInstance(studies, op.instanceId);
      if (op.row.status === 'deleted') delete inst.objects[op.row.id];
      else inst.objects[op.row.id] = op.row;
      return;
    }
    case 'object.delete': {
      const inst = ensureInstance(studies, op.instanceId);
      delete inst.objects[op.id];
      return;
    }
    case 'study.status': {
      const inst = ensureInstance(studies, op.instanceId);
      inst.studyStatus = op.status;
      return;
    }
    default:
      return; // object.* 等本轮未实现的 op 静默忽略
  }
}

export type PatchOutcome = 'applied' | 'ignored';

/**
 * 应用一个 chart.patch。忽略以下帧：外都会话 / 外部 epoch / revision <= 已应用。
 * 帧内 op 按序原位归并；K 线按 openTime、点按 (instanceId,seriesId,t)、事件按 (instanceId,id)、
 * study 状态按 (instanceId, status) 整体替换。
 */
export function applyPatch(
  state: ChartStudySessionState | null,
  frame: ChartPatchFrame,
): { state: ChartStudySessionState | null; outcome: PatchOutcome } {
  if (!state) return { state, outcome: 'ignored' };
  if (frame.sessionId !== state.sessionId || frame.epoch !== state.epoch) {
    return { state, outcome: 'ignored' };
  }
  if (!Number.isFinite(frame.revision) || frame.revision <= state.revision) {
    return { state, outcome: 'ignored' };
  }
  let candles = state.candles;
  const studies: Record<string, ChartStudyInstanceState> = { ...state.studies };
  for (const op of frame.ops ?? []) {
    if (op.op === 'candle.upsert') {
      candles = upsertCandle(candles, op.row);
    } else if (op.op === 'candle.delete') {
      candles = deleteCandle(candles, op.openTime);
    } else {
      applyOp(studies, op);
    }
  }
  const next: ChartStudySessionState = {
    ...state,
    revision: frame.revision,
    asOf: frame.asOf ?? state.asOf,
    candles,
    studies,
    status: 'live',
  };
  return { state: next, outcome: 'applied' };
}

/**
 * 补发缺口判定：帧超前于已应用版本但 baseRevision 不是当前版本 → 需要快照重同步。
 * （revision <= 已应用 的帧不算缺口——它们本就该被忽略。）
 */
export function isGap(frame: ChartPatchFrame, state: ChartStudySessionState | null): boolean {
  if (!state) return false;
  if (frame.sessionId !== state.sessionId || frame.epoch !== state.epoch) return false;
  if (!Number.isFinite(frame.revision) || frame.revision <= state.revision) return false;
  return frame.baseRevision !== state.revision;
}

export type ChartEventGroup = 'reversal' | 'entry' | 'exit';

export const EVENT_GROUP_LABELS: Record<ChartEventGroup, string> = {
  reversal: '形态 进/出',
  entry: '开仓',
  exit: '平仓',
};

export function eventGroup(kind: string): ChartEventGroup | null {
  if (kind === 'reversalUp' || kind === 'reversalDown') return 'reversal';
  if (kind === 'openLong' || kind === 'openShort') return 'entry';
  if (kind === 'closeLong' || kind === 'closeShort') return 'exit';
  return null;
}

/** 事件按 (order, id) 排列（同根同序号时 id 兜底，保证稳定）。 */
export function sortEvents(events: ChartStudyEvent[]): ChartStudyEvent[] {
  return [...events].sort((a, b) => {
    if (a.order !== b.order) return a.order - b.order;
    return cmpIso(a.id, b.id);
  });
}

/** 某实例锚定在指定 bar 的事件（按 order, id）。 */
export function eventsAt(
  state: ChartStudySessionState,
  instanceId: string,
  openTime: string,
): ChartStudyEvent[] {
  const inst = state.studies[instanceId];
  if (!inst) return [];
  return sortEvents(Object.values(inst.events).filter((ev) => ev.anchorTime === openTime));
}

export type ChartEventGroupCounts = Record<ChartEventGroup, number>;

/** 每实例、每事件组的实时计数。 */
export function eventCounts(
  state: ChartStudySessionState,
): Record<string, ChartEventGroupCounts> {
  const out: Record<string, ChartEventGroupCounts> = {};
  for (const inst of Object.values(state.studies)) {
    const counts: ChartEventGroupCounts = { reversal: 0, entry: 0, exit: 0 };
    for (const ev of Object.values(inst.events)) {
      const group = eventGroup(ev.kind);
      if (group) counts[group] += 1;
    }
    out[inst.instanceId] = counts;
  }
  return out;
}

/** 一个 patch 里的 candle.upsert 行（供页面并回自己的 K 线缓存）。 */
export function sessionCandleUpserts(frame: ChartPatchFrame): ChartCandleRow[] {
  const rows: ChartCandleRow[] = [];
  for (const op of frame.ops ?? []) {
    if (op.op === 'candle.upsert') rows.push(op.row);
  }
  return rows;
}
