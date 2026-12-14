import type {
  ChartCandleRow,
  ChartPatchFrame,
  ChartPatchOp,
  ChartStudyEvent,
  ChartStudyFillDecl,
  ChartStudyObject,
  ChartStudyObjectVersion,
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
  params: Record<string, number | boolean | string>;
  /** 声明顺序即快照顺序；键为 seriesId。 */
  series: Record<string, ChartStudySeriesState>;
  fills: ChartStudyFillDecl[];
  /** 键为事件 id。 */
  events: Record<string, ChartStudyEvent>;
  /** 键为对象 id：同 id 在历史页/快照里出现即整体替换（生命周期状态以最新为准）。 */
  objects: Record<string, ChartStudyObject>;
  /** 历史回放的对象版本历史；null/缺省表示服务端未提供（实时会话或旧后端）。 */
  objectHistory: ChartStudyObjectVersion[] | null;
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
      objectHistory: st.objectHistory ?? null,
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

/**
 * 会话级「当前状态」对象：只由最新快照/实时侧决定，历史页不得再并入。
 * 例：前日/周/月高低（`prev:*` 与 `lookahead:prev:*`）、溢价/折价/均衡区域（`zone:*`）、
 * 强弱高低（`trailing-*`）。这些对象在每个周期只会保留最新一组；把历史页里旧周期的
 * 同名一组并进来，翻页后图上就会出现多组高低点、位置还被延伸到最新一根。
 */
export function isSessionStateObjectId(id: string): boolean {
  return (
    id.startsWith('prev:') ||
    id.startsWith('lookahead:prev:') ||
    id.startsWith('zone:') ||
    id.startsWith('trailing-')
  );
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
    // 但「当前状态」对象（前日/周/月高低、溢价/折价区、强弱高低）只认最新一组，历史页
    // 里旧周期的那组不再并入，否则翻页后同一类标记会出现两份。
    const objects: Record<string, ChartStudyObject> = { ...(current.objects ?? {}) };
    for (const obj of incoming.objects ?? []) {
      if (!obj || typeof obj.id !== 'string') continue;
      if (obj.status === 'deleted') delete objects[obj.id];
      else if (!isSessionStateObjectId(obj.id) && !(obj.id in objects)) objects[obj.id] = obj;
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
    objectHistory: null,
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

export type ChartEventGroup =
  | 'reversal'
  | 'entry'
  | 'exit'
  | 'structure'
  | 'gap'
  | 'equal'
  | 'orderBlock'
  | 'levelBreak';

export const EVENT_GROUP_LABELS: Record<ChartEventGroup, string> = {
  reversal: '形态 进/出',
  entry: '开仓',
  exit: '平仓',
  structure: '结构',
  orderBlock: '订单块',
  equal: '等高/等低',
  levelBreak: '破前高/低',
  gap: '缺口',
};

/** 面板与计数的固定组顺序：超级趋势的三组在前，SMC 的五组在后。 */
export const EVENT_GROUP_ORDER: ChartEventGroup[] = [
  'reversal',
  'entry',
  'exit',
  'structure',
  'orderBlock',
  'equal',
  'levelBreak',
  'gap',
];

/**
 * 各事件组的默认显隐：SMC 的 5 组柱上箭头事件标记默认隐藏（与 TradingView 干净图面一致，
 * 需要时可在图层面板勾选打开），超级趋势的 3 组（反转/开仓/平仓）保持默认显示。
 */
export const EVENT_GROUP_DEFAULT_VISIBLE: Record<ChartEventGroup, boolean> = {
  reversal: true,
  entry: true,
  exit: true,
  structure: false,
  orderBlock: false,
  equal: false,
  levelBreak: false,
  gap: false,
};

/** 事件组开关的统一取值：显式开关优先，否则用组默认；默认值只有这一处定义。 */
export function eventGroupVisible(
  toggles: Record<string, boolean> | undefined,
  key: string,
  group: ChartEventGroup,
): boolean {
  return toggles?.[key] ?? EVENT_GROUP_DEFAULT_VISIBLE[group] ?? true;
}

export function eventGroup(kind: string): ChartEventGroup | null {
  if (kind === 'reversalUp' || kind === 'reversalDown') return 'reversal';
  if (kind === 'openLong' || kind === 'openShort') return 'entry';
  if (kind === 'closeLong' || kind === 'closeShort') return 'exit';
  // SMC（smc_structure.py）的 16 个事件 kind
  if (kind === 'bosUp' || kind === 'bosDown' || kind === 'chochUp' || kind === 'chochDown') return 'structure';
  if (kind === 'fvgUp' || kind === 'fvgDown') return 'gap';
  if (kind === 'eqhFormed' || kind === 'eqlFormed') return 'equal';
  if (kind === 'obCreated' || kind === 'obMitigated') return 'orderBlock';
  if (
    kind === 'pdhBreak' || kind === 'pdlBreak'
    || kind === 'pwhBreak' || kind === 'pwlBreak'
    || kind === 'pmhBreak' || kind === 'pmlBreak'
  ) {
    return 'levelBreak';
  }
  return null;
}

/**
 * 图层开关的存储键：基于稳定的来源标识（产物 id / 指标 publicId），
 * 与按勾选顺序生成的 instanceId 解耦——刷新或换序后开关仍能对上同一图层。
 */
export function studySourceKey(inst: Pick<ChartStudyInstanceState, 'sourceRef' | 'instanceId'>): string {
  const ref = inst.sourceRef;
  if (ref && ref.kind === 'artifact') return `a:${ref.artifactId}`;
  if (ref && ref.kind === 'indicator') return `i:${ref.publicId}`;
  return inst.instanceId;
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
    const counts = {} as ChartEventGroupCounts;
    for (const g of EVENT_GROUP_ORDER) counts[g] = 0;
    for (const ev of Object.values(inst.events)) {
      const group = eventGroup(ev.kind);
      if (group) counts[group] += 1;
    }
    out[inst.instanceId] = counts;
  }
  return out;
}

// ---- 对象类别（面板开关粒度）：SMC 的 24 种对象 type 按类别合并 ----

/** 对象类别表：key 为类别键，types 列出该类别覆盖的对象 type。 */
export const OBJECT_GROUPS: ReadonlyArray<{ key: string; title: string; types: readonly string[] }> = [
  { key: 'swing',       title: '摆动点线',     types: ['swingHigh', 'swingLow'] },
  { key: 'structure',   title: '突破/反转线',  types: ['bos', 'choch'] },
  { key: 'orderBlock',  title: '订单块',       types: ['orderBlock'] },
  { key: 'fvg',         title: '缺口',         types: ['fvgUp', 'fvgDown'] },
  { key: 'equal',       title: '等高/等低',    types: ['equalHighs', 'equalLows'] },
  { key: 'zone',        title: '溢价/折价',    types: ['premiumZone', 'discountZone', 'equilibrium'] },
  { key: 'prevLevel',   title: '前日/周/月高低', types: ['prevDayHigh', 'prevDayLow', 'prevWeekHigh', 'prevWeekLow', 'prevMonthHigh', 'prevMonthLow'] },
  { key: 'prevLevelPreview', title: '前日/周/月高低（前视）', types: ['prevDayHighPreview', 'prevDayLowPreview', 'prevWeekHighPreview', 'prevWeekLowPreview', 'prevMonthHighPreview', 'prevMonthLowPreview'] },
];

/** 对象 type → 类别键；不在表里的 type 以它自身作为类别键。 */
export function objectGroupOf(type: string): string {
  for (const group of OBJECT_GROUPS) {
    if (group.types.includes(type)) return group.key;
  }
  return type;
}

/** 类别显示名：已知类别用表里的 title；未知类别回退到该类对象的 label，再回退 key。 */
export function objectGroupTitle(key: string, fallbackLabel?: string): string {
  const known = OBJECT_GROUPS.find((g) => g.key === key);
  if (known) return known.title;
  return fallbackLabel || key;
}

export type ChartObjectGroupCounts = Record<string, number>;

/** 每实例、每对象类别的数量（只统计状态里现存的、未被删除的对象）。 */
export function objectGroupCounts(
  state: ChartStudySessionState,
): Record<string, ChartObjectGroupCounts> {
  const out: Record<string, ChartObjectGroupCounts> = {};
  for (const inst of Object.values(state.studies)) {
    const counts: ChartObjectGroupCounts = {};
    for (const obj of Object.values(inst.objects ?? {})) {
      const key = objectGroupOf(obj.type);
      counts[key] = (counts[key] ?? 0) + 1;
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
