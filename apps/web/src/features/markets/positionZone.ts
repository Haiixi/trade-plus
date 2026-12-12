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
  /** 标签前缀（跟随界面语言）；缺省中文。rr 缺省「盈亏比」（M3b：不再用 R:R 缩写）。 */
  prefixes?: { stop?: string; target?: string; rr?: string };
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
    rrLabel: formatRrLabel(rr, input.prefixes?.rr),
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

/**
 * 盈亏比等比值的显示口径（修复 M9b）：4 位小数再去尾零，与后端返回一致
 * （2.5035 / 2.5 / 2）；空值 / 非有限值返回空串（调用方决定兜底文案）。
 * 供 formatRrLabel（画布标签）与 positionZoneExplain.formatRatio（面板 / 横幅 /
 * 详情 / 标题栏）共用，避免同一数值出现两种精度。放本模块是因为
 * positionZoneExplain 已单向依赖本模块，反向会造成循环依赖。
 */
export function trimRatio(value: number | string | null | undefined): string {
  if (value == null || value === '') return '';
  const n = Number(value);
  if (!Number.isFinite(n)) return '';
  return String(Number(n.toFixed(4)));
}

/** 区域右缘的盈亏比标签（修复 M3b：不再用英文缩写 R:R）；en 界面经 prefixes.rr 注入 'R:R'。 */
export function formatRrLabel(rr: number | null, prefix = '盈亏比'): string {
  if (rr == null || !Number.isFinite(rr) || rr <= 0) return `${prefix} -`;
  return `${prefix} ${trimRatio(rr)}`;
}

// ---- 周期档（镜像后端 Period） ----

/**
 * 周期档的最小 R:R。镜像
 * tradepulse-bootstrap/src/main/java/com/tradepulse/position/domain/Period.java
 * 的 minRewardRisk（SCALP 2.5 / INTRADAY 2.0 / SWING 1.5 / POSITION 1.5），
 * 后端调整时同步此处。
 */
/** 趋势 + SMC 策略固定盈亏比（与 trend_smc_combo.py 的 RR 保持一致）。 */
const SIGNAL_RR = 2.5;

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

/**
 * 表单数值取整：10 位有效数字去浮点尾差（100.20000000000001 → '100.2'）。
 * 推导与表单两侧共用同一精度（需求 §16.2 修复 H1：推导值必须以「表单取整后」的
 * 口径参与盈亏比校验，否则策略自己给的止盈会被自己的最小盈亏比规则拦下）。
 */
export function roundField(v: number): string {
  if (!Number.isFinite(v)) return '';
  return String(Number(v.toPrecision(10)));
}

/**
 * 数字 → 普通十进制串（修复 N1b）：String() 在 |x| < 1e-6 时给出指数记法（1.2e-7），
 * 界面不允许；先按 6 位有效数字所需的小数位展开为定点，再去掉小数尾零。
 */
export function toPlainDecimal(n: number): string {
  let text = String(n);
  if (text.includes('e') || text.includes('E')) {
    const magnitude = n === 0 ? 0 : Math.floor(Math.log10(Math.abs(n)));
    text = n.toFixed(Math.max(0, 6 - 1 - magnitude));
  }
  if (text.includes('.')) text = text.replace(/0+$/, '').replace(/\.$/, '');
  return text === '' || text === '-' ? '0' : text;
}

/**
 * seed 与表单当前值是否有差异（修复 Q1）：比较「当初写进表单的值」（roundField 之后
 * 的 10 位有效数字），不是与 seed 的原始浮点比——表单由 seed 自动回填时（用户没动过）
 * 两者不应有差异，否则会误显示「你手动改过点位」。表单值非数字（被清空）按改过处理。
 */
export function seedDiffersFromForm(
  seed: Pick<PositionZoneSeed, 'entry' | 'stop' | 'target'>,
  form: { entry: string; stop: string; target: string },
): boolean {
  const differs = (seedValue: number, formValue: string): boolean => {
    const formN = Number(formValue);
    if (!Number.isFinite(formN)) return true;
    return formN !== Number(roundField(seedValue));
  };
  return (
    differs(seed.entry, form.entry) ||
    differs(seed.stop, form.stop) ||
    differs(seed.target, form.target)
  );
}

/**
 * 只比较入场 / 止损是否仍是策略 seed 的原始点位。
 * 止盈被用户按建议调整时，止损仍然来自区域，计划仍应按 ZONE 记录 stop_source。
 */
export function seedLevelsMatchForm(
  seed: Pick<PositionZoneSeed, 'entry' | 'stop'>,
  form: { entry: string; stop: string },
): boolean {
  const same = (seedValue: number, formValue: string): boolean => {
    const formN = Number(formValue);
    return Number.isFinite(formN) && formN === Number(roundField(seedValue));
  };
  return same(seed.entry, form.entry) && same(seed.stop, form.stop);
}

/** 是否手动点位（修复 N5b）：只认 manualFormSeed 设置的显式标记；
 *  默认 seed（无信号回退，id 本来就是 null）不是手动点位，仍走公式解释。 */
export function isManualSeed(seed: PositionZoneSeed): boolean {
  return seed.manual === true;
}

/**
 * 数量展示（修复 N1）：最多 6 位有效数字、去尾零，与面板 toDisplayQty / 详情共用同一函数，
 * 保证两处永远是同一个数（0.0035 → '0.0035'、123456.789 → '123,457'、0 → '0'）；
 * 整数部分 4 位及以上保留千分位（维持 A 股「1,400 股」观感）。非数字 / 空值 → null（面板显示 —）。
 */
export function formatQtyDisplay(value: string | null | undefined): string | null {
  if (value == null || value === '') return null;
  const n = Number(value);
  if (!Number.isFinite(n)) return value;
  if (n === 0) return '0';
  if (n < 0) return value;
  const text = toPlainDecimal(Number(n.toPrecision(6)));
  const [int, frac] = text.split('.');
  if (int.length >= 4) {
    const grouped = int.replace(/\B(?=(\d{3})+(?!\d))/g, ',');
    return `${grouped}${frac ? `.${frac}` : ''}`;
  }
  return text;
}

/**
 * 哪些生成触发要记录「生成时基线」（§16.2 / 修复 N2）：仅「明确生成」记录——
 * 按钮生成、自动跟随、应用新信号、切换来源；拖拽松手、一键调整、重置同属
 * 「改参数后的重生成」，不记录（否则重置失效）。
 */
export type ZoneGenerateTrigger =
  | 'button'
  | 'autofollow'
  | 'stale-update'
  | 'select-source'
  | 'drag-end'
  | 'adjust'
  | 'reset';

export function recordsBaseline(trigger: ZoneGenerateTrigger): boolean {
  return trigger === 'button' || trigger === 'autofollow' || trigger === 'stale-update' || trigger === 'select-source';
}

/**
 * 无信号时的「手动点位」seed（修复 N5）：三个价格取表单当前值（10 位有效数字），
 * 不带任何信号归属（signalId / studyId / anchorTime 均为 null）；价格缺失或非法 → null。
 * derivation 仅满足类型（详情视图对手动 seed 渲染「手动填写」说明，不出公式）。
 */
export function manualFormSeed(args: {
  direction: ZoneDirection;
  entry: string;
  stop: string;
  target: string;
  minRr: number;
}): PositionZoneSeed | null {
  const entry = Number(args.entry);
  const stop = Number(args.stop);
  const target = Number(args.target);
  if (![entry, stop, target].every((v) => Number.isFinite(v) && v > 0)) return null;
  return {
    direction: args.direction,
    entry,
    stop,
    target,
    anchorTime: null,
    signalId: null,
    signalName: null,
    studyId: null,
    derivation: {
      entry: { kind: 'lastClose' },
      stop: { kind: 'percent', pct: 0.02 },
      target: { kind: 'minRr', minRr: args.minRr },
    },
    manual: true,
  };
}

/**
 * 权益输入 → 计算请求串（修复走查期间的 400）：去掉首尾空白与千分位逗号——
 * 权益框可能被粘成显示格式「9,994.99」，原样发给后端会被 Decimal 解析以 400 拒绝。
 * 空值原样返回（由调用方回落账户 cash）。
 */
export function normalizeEquityField(raw: string): string {
  return raw.trim().replace(/,/g, '');
}

/** 方向切换时的点位镜像（体验修复 H8）：止损 / 止盈沿入场价翻到另一侧——
 *  新止损 = 入场 + (入场 − 原止损)、新止盈 = 入场 − (原止盈 − 入场)，
 *  止损距离与盈亏比保持不变，用户仍可再手改。
 *  任一价格缺失 / 非正 / 非数字时返回 null（调用方不改表单，只切方向）。 */
export function mirrorZoneSides(args: {
  entry: string;
  stop: string;
  target: string;
}): { stop: string; target: string } | null {
  const entry = Number(args.entry);
  const stop = Number(args.stop);
  const target = Number(args.target);
  if (![entry, stop, target].every((v) => Number.isFinite(v) && v > 0)) return null;
  return {
    stop: roundField(entry + (entry - stop)),
    target: roundField(entry - (target - entry)),
  };
}

/**
 * 盈亏比达标判断（修复 M3a）：两边先四舍五入到 4 位小数再比较——
 * 与后端「按显示精度比较」的口径一致（后端返回的盈亏比本来就是 4 位小数），
 * 否则会出现「界面显示盈亏比 2.5 达标、发出去却被 2.49999995 拦下」的自相矛盾。
 */
export function meetsMinRr(rr: number, minRr: number): boolean {
  const round4 = (v: number): number => Math.round(v * 10000) / 10000;
  return round4(rr) >= round4(minRr);
}

/**
 * 按「最小 R:R」从入场/止损推默认止盈：LONG 向上、SHORT 向下。
 * 判断一律用「取整后的字符串」反算的数字（Number(roundField(...))，即表单里
 * 实际呈现的值），达标口径走 meetsMinRr（4 位小数，与后端一致，修复 M3a）；
 * 不达标时沿有利方向（做多向上、做空向下）按第 10 位有效数字的 1 个单位
 * 逐步外移，上限 20 次（止损字符串取整的误差可达外移一步的数倍，5 次不够）。
 */
export function defaultTarget(
  direction: ZoneDirection,
  entry: number,
  stop: number,
  minRr: number,
): number {
  const risk = Math.abs(entry - stop);
  const raw = direction === 'LONG' ? entry + risk * minRr : entry - risk * minRr;
  // 表单呈现口径：入场 / 止损 / 止盈都取整到 10 位有效数字
  const formEntry = Number(roundField(entry));
  const formStop = Number(roundField(stop));
  let target = Number(roundField(raw));
  if (Number.isFinite(target) && target > 0) {
    for (let i = 0; i < 20; i += 1) {
      const rr = localRr(formEntry, formStop, target);
      if (rr != null && meetsMinRr(rr, minRr)) break;
      const step = Math.pow(10, Math.floor(Math.log10(Math.abs(target))) - 9);
      target = Number(roundField(direction === 'LONG' ? target + step : target - step));
    }
  }
  return target;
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

/**
 * 止损的推导依据（需求 §16.3「每个数字可解释」）：
 * - orderBlock：同向未失效订单块；scope own = 本实例自带、other = 借用其它实例、
 *   any = 默认 seed（无信号，不存在「本实例」语义）借用图上任意实例的块；
 * - atr：ATR(14) 回退；percent：入场 ±2% 兜底。
 */
export type ZoneStopDerivation =
  | {
      kind: 'orderBlock';
      scope: 'own' | 'other' | 'any';
      top: number;
      bottom: number;
      /** 区域缓冲：max(0.25×ATR, 10%×区域高度)。 */
      buffer?: number;
      /** 计算缓冲用的 ATR(14)；K 线不足时为 null。 */
      atr?: number | null;
    }
  | { kind: 'atr'; atr: number }
  | { kind: 'percent'; pct: number };

/** 一个 seed 的完整推导信息（入场 / 止损 / 止盈各自「怎么定的」）。 */
export type ZoneSeedDerivation = {
  /** signalClose = 锚点 K 线收盘；lastClose = 对不上锚点或无信号取最新收盘。 */
  entry: { kind: 'signalClose' } | { kind: 'lastClose' };
  stop: ZoneStopDerivation;
  /** 止盈 = 入场 ± 止损距离 × R:R；趋势+SMC 信号固定 2.5，默认 seed 用周期档。 */
  target: { kind: 'minRr'; minRr: number };
};

/** 由「策略仓位」推导出的面板默认值（方向 / 入场 / 止损 / 止盈 / 信号锚点 / 推导信息）。 */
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
  /** 入场 / 止损 / 止盈的推导依据（详情面板逐条解释用）。 */
  derivation: ZoneSeedDerivation;
  /** 手动点位标记（修复 N5b）：仅 manualFormSeed 构造的 seed 为 true；默认 seed 不设，仍走公式解释。 */
  manual?: boolean;
};

/** 来源行的稳定 key（来源列表 / 详情按钮 data-testid、详情懒加载判同一点位用）。 */
export function positionZoneSeedKey(seed: PositionZoneSeed): string {
  return seed.studyId ?? seed.signalId ?? seed.anchorTime ?? 'default';
}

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
    const blocks: Array<{ block: ChartStudyObject; scope: 'own' | 'other' | 'any' }> = [];
    for (const study of Object.values(args.studies ?? {})) {
      for (const obj of Object.values(study.objects ?? {})) {
        if (obj.type !== 'orderBlock' || obj.status === 'deleted' || obj.status === 'invalidated') continue;
        if (!('top' in (obj.price ?? {}))) continue;
        // 默认 seed 不属于任何实例，订单块一概记为 any（无「本实例」语义）
        blocks.push({ block: obj, scope: 'any' });
      }
    }
    const stopInfo = deriveStopWithDerivation('LONG', lastClose, blocks, candles);
    const minRr = periodMinRr(periodForInterval(args.interval));
    return [
      {
        direction: 'LONG',
        entry: lastClose,
        stop: stopInfo.stop,
        target: defaultTarget('LONG', lastClose, stopInfo.stop, minRr),
        anchorTime: null,
        signalId: null,
        signalName: null,
        studyId: null,
        derivation: {
          entry: { kind: 'lastClose' },
          stop: stopInfo.derivation,
          target: { kind: 'minRr', minRr },
        },
      },
    ];
  }

  // 止损候选：同向且未失效的订单块，实例自己的优先，其次任意实例；块新者优先
  const blockCandidates = (
    studies: Record<string, ZoneSeedStudy>,
    wantBullish: boolean,
    ownStudyId: string,
  ): Array<{ block: ChartStudyObject; scope: 'own' | 'other' }> => {
    const own: Array<{ block: ChartStudyObject; scope: 'own' | 'other' }> = [];
    const others: Array<{ block: ChartStudyObject; scope: 'own' | 'other' }> = [];
    for (const [studyId, study] of Object.entries(studies)) {
      for (const obj of Object.values(study.objects ?? {})) {
        if (obj.type !== 'orderBlock' || obj.status === 'deleted' || obj.status === 'invalidated') continue;
        if (!('top' in (obj.price ?? {}))) continue;
        if ((obj.direction === 'bullish') !== wantBullish) continue;
        (studyId === ownStudyId ? own : others).push({ block: obj, scope: studyId === ownStudyId ? 'own' : 'other' });
      }
    }
    const byNewest = (a: { block: ChartStudyObject }, b: { block: ChartStudyObject }) =>
      (a.block.anchorTime ?? '') < (b.block.anchorTime ?? '') ? 1 : -1;
    return [...own.sort(byNewest), ...others.sort(byNewest)];
  };

  const minRr = SIGNAL_RR;
  const seeds: Array<PositionZoneSeed | null> = signals.map((signal) => {
    const anchorCandle = candles.find((c) => c.openTime === signal.anchorTime) ?? null;
    const entry = Number((anchorCandle ?? lastCandle).close);
    if (!Number.isFinite(entry) || entry <= 0) return null;
    const wantBullish = signal.direction === 'LONG';
    const stopInfo = deriveStopWithDerivation(
      signal.direction,
      entry,
      blockCandidates(args.studies ?? {}, wantBullish, signal.studyId),
      candles,
    );
    const stop = stopInfo.stop;
    return {
      direction: signal.direction,
      entry,
      stop,
      target: defaultTarget(signal.direction, entry, stop, minRr),
      anchorTime: signal.anchorTime,
      signalId: signal.id,
      signalName: signal.name,
      studyId: signal.studyId,
      derivation: {
        entry: anchorCandle ? { kind: 'signalClose' } : { kind: 'lastClose' },
        stop: stopInfo.derivation,
        target: { kind: 'minRr', minRr },
      },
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

/**
 * 止损兜底链（同向未失效订单块 → ATR(14) → 入场 ±2%）的取值 + 推导依据。
 * 订单块必须在止损一侧：LONG 块底 < 入场，SHORT 块顶 > 入场。
 */
function deriveStopWithDerivation(
  direction: ZoneDirection,
  entry: number,
  blocks: ReadonlyArray<{ block: ChartStudyObject; scope: 'own' | 'other' | 'any' }>,
  candles: ReadonlyArray<ZoneSeedCandle>,
): { stop: number; derivation: ZoneStopDerivation } {
  const wantBullish = direction === 'LONG';
  const atr = atrFromCandles(candles);
  for (const { block, scope } of blocks) {
    if ((block.direction === 'bullish') !== wantBullish) continue;
    if (!('top' in (block.price ?? {}))) continue;
    const price = block.price as { top: number; bottom: number };
    const top = Number(price.top);
    const bottom = Number(price.bottom);
    if (!Number.isFinite(top) || !Number.isFinite(bottom) || top <= bottom || bottom <= 0) continue;
    // 设计 §6.3：区域止损必须加缓冲，不能直接拿区域边缘。
    // 前端没有 tickSize 时至少使用 ATR/区域高度两项；tick 项由计划侧 ZoneStopResolver 补齐。
    const height = top - bottom;
    const buffer = Math.max(atr != null ? atr * 0.25 : 0, height * 0.1);
    const candidate = wantBullish ? bottom - buffer : top + buffer;
    if (!Number.isFinite(candidate) || candidate <= 0) continue;
    if (wantBullish ? candidate < entry : candidate > entry) {
      return {
        stop: candidate,
        derivation: { kind: 'orderBlock', scope, top, bottom, buffer, atr },
      };
    }
  }
  if (atr != null) {
    // 设计 §7.1：无区域时按 1.5×ATR(14) 回退。
    const distance = atr * 1.5;
    return {
      stop: wantBullish ? entry - distance : entry + distance,
      derivation: { kind: 'atr', atr },
    };
  }
  const pct = 0.02;
  return {
    stop: wantBullish ? entry * (1 - pct) : entry * (1 + pct),
    derivation: { kind: 'percent', pct },
  };
}

// ---- 重置（需求 §16.2） ----

/** 「生成时基线」：只在明确生成（按钮 / 自动跟随 / 更新 / 切来源）时记录；拖拽重生成与手改不覆盖。 */
export type ZoneGeneratedBaseline = {
  direction: ZoneDirection;
  entry: string;
  stop: string;
  target: string;
  leverage: string;
  /** 记录基线那一刻用户是否手改过表单（重置后恢复同样的自动跟随语义）。 */
  dirty: boolean;
};

/** 重置的目标表单值（方向 / 入场 / 止损 / 止盈 / 杠杆；周期档与账户不动）。 */
export type ZoneResetValues = {
  direction: ZoneDirection;
  entry: string;
  stop: string;
  target: string;
  leverage: string;
};

export type ZoneResetPlan = {
  /** 恢复到的表单值。 */
  target: ZoneResetValues;
  /** generated = 生成时基线；default = 无基线时的默认值。 */
  source: 'generated' | 'default';
  /** 表单与目标是否不一致（不一致才有必要重置，按钮据此禁用）。 */
  changed: boolean;
};

/** 推导数值 → 表单串：10 位有效数字去浮点尾差（100.20000000000001 → 100.2）。 */
function toFieldString(v: number): string {
  if (!Number.isFinite(v)) return '';
  return String(Number(v.toPrecision(10)));
}

/** 价格 / 杠杆按数值比较（'100' 与 '100.0' 视为一致；非有限值按字符串比较）。 */
export function sameZoneValues(a: ZoneResetValues, b: ZoneResetValues): boolean {
  const numSame = (x: string, y: string): boolean => {
    const nx = Number(x);
    const ny = Number(y);
    if (!Number.isFinite(nx) || !Number.isFinite(ny)) return x === y;
    return nx === ny;
  };
  return (
    a.direction === b.direction &&
    numSame(a.entry, b.entry) &&
    numSame(a.stop, b.stop) &&
    numSame(a.target, b.target) &&
    numSame(a.leverage, b.leverage)
  );
}

/**
 * 重置后「用户手改过」语义的决策（纯函数，需求 §16.2 修复 F1）：
 * - 基线记录时用户本来就手改过 → 保持 dirty（自动跟随维持关闭）；
 * - 存在待处理的「有新信号」提示条 → 保持 dirty：用户还没接纳新信号，
 *   提示条继续有效，点「更新」后才恢复自动跟随（避免「没手改却有未处理新信号」的矛盾态）。
 */
export function resolveDirtyAfterReset(args: {
  baselineDirty: boolean;
  hasStale: boolean;
}): boolean {
  return args.baselineDirty || args.hasStale;
}

/**
 * 「重置」目标解析（纯函数，需求 §16.2）：
 * - 有基线 → 生成时的 direction/entry/stop/target/leverage；
 * - 无基线有活动 seed → seed 的方向与价格 + 默认杠杆 '2'；
 * - 无基线无 seed → 只恢复默认杠杆，其余保持表单现状。
 */
export function resolveResetTarget(args: {
  form: ZoneResetValues;
  baseline: ZoneGeneratedBaseline | null;
  seed: Pick<PositionZoneSeed, 'direction' | 'entry' | 'stop' | 'target'> | null;
}): ZoneResetPlan {
  const { form, baseline, seed } = args;
  if (baseline) {
    const target: ZoneResetValues = {
      direction: baseline.direction,
      entry: baseline.entry,
      stop: baseline.stop,
      target: baseline.target,
      leverage: baseline.leverage,
    };
    return { target, source: 'generated', changed: !sameZoneValues(form, target) };
  }
  if (seed) {
    const target: ZoneResetValues = {
      direction: seed.direction,
      entry: toFieldString(seed.entry),
      stop: toFieldString(seed.stop),
      target: toFieldString(seed.target),
      leverage: '2',
    };
    return { target, source: 'default', changed: !sameZoneValues(form, target) };
  }
  const target: ZoneResetValues = { ...form, leverage: '2' };
  return { target, source: 'default', changed: !sameZoneValues(form, target) };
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
