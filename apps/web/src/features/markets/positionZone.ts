import { eventGroup } from './chartStudyState.ts';
import type { ChartStudyEvent, ChartStudyObject } from './chartStudiesApi';

/**
 * 「策略仓位」区（需求 §15.2 P0）的纯函数模型：
 * 信号方向推导、入场/止损/止盈 → 图形区域与标签文案、价格 → 像素几何。
 * 只允许 `import type` 引用 lightweight-charts 之外的数据类型，运行时不依赖
 * 任何 DOM / 图表库——单元测试（node --experimental-strip-types）直接加载本模块。
 * 坐标函数一律参数注入（zoneGeometry），P1/P2 的自动刷新与拖拽在这套模型上扩展。
 */

export type ZoneDirection = 'LONG' | 'SHORT';

/** 可拖动的水平线字段。 */
export type ZoneDragField = 'entry' | 'stop' | 'target';

/** 仓位周期档（与 features/position/types.ts 的 Period 同名同值）。 */
export type ZonePeriod = 'SCALP' | 'INTRADAY' | 'SWING' | 'POSITION';

/** 图上「策略仓位」区的绘制模型（CandleChart 的 positionZone prop 携带）。 */
export type PositionZoneModel = {
  direction: ZoneDirection;
  entry: number;
  stop: number;
  target: number;
  /** 止损区（入场 → 止损）：top ≥ bottom。 */
  stopZone: { top: number; bottom: number };
  /** 止盈区（入场 → 止盈）：top ≥ bottom。 */
  targetZone: { top: number; bottom: number };
  /** 画布上的止损标签：`止损 -x.x%（-y.yy USDT）`（无金额时只有百分比）。 */
  stopLabel: string;
  /** 画布上的止盈标签：`止盈 +x.x%（+y.yy USDT）`。 */
  targetLabel: string;
  /** 区域右侧的 R:R 标签：`R:R 2.40`。 */
  rrLabel: string;
};

/** CandleChart 的 positionZone prop：模型 + 绘制参数（P1 样式覆盖从 colors 注入）。 */
export type PositionZoneOverlay = {
  model: PositionZoneModel;
  /** 信号锚点 K 线时间（秒）；null/缺省 → 从最后一根 K 线起画。 */
  anchorSec?: number | null;
  /** 主题色注入；缺省用图表主题的 up / down 与中性文字色。 */
  colors?: { up?: string; down?: string; entry?: string };
  /** P2 只读叠加层标记：弱化样式、不可拖、无金额（其它策略的本地推导区）。 */
  ghost?: boolean;
  /** 叠加层左上标签（「策略显示名 · 做多 / 做空」）；ghost 层用。 */
  label?: string;
  /** 其它策略的只读叠加层（顶层携带，最多 8 个；ghost 层不再嵌套）。 */
  overlays?: ReadonlyArray<PositionZoneOverlay>;
};

// ---- 方向推导 ----

/**
 * 事件 kind → 交易方向：只认「明确的开仓信号」（openLong / openShort，
 * 即 chartStudyState.eventGroup 分组里的 entry 组）。reversalUp/Down 属于
 * 「形态 进/出」组，不一定是开仓，返回 null 交给调用方回退。
 */
export function signalDirection(kind: string): ZoneDirection | null {
  if (eventGroup(kind) !== 'entry') return null;
  return kind === 'openShort' ? 'SHORT' : 'LONG';
}

// ---- 模型构建 ----

export type BuildPositionZoneInput = {
  direction: ZoneDirection;
  entry: number;
  stop: number;
  target: number;
  /** calculatePosition 的 computed.expectedLoss（账户货币）；缺省 → 标签只到百分比。 */
  expectedLoss?: number | null;
  /** calculatePosition 的 computed.expectedProfit。 */
  expectedProfit?: number | null;
  /** 已算好的 R:R；缺省 → 本地按 |止盈−入场| / |入场−止损| 计算。 */
  rr?: number | null;
  /** 账户币种（金额后缀，如 USDT / CNY）；缺省 → 不带金额也就不带后缀。 */
  currency?: string | null;
  /** 标签前缀（跟随界面语言）；缺省中文。 */
  prefixes?: { stop?: string; target?: string };
};

/**
 * 价格 → 「策略仓位」区域模型。价格顺序非法（LONG 要求 stop < entry < target，
 * SHORT 相反）或出现非正/非有限值时返回 null，调用方不得画区。
 */
export function buildPositionZone(input: BuildPositionZoneInput): PositionZoneModel | null {
  const { direction, entry, stop, target } = input;
  if (![entry, stop, target].every((v) => Number.isFinite(v) && v > 0)) return null;
  const ordered =
    direction === 'LONG' ? stop < entry && entry < target : target < entry && entry < stop;
  if (!ordered) return null;
  const stopZone =
    direction === 'LONG' ? { top: entry, bottom: stop } : { top: stop, bottom: entry };
  const targetZone =
    direction === 'LONG' ? { top: target, bottom: entry } : { top: entry, bottom: target };
  const rr = input.rr != null && Number.isFinite(input.rr) && input.rr > 0
    ? input.rr
    : localRr(entry, stop, target);
  return {
    direction,
    entry,
    stop,
    target,
    stopZone,
    targetZone,
    stopLabel: formatZoneLabel('stop', entry, stop, {
      amount: input.expectedLoss ?? null,
      currency: input.currency ?? null,
      prefix: input.prefixes?.stop,
    }),
    targetLabel: formatZoneLabel('target', entry, target, {
      amount: input.expectedProfit ?? null,
      currency: input.currency ?? null,
      prefix: input.prefixes?.target,
    }),
    rrLabel: formatRrLabel(rr),
  };
}

/** 本地 R:R：|止盈−入场| / |入场−止损|；无法计算（入场=止损等）返回 null。 */
export function localRr(entry: number, stop: number, target: number): number | null {
  const denom = Math.abs(entry - stop);
  if (!Number.isFinite(denom) || denom <= 0 || !Number.isFinite(target)) return null;
  const rr = Math.abs(target - entry) / denom;
  return Number.isFinite(rr) && rr > 0 ? rr : null;
}

// ---- 标签文案 ----

export type ZoneLabelOptions = {
  /** 预估盈亏金额（账户货币）；null → 标签省略金额段。 */
  amount?: number | null;
  currency?: string | null;
  prefix?: string;
};

/**
 * 区域标签：止损 `-x.x%（-y.yy USDT）`、止盈 `+x.x%（+y.yy USDT）`——
 * 百分比 1 位小数、金额 2 位小数，括号为全角；止损恒为负号、止盈恒为正号
 * （SHORT 的止损在入场上方，同样按亏损幅度显示负百分比）。
 */
export function formatZoneLabel(
  kind: 'stop' | 'target',
  entry: number,
  exit: number,
  opts: ZoneLabelOptions = {},
): string {
  const prefix = opts.prefix ?? (kind === 'stop' ? '止损' : '止盈');
  const sign = kind === 'stop' ? '-' : '+';
  const pct = Math.abs(exit - entry) / entry * 100;
  let label = `${prefix} ${sign}${pct.toFixed(1)}%`;
  const amount = opts.amount;
  if (amount != null && Number.isFinite(amount)) {
    const currency = opts.currency ? ` ${opts.currency}` : '';
    label += `（${sign}${Math.abs(amount).toFixed(2)}${currency}）`;
  }
  return label;
}

/** R:R 标签：`R:R 2.40`；rr 不可用时显示 `R:R -`。 */
export function formatRrLabel(rr: number | null): string {
  return rr != null && Number.isFinite(rr) && rr > 0 ? `R:R ${rr.toFixed(2)}` : 'R:R -';
}

// ---- 周期档（镜像后端 Period） ----

/**
 * 周期档的最小 R:R。镜像
 * tradepulse-bootstrap/src/main/java/com/tradepulse/position/domain/Period.java
 * 的 minRewardRisk（SCALP 2.5 / INTRADAY 2.0 / SWING 1.5 / POSITION 1.5），
 * 后端调整时同步此处。
 */
const PERIOD_MIN_RR: Record<ZonePeriod, number> = {
  SCALP: 2.5,
  INTRADAY: 2.0,
  SWING: 1.5,
  POSITION: 1.5,
};

export function periodMinRr(period: ZonePeriod): number {
  return PERIOD_MIN_RR[period];
}

/** 图表周期 → 周期档默认值（面板里可改）。 */
export function periodForInterval(interval: string): ZonePeriod {
  switch (interval) {
    case '1m':
    case '5m':
    case '15m':
      return 'SCALP';
    case '30m':
    case '1h':
      return 'INTRADAY';
    case '4h':
    case '1d':
      return 'SWING';
    default:
      return 'POSITION';
  }
}

/** 按「最小 R:R」从入场/止损推默认止盈：LONG 向上、SHORT 向下。 */
export function defaultTarget(
  direction: ZoneDirection,
  entry: number,
  stop: number,
  minRr: number,
): number {
  const risk = Math.abs(entry - stop);
  return direction === 'LONG' ? entry + risk * minRr : entry - risk * minRr;
}

// ---- K 线派生 ----

export type ZoneSeedCandle = {
  openTime: string;
  high: string;
  low: string;
  close: string;
};

/**
 * ATR(period)：最近 period 根的 TR 简单平均（K 线按 openTime 升序）。
 * 数据不足或含非有限值返回 null。
 */
export function atrFromCandles(
  candles: ReadonlyArray<ZoneSeedCandle>,
  period = 14,
): number | null {
  if (candles.length < period + 1) return null;
  let sum = 0;
  for (let i = candles.length - period; i < candles.length; i++) {
    const cur = candles[i];
    const prev = candles[i - 1];
    const high = Number(cur.high);
    const low = Number(cur.low);
    const prevClose = Number(prev.close);
    if (!Number.isFinite(high) || !Number.isFinite(low) || !Number.isFinite(prevClose)) return null;
    sum += Math.max(high - low, Math.abs(high - prevClose), Math.abs(low - prevClose));
  }
  const atr = sum / period;
  return Number.isFinite(atr) && atr > 0 ? atr : null;
}

/** 由「策略仓位」推导出的面板默认值（方向 / 入场 / 止损 / 止盈 / 信号锚点）。 */
export type PositionZoneSeed = {
  direction: ZoneDirection;
  entry: number;
  stop: number;
  target: number;
  /** 最近一条入场信号的锚点时间；无信号 → null（入场取最新收盘）。 */
  anchorTime: string | null;
  /** 最近一条入场信号的事件 id（自动刷新判「新信号」用）；无信号 → null。 */
  signalId: string | null;
  /** 该信号所属策略的显示名（保存计划 note 用）；无信号或拿不到名字 → null。 */
  signalName: string | null;
  /** 来源研究实例 id（P2 多策略叠加用）；默认 seed（无信号回退）→ null。 */
  studyId?: string | null;
};

/** useChartStudies 会话里单个 study 参与推导所需的最小形状。 */
export type ZoneSeedStudy = {
  events?: Record<string, ChartStudyEvent>;
  objects?: Record<string, ChartStudyObject>;
  /** 该 study 来源策略的显示名（页面用 studyNames 填入）。 */
  name?: string | null;
};

/**
 * 新信号到达的处理决策（P1 自动刷新，纯函数）：
 * - 没有信号、或该信号已应用过、或用户关掉自动跟随 → `none`；
 * - 自动跟随开启但用户手改过方向/价格/账户等 → `mark-stale`（面板出提示条，点了才更新）；
 * - 自动跟随开启且未手改 → `regenerate`（自动重推导并生成区域）。
 */
export function resolveAutoRefresh(args: {
  autoFollow: boolean;
  dirty: boolean;
  latestSignalId: string | null;
  appliedSignalId: string | null;
}): 'regenerate' | 'mark-stale' | 'none' {
  const { autoFollow, dirty, latestSignalId, appliedSignalId } = args;
  if (!autoFollow || latestSignalId == null || latestSignalId === appliedSignalId) return 'none';
  return dirty ? 'mark-stale' : 'regenerate';
}

// ---- P2 拖拽调整 ----

/**
 * 拖拽命中：指针纵坐标距线 ≤ tolerance（CSS px）才算命中，多条重叠取最近的一条；
 * 没有命中（含空列表 / tolerance 外）返回 null。
 */
export function pickZoneLine(
  lines: ReadonlyArray<{ field: ZoneDragField; y: number }>,
  pointerY: number,
  tolerance = 6,
): ZoneDragField | null {
  let best: { field: ZoneDragField; dy: number } | null = null;
  for (const line of lines) {
    if (!Number.isFinite(line.y)) continue;
    const dy = Math.abs(line.y - pointerY);
    if (dy <= tolerance && (best == null || dy < best.dy)) best = { field: line.field, dy };
  }
  return best?.field ?? null;
}

/**
 * 拖拽价格夹取（纯函数）：拖动某条线后必须仍满足 LONG `stop < entry < target`、
 * SHORT 相反；止损只能停在入场的亏损一侧、止盈在盈利一侧、入场夹在止损与止盈之间；
 * 价格必须为正。夹到边界时与相邻值保留一个最小步长（价格的 1e-6，避免相等导致
 * buildPositionZone 返回 null）；结果用 10 位有效数字去浮点尾差（与表单串一致）。
 * 非有限 / 非正输入返回该字段原值（不产生非法拖动）。
 */
export function clampDragPrice(
  field: ZoneDragField,
  direction: ZoneDirection,
  entry: number,
  stop: number,
  target: number,
  rawPrice: number,
): number {
  const current = field === 'entry' ? entry : field === 'stop' ? stop : target;
  const trim = (p: number): number => Number(p.toPrecision(10));
  if (!Number.isFinite(rawPrice) || rawPrice <= 0) return trim(current);
  const eps = Math.max(Math.abs(entry) * 1e-6, 1e-12);
  const long = direction === 'LONG';
  let low: number;
  let high: number;
  if (field === 'entry') {
    // 入场夹在止损与止盈之间（SHORT 时止盈在下、止损在上）
    low = long ? stop : target;
    high = long ? target : stop;
  } else if (field === 'stop') {
    // 止损只能在亏损一侧：LONG 在入场下方、SHORT 在入场上方
    low = 0;
    high = long ? entry : Number.POSITIVE_INFINITY;
    if (!long) low = entry;
  } else {
    // 止盈只能在盈利一侧：LONG 在入场上方、SHORT 在入场下方
    low = long ? entry : Number.NEGATIVE_INFINITY;
    if (!long) high = entry;
    else high = Number.POSITIVE_INFINITY;
  }
  const lowBound = low + eps;
  const highBound = high - eps;
  if (!(lowBound < highBound) || lowBound <= 0) return trim(current);
  const clamped = Math.min(Math.max(rawPrice, lowBound), highBound);
  return trim(clamped);
}

/**
 * 从图表会话 + K 线推导面板默认值：
 * - 每个有开仓事件（openLong/openShort）的 study 实例各推导一个 seed（P2 多策略叠加）；
 *   方向与锚点取该实例最近的开仓事件；入场 = 锚点 K 线收盘，对不上则最新收盘；
 * - 止损：优先该实例自己的同向未失效订单块（LONG 取块底、SHORT 取块顶），
 *   其次任意实例的同向订单块，再按 ATR(14) 回退，最后按入场 ±2%；
 * - 止盈 = 入场 ∓ 止损距离 × 当前周期的最小 R:R；
 * - 没有任何 study 有开仓事件时返回恰好一个默认 seed（LONG、最新收盘、无锚点、
 *   无 signalId、studyId null），保证手动生成照常可用；
 * - 结果按信号时间（anchorTime）升序排列，最后一个即「最新信号」。
 * 无 K 线时返回 []。
 */
export function derivePositionZoneSeeds(args: {
  studies?: Record<string, ZoneSeedStudy> | null;
  candles?: ReadonlyArray<ZoneSeedCandle> | null;
  interval: string;
}): PositionZoneSeed[] {
  const candles = [...(args.candles ?? [])].sort((a, b) =>
    a.openTime < b.openTime ? -1 : a.openTime > b.openTime ? 1 : 0,
  );
  if (candles.length === 0) return [];
  const lastCandle = candles[candles.length - 1];
  const lastClose = Number(lastCandle.close);
  if (!Number.isFinite(lastClose) || lastClose <= 0) return [];

  // 每个实例的最近一条入场信号（锚点时间取大者，同根按 (order, id)）
  type EntrySignal = {
    studyId: string;
    direction: ZoneDirection;
    anchorTime: string;
    order: number;
    id: string;
    name: string | null;
  };
  const signals: EntrySignal[] = [];
  for (const [studyId, study] of Object.entries(args.studies ?? {})) {
    let latest: Omit<EntrySignal, 'studyId'> | null = null;
    for (const ev of Object.values(study.events ?? {})) {
      const direction = signalDirection(ev.kind);
      if (!direction) continue;
      if (
        !latest ||
        ev.anchorTime > latest.anchorTime ||
        (ev.anchorTime === latest.anchorTime &&
          (ev.order > latest.order || (ev.order === latest.order && ev.id > latest.id)))
      ) {
        latest = { direction, anchorTime: ev.anchorTime, order: ev.order, id: ev.id, name: study.name ?? null };
      }
    }
    if (latest) signals.push({ studyId, ...latest });
  }

  // 全部实例无开仓事件 → 恰好一个默认 seed（现行为：LONG、最新收盘、无锚点；
  // 止损仍可来自任何实例的订单块——无信号的 SMC 指标同样产出订单块对象）
  if (signals.length === 0) {
    const blocks: ChartStudyObject[] = [];
    for (const study of Object.values(args.studies ?? {})) {
      for (const obj of Object.values(study.objects ?? {})) {
        if (obj.type !== 'orderBlock' || obj.status === 'deleted' || obj.status === 'invalidated') continue;
        if (!('top' in (obj.price ?? {}))) continue;
        blocks.push(obj);
      }
    }
    const stop = deriveStopForEntry('LONG', lastClose, blocks, candles);
    return [
      {
        direction: 'LONG',
        entry: lastClose,
        stop,
        target: defaultTarget('LONG', lastClose, stop, periodMinRr(periodForInterval(args.interval))),
        anchorTime: null,
        signalId: null,
        signalName: null,
        studyId: null,
      },
    ];
  }

  // 止损候选：同向且未失效的订单块，实例自己的优先，其次任意实例；块新者优先
  const blockCandidates = (studies: Record<string, ZoneSeedStudy>, wantBullish: boolean, ownStudyId: string): ChartStudyObject[] => {
    const own: ChartStudyObject[] = [];
    const others: ChartStudyObject[] = [];
    for (const [studyId, study] of Object.entries(studies)) {
      for (const obj of Object.values(study.objects ?? {})) {
        if (obj.type !== 'orderBlock' || obj.status === 'deleted' || obj.status === 'invalidated') continue;
        if (!('top' in (obj.price ?? {}))) continue;
        if ((obj.direction === 'bullish') !== wantBullish) continue;
        (studyId === ownStudyId ? own : others).push(obj);
      }
    }
    const byNewest = (a: ChartStudyObject, b: ChartStudyObject) =>
      (a.anchorTime ?? '') < (b.anchorTime ?? '') ? 1 : -1;
    return [...own.sort(byNewest), ...others.sort(byNewest)];
  };

  const seeds: Array<PositionZoneSeed | null> = signals.map((signal) => {
    const anchorCandle = candles.find((c) => c.openTime === signal.anchorTime) ?? null;
    const entry = Number((anchorCandle ?? lastCandle).close);
    if (!Number.isFinite(entry) || entry <= 0) return null;
    const wantBullish = signal.direction === 'LONG';
    let stop = Number.NaN;
    for (const block of blockCandidates(args.studies ?? {}, wantBullish, signal.studyId)) {
      const price = block.price as { top: number; bottom: number };
      const candidate = wantBullish ? Number(price.bottom) : Number(price.top);
      if (!Number.isFinite(candidate) || candidate <= 0) continue;
      // 订单块必须在止损一侧：LONG 块底 < 入场，SHORT 块顶 > 入场
      if (wantBullish ? candidate < entry : candidate > entry) {
        stop = candidate;
        break;
      }
    }
    if (!Number.isFinite(stop)) {
      const atr = atrFromCandles(candles);
      stop = atr != null
        ? wantBullish ? entry - atr : entry + atr
        : wantBullish ? entry * 0.98 : entry * 1.02;
    }
    return {
      direction: signal.direction,
      entry,
      stop,
      target: defaultTarget(signal.direction, entry, stop, periodMinRr(periodForInterval(args.interval))),
      anchorTime: signal.anchorTime,
      signalId: signal.id,
      signalName: signal.name,
      studyId: signal.studyId,
    };
  });
  const valid: PositionZoneSeed[] = [];
  for (const seed of seeds) if (seed != null) valid.push(seed);
  // 按信号时间升序（早 → 晚），最后一个 = 最新信号
  return valid.sort((a, b) => ((a.anchorTime ?? '') < (b.anchorTime ?? '') ? -1 : 1));
}

/**
 * 单 seed 薄封装：取 derivePositionZoneSeeds 里最新的一个（P0/P1 行为不变）。
 */
export function derivePositionZoneSeed(args: {
  studies?: Record<string, ZoneSeedStudy> | null;
  candles?: ReadonlyArray<ZoneSeedCandle> | null;
  interval: string;
}): PositionZoneSeed | null {
  const seeds = derivePositionZoneSeeds(args);
  return seeds.length > 0 ? seeds[seeds.length - 1] : null;
}

/** 单实例止损兜底链（订单块 → ATR(14) → ±2%）的取值；供默认 seed 使用。 */
function deriveStopForEntry(
  direction: ZoneDirection,
  entry: number,
  blocks: ChartStudyObject[],
  candles: ReadonlyArray<ZoneSeedCandle>,
): number {
  const wantBullish = direction === 'LONG';
  for (const block of blocks) {
    if ((block.direction === 'bullish') !== wantBullish) continue;
    if (!('top' in (block.price ?? {}))) continue;
    const price = block.price as { top: number; bottom: number };
    const candidate = wantBullish ? Number(price.bottom) : Number(price.top);
    if (!Number.isFinite(candidate) || candidate <= 0) continue;
    if (wantBullish ? candidate < entry : candidate > entry) return candidate;
  }
  const atr = atrFromCandles(candles);
  if (atr != null) return wantBullish ? entry - atr : entry + atr;
  return wantBullish ? entry * 0.98 : entry * 1.02;
}

// ---- 像素几何 ----

export type ZoneRectPx = { x: number; y: number; width: number; height: number };

export type ZoneLabelAnchor = {
  x: number;
  y: number;
  baseline: 'top' | 'middle' | 'bottom';
};

export type ZoneGeometry = {
  entryY: number | null;
  stopRect: ZoneRectPx | null;
  targetRect: ZoneRectPx | null;
  stopLabel: ZoneLabelAnchor | null;
  targetLabel: ZoneLabelAnchor | null;
  /** R:R 标签锚点（区域右缘、入场价高度）。 */
  rr: ZoneLabelAnchor | null;
};

/**
 * 模型 → 像素几何。价格 → 纵坐标由 priceToY 参数注入（测试用线性桩，运行时传
 * candleSeries.priceToCoordinate）；价格不在可视区（返回 null）时对应块安全置空，
 * 入场价取不到坐标时整体返回空几何。区域标签锚在区块外侧（止损在远离入场一侧、
 * 止盈同），具体防裁切由绘制端 resolveObjectLabelPlacement 处理。
 */
export function zoneGeometry(
  model: Pick<PositionZoneModel, 'entry' | 'stopZone' | 'targetZone' | 'direction'>,
  priceToY: (price: number) => number | null,
  xStart: number,
  xEnd: number,
): ZoneGeometry {
  const empty: ZoneGeometry = {
    entryY: null,
    stopRect: null,
    targetRect: null,
    stopLabel: null,
    targetLabel: null,
    rr: null,
  };
  const entryY = priceToY(model.entry);
  if (entryY == null) return empty;
  const width = Math.max(2, xEnd - xStart);
  const labelX = xStart + 6;

  const rect = (zone: { top: number; bottom: number }): ZoneRectPx | null => {
    const yTop = priceToY(zone.top);
    const yBottom = priceToY(zone.bottom);
    if (yTop == null || yBottom == null) return null;
    return {
      x: xStart,
      y: Math.min(yTop, yBottom),
      width,
      height: Math.max(1, Math.abs(yBottom - yTop)),
    };
  };
  const stopRect = rect(model.stopZone);
  const targetRect = rect(model.targetZone);

  // 标签锚点在区块「外侧」（远离入场的一边）：LONG 止损在块底下、止盈在块顶上；
  // SHORT 上下翻转（止损在块顶上、止盈在块底下）。
  const outerAnchor = (rectPx: ZoneRectPx | null, direction: ZoneDirection, kind: 'stop' | 'target'): ZoneLabelAnchor | null => {
    if (!rectPx) return null;
    const below = direction === 'LONG' ? kind === 'stop' : kind === 'target';
    return below
      ? { x: labelX, y: rectPx.y + rectPx.height + 3, baseline: 'top' }
      : { x: labelX, y: rectPx.y - 3, baseline: 'bottom' };
  };
  // 区块外侧边缘（像素）：LONG 止损外缘在下、止盈外缘在上；SHORT 相反
  const outerEdgeY = (rectPx: ZoneRectPx | null, direction: ZoneDirection, kind: 'stop' | 'target'): number | null => {
    if (!rectPx) return null;
    const below = direction === 'LONG' ? kind === 'stop' : kind === 'target';
    return below ? rectPx.y + rectPx.height : rectPx.y;
  };
  const stopOuter = outerEdgeY(stopRect, model.direction, 'stop');
  const targetOuter = outerEdgeY(targetRect, model.direction, 'target');

  return {
    entryY,
    stopRect,
    targetRect,
    stopLabel: outerAnchor(stopRect, model.direction, 'stop'),
    targetLabel: outerAnchor(targetRect, model.direction, 'target'),
    // R:R 锚在止损/止盈两块合计高度的垂直中点（两外缘中点，LONG/SHORT 均成立）：
    // 放在入场线上会被实线穿过；某块取不到坐标时回退入场高度。
    rr: { x: xEnd, y: stopOuter != null && targetOuter != null ? (stopOuter + targetOuter) / 2 : entryY, baseline: 'middle' },
  };
}

// ---- 时间与散量工具 ----

/** ISO 时间串 → 秒（UTC）；无法解析返回 null。 */
export function anchorToSec(iso: string | null | undefined): number | null {
  if (!iso) return null;
  const ms = new Date(iso).getTime();
  return Number.isFinite(ms) ? Math.floor(ms / 1000) : null;
}
