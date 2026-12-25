import {
  VISIBILITY_INTERVALS,
  type ObjectStyleOverride,
} from './chartObjectStyle.ts';
import type { ChartParamSpec } from './chartStudiesApi';

/**
 * 基础指标可配置（需求 #8）：MA / EMA / BOLL / MACD / KDJ / RSI 六个内置指标的
 * TV 风格参数 + 样式 + 可见范围 schema、默认值、localStorage 持久化、校验与序列化。
 *
 * - 持久化键：`tradepulse.basicIndicatorConfig`；
 * - 每个指标独立「重置默认」；
 * - 请求参数经 `basicIndicatorParamsPayload` 组装后由 `fetchIndicators(params=...)` 发送。
 */

export type BasicIndicatorKey = 'MA' | 'EMA' | 'BOLL' | 'MACD' | 'KDJ' | 'RSI';

export type BasicLineStyle = 'solid' | 'dashed' | 'dotted';
export type BasicLineWidth = 1 | 2 | 3;

/** 一条序列的 TV 样式（显隐 / 颜色 / 线宽 / 线型）。 */
export type BasicSeriesStyle = {
  visible: boolean;
  color: string;
  lineWidth: BasicLineWidth;
  lineStyle: BasicLineStyle;
};

export type BasicIndicatorConfig = {
  params: Record<string, number>;
  /** 序列键 → 样式。 */
  style: Record<string, BasicSeriesStyle>;
  /** TV 可见范围：这些周期显示，其余周期隐藏。 */
  intervals: string[];
};

export type BasicIndicatorConfigs = Record<BasicIndicatorKey, BasicIndicatorConfig>;

export const BASIC_INDICATOR_KEYS = ['MA', 'EMA', 'BOLL', 'MACD', 'KDJ', 'RSI'] as const;

export const BASIC_INDICATOR_STORAGE_KEY = 'tradepulse.basicIndicatorConfig';

/** 基础指标可见范围页签展示的周期（与图表周期按钮一致，不含 1m）。 */
export const BASIC_INDICATOR_INTERVALS = [
  '5m',
  '15m',
  '1h',
  '4h',
  '1d',
  '1w',
  '1M',
  '1y',
] as const;

type Bilingual = { zh: string; en: string };

export type BasicParamDef = {
  key: string;
  type: 'int' | 'float';
  default: number;
  min: number;
  max: number;
  step?: number;
  labels: Bilingual;
  tooltip?: Bilingual;
};

export type BasicSeriesDef = {
  key: string;
  labels: Bilingual;
  color: string;
  lineWidth: BasicLineWidth;
  lineStyle: BasicLineStyle;
};

export type BasicIndicatorDef = {
  key: BasicIndicatorKey;
  /** 「输入」页签分组标题。 */
  groupLabels: Bilingual;
  params: BasicParamDef[];
  series: BasicSeriesDef[];
};

const P_INPUTS: Bilingual = { zh: '参数输入', en: 'INPUTS' };

export const BASIC_INDICATOR_DEFS: ReadonlyArray<BasicIndicatorDef> = [
  {
    key: 'MA',
    groupLabels: P_INPUTS,
    params: [
      { key: 'fast', type: 'int', default: 5, min: 1, max: 500, labels: { zh: '快线周期', en: 'Fast' } },
      { key: 'mid', type: 'int', default: 10, min: 1, max: 500, labels: { zh: '中线周期', en: 'Mid' } },
      { key: 'slow', type: 'int', default: 20, min: 1, max: 500, labels: { zh: '慢线周期', en: 'Slow' } },
    ],
    series: [
      { key: 'ma5', labels: { zh: 'MA5', en: 'MA 5' }, color: '#b46a46', lineWidth: 1, lineStyle: 'solid' },
      { key: 'ma10', labels: { zh: 'MA10', en: 'MA 10' }, color: '#c88735', lineWidth: 1, lineStyle: 'solid' },
      { key: 'ma20', labels: { zh: 'MA20', en: 'MA 20' }, color: '#5a4b43', lineWidth: 2, lineStyle: 'solid' },
    ],
  },
  {
    key: 'EMA',
    groupLabels: P_INPUTS,
    params: [
      { key: 'fast', type: 'int', default: 5, min: 1, max: 500, labels: { zh: '快线周期', en: 'Fast' } },
      { key: 'mid', type: 'int', default: 10, min: 1, max: 500, labels: { zh: '中线周期', en: 'Mid' } },
      { key: 'slow', type: 'int', default: 20, min: 1, max: 500, labels: { zh: '慢线周期', en: 'Slow' } },
    ],
    series: [
      { key: 'ema5', labels: { zh: 'EMA5', en: 'EMA 5' }, color: '#7c5cbf', lineWidth: 1, lineStyle: 'solid' },
      { key: 'ema10', labels: { zh: 'EMA10', en: 'EMA 10' }, color: '#2f6fed', lineWidth: 1, lineStyle: 'solid' },
      { key: 'ema20', labels: { zh: 'EMA20', en: 'EMA 20' }, color: '#b5496c', lineWidth: 2, lineStyle: 'solid' },
    ],
  },
  {
    key: 'BOLL',
    groupLabels: P_INPUTS,
    params: [
      { key: 'period', type: 'int', default: 20, min: 2, max: 500, labels: { zh: '周期', en: 'Length' } },
      {
        key: 'mult',
        type: 'float',
        default: 2.0,
        min: 0.1,
        max: 10,
        step: 0.1,
        labels: { zh: '标准差倍数', en: 'StdDev' },
        tooltip: { zh: '布林带宽度 = mult × 标准差', en: 'Bands are mult standard deviations wide' },
      },
    ],
    series: [
      { key: 'upper', labels: { zh: '上轨', en: 'Upper' }, color: '#8a7a70', lineWidth: 1, lineStyle: 'solid' },
      { key: 'mid', labels: { zh: '中轨', en: 'Basis' }, color: '#b46a46', lineWidth: 1, lineStyle: 'dashed' },
      { key: 'lower', labels: { zh: '下轨', en: 'Lower' }, color: '#8a7a70', lineWidth: 1, lineStyle: 'solid' },
    ],
  },
  {
    key: 'MACD',
    groupLabels: P_INPUTS,
    params: [
      { key: 'fast', type: 'int', default: 12, min: 1, max: 500, labels: { zh: '快线周期', en: 'Fast' } },
      { key: 'slow', type: 'int', default: 26, min: 1, max: 500, labels: { zh: '慢线周期', en: 'Slow' } },
      { key: 'signal', type: 'int', default: 9, min: 1, max: 500, labels: { zh: '信号周期', en: 'Signal' } },
    ],
    series: [
      { key: 'dif', labels: { zh: 'DIF', en: 'DIF' }, color: '#b46a46', lineWidth: 2, lineStyle: 'solid' },
      { key: 'dea', labels: { zh: 'DEA', en: 'DEA' }, color: '#c88735', lineWidth: 1, lineStyle: 'solid' },
      { key: 'hist', labels: { zh: '柱', en: 'Histogram' }, color: '#4d8f5a', lineWidth: 1, lineStyle: 'solid' },
    ],
  },
  {
    key: 'KDJ',
    groupLabels: P_INPUTS,
    params: [
      { key: 'period', type: 'int', default: 9, min: 1, max: 500, labels: { zh: '周期', en: 'Length' } },
      { key: 'kSmooth', type: 'int', default: 3, min: 1, max: 100, labels: { zh: 'K 平滑', en: 'K Smoothing' } },
      { key: 'dSmooth', type: 'int', default: 3, min: 1, max: 100, labels: { zh: 'D 平滑', en: 'D Smoothing' } },
    ],
    series: [
      { key: 'k', labels: { zh: 'K', en: 'K' }, color: '#b46a46', lineWidth: 2, lineStyle: 'solid' },
      { key: 'd', labels: { zh: 'D', en: 'D' }, color: '#c88735', lineWidth: 1, lineStyle: 'solid' },
      { key: 'j', labels: { zh: 'J', en: 'J' }, color: '#5a4b43', lineWidth: 1, lineStyle: 'dashed' },
    ],
  },
  {
    key: 'RSI',
    groupLabels: P_INPUTS,
    params: [
      { key: 'period', type: 'int', default: 14, min: 2, max: 500, labels: { zh: '周期', en: 'Length' } },
    ],
    series: [
      { key: 'rsi', labels: { zh: 'RSI', en: 'RSI' }, color: '#7c5cbf', lineWidth: 2, lineStyle: 'solid' },
    ],
  },
];

export function basicIndicatorDef(key: BasicIndicatorKey): BasicIndicatorDef {
  const def = BASIC_INDICATOR_DEFS.find((d) => d.key === key);
  if (!def) throw new Error(`unknown basic indicator: ${key}`);
  return def;
}

function isBasicIndicatorKey(value: unknown): value is BasicIndicatorKey {
  return typeof value === 'string' && (BASIC_INDICATOR_KEYS as readonly string[]).includes(value);
}

const HEX_RE = /^#[0-9A-Fa-f]{6}$/;

function defaultConfig(def: BasicIndicatorDef): BasicIndicatorConfig {
  const params: Record<string, number> = {};
  for (const p of def.params) params[p.key] = p.default;
  const style: Record<string, BasicSeriesStyle> = {};
  for (const s of def.series) {
    style[s.key] = { visible: true, color: s.color, lineWidth: s.lineWidth, lineStyle: s.lineStyle };
  }
  return { params, style, intervals: [...BASIC_INDICATOR_INTERVALS] };
}

export function defaultBasicIndicatorConfig(key: BasicIndicatorKey): BasicIndicatorConfig {
  return defaultConfig(basicIndicatorDef(key));
}

export function defaultBasicIndicatorConfigs(): BasicIndicatorConfigs {
  const out = {} as BasicIndicatorConfigs;
  for (const key of BASIC_INDICATOR_KEYS) out[key] = defaultBasicIndicatorConfig(key);
  return out;
}

function clampNumber(value: number, def: BasicParamDef): number {
  let n = value;
  if (!Number.isFinite(n)) n = def.default;
  if (def.type === 'int') n = Math.round(n);
  if (n < def.min) n = def.min;
  if (n > def.max) n = def.max;
  return n;
}

/** 任意来源（localStorage / 未来接口）→ 合法配置；非法字段回退默认。 */
export function sanitizeBasicIndicatorConfigs(raw: unknown): BasicIndicatorConfigs {
  const out = defaultBasicIndicatorConfigs();
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return out;
  const byKey = raw as Record<string, unknown>;
  for (const key of BASIC_INDICATOR_KEYS) {
    const def = basicIndicatorDef(key);
    const entry = byKey[key];
    if (!entry || typeof entry !== 'object' || Array.isArray(entry)) continue;
    const cfg = entry as Record<string, unknown>;

    if (cfg.params && typeof cfg.params === 'object' && !Array.isArray(cfg.params)) {
      for (const p of def.params) {
        const n = Number((cfg.params as Record<string, unknown>)[p.key]);
        if (Number.isFinite(n)) out[key].params[p.key] = clampNumber(n, p);
      }
    }

    if (cfg.style && typeof cfg.style === 'object' && !Array.isArray(cfg.style)) {
      const styles = cfg.style as Record<string, unknown>;
      for (const s of def.series) {
        const raw = styles[s.key];
        if (!raw || typeof raw !== 'object' || Array.isArray(raw)) continue;
        const st = raw as Record<string, unknown>;
        const merged = out[key].style[s.key];
        if (typeof st.visible === 'boolean') merged.visible = st.visible;
        if (typeof st.color === 'string' && HEX_RE.test(st.color)) {
          merged.color = st.color.toUpperCase();
        }
        if (
          typeof st.lineWidth === 'number' &&
          [1, 2, 3].includes(st.lineWidth)
        ) {
          merged.lineWidth = st.lineWidth as BasicLineWidth;
        }
        if (
          st.lineStyle === 'solid' ||
          st.lineStyle === 'dashed' ||
          st.lineStyle === 'dotted'
        ) {
          merged.lineStyle = st.lineStyle;
        }
      }
    }

    if (Array.isArray(cfg.intervals)) {
      const cleaned = cfg.intervals.filter(
        (v): v is string => typeof v === 'string' && (BASIC_INDICATOR_INTERVALS as readonly string[]).includes(v),
      );
      // 保序去重：按固定周期顺序输出
      const set = new Set(cleaned);
      out[key].intervals = BASIC_INDICATOR_INTERVALS.filter((iv) => set.has(iv));
    }
  }
  return out;
}

function storage(): Storage | null {
  try {
    return typeof localStorage === 'undefined' ? null : localStorage;
  } catch {
    return null;
  }
}

/** 读取持久化配置；缺字段用默认补齐（向后兼容新加字段）。 */
export function loadBasicIndicatorConfigs(): BasicIndicatorConfigs {
  const store = storage();
  if (!store) return defaultBasicIndicatorConfigs();
  try {
    const raw = store.getItem(BASIC_INDICATOR_STORAGE_KEY);
    if (!raw) return defaultBasicIndicatorConfigs();
    return sanitizeBasicIndicatorConfigs(JSON.parse(raw));
  } catch {
    return defaultBasicIndicatorConfigs();
  }
}

export function saveBasicIndicatorConfigs(configs: BasicIndicatorConfigs): void {
  const store = storage();
  if (!store) return;
  try {
    store.setItem(BASIC_INDICATOR_STORAGE_KEY, JSON.stringify(configs));
  } catch {
    /* 配额 / 隐私模式：忽略 */
  }
}

/** 单项重置默认（TV 「重置默认」只影响当前打开的指标）。 */
export function resetBasicIndicatorConfig(
  configs: BasicIndicatorConfigs,
  key: BasicIndicatorKey,
): BasicIndicatorConfigs {
  return { ...configs, [key]: defaultBasicIndicatorConfig(key) };
}

export function isBasicIndicatorVisibleOn(config: BasicIndicatorConfig, interval: string): boolean {
  return config.intervals.includes(interval);
}

/** 基础指标的 TV 参数 schema（供统一的 ChartParamPanel / StudyConfigModal 渲染）。 */
export function basicIndicatorParamSpecs(key: BasicIndicatorKey): ChartParamSpec[] {
  const def = basicIndicatorDef(key);
  return def.params.map((p) => ({
    key: p.key,
    type: p.type,
    default: p.default,
    min: p.min,
    max: p.max,
    step: p.step,
    labels: p.labels,
    tooltip: p.tooltip,
    group: 'inputs',
    groupLabels: def.groupLabels,
  }));
}

/** 序列键 → 双语名。 */
export function basicIndicatorSeriesLabels(
  key: BasicIndicatorKey,
): Record<string, Bilingual> {
  const out: Record<string, Bilingual> = {};
  for (const s of basicIndicatorDef(key).series) out[s.key] = s.labels;
  return out;
}

/** 序列样式 → TV 「样式」页签行模型（含默认样式，保证新增序列有兜底）。 */
export function basicIndicatorStyleRow(
  key: BasicIndicatorKey,
  config: BasicIndicatorConfig,
  seriesKey: string,
): { labels: Bilingual; style: BasicSeriesStyle } {
  const def = basicIndicatorDef(key);
  const s = def.series.find((x) => x.key === seriesKey);
  const fallback: BasicSeriesStyle = s
    ? { visible: true, color: s.color, lineWidth: s.lineWidth, lineStyle: s.lineStyle }
    : { visible: true, color: '#7a6ff0', lineWidth: 1, lineStyle: 'solid' };
  return {
    labels: s?.labels ?? { zh: seriesKey, en: seriesKey },
    style: config.style[seriesKey] ?? fallback,
  };
}

/**
 * 组装 `fetchIndicators` 的 `params` 载荷：仅包含当前开启且在可见范围内的指标，
 * 形如 `{ MA: { fast: 5, mid: 10, slow: 20 } }`。
 */
export function basicIndicatorParamsPayload(
  configs: BasicIndicatorConfigs,
  active: readonly BasicIndicatorKey[],
): Record<string, Record<string, number>> {
  const out: Record<string, Record<string, number>> = {};
  for (const key of active) {
    const cfg = configs[key];
    if (!cfg) continue;
    out[key] = { ...cfg.params };
  }
  return out;
}

/** 基础指标样式 → 图表对象样式覆盖（复用既有持久化与渲染链路）。 */
export function basicSeriesStyleToObjectOverride(style: BasicSeriesStyle): ObjectStyleOverride {
  return { lineStyle: style.lineStyle, lineWidth: style.lineWidth };
}

/** 当前周期下仍可见（未被可见范围隐藏）的基础指标键。 */
export function activeBasicIndicatorKeys(
  configs: BasicIndicatorConfigs,
  args: { main: readonly string[]; sub: string; interval: string },
): BasicIndicatorKey[] {
  const keys: BasicIndicatorKey[] = [];
  for (const raw of args.main) {
    if (isBasicIndicatorKey(raw) && isBasicIndicatorVisibleOn(configs[raw], args.interval)) {
      keys.push(raw);
    }
  }
  if (isBasicIndicatorKey(args.sub) && isBasicIndicatorVisibleOn(configs[args.sub], args.interval)) {
    if (!keys.includes(args.sub)) keys.push(args.sub);
  }
  return keys;
}

/** 把配置里的序列样式展开成 CandleChart 可消费的形状（Workstream 4 接入用）。 */
export function basicIndicatorStyleMap(
  configs: BasicIndicatorConfigs,
): Record<BasicIndicatorKey, Record<string, BasicSeriesStyle>> {
  const out = {} as Record<BasicIndicatorKey, Record<string, BasicSeriesStyle>>;
  for (const key of BASIC_INDICATOR_KEYS) out[key] = configs[key].style;
  return out;
}

/** 全部周期可见检查（tests 用）。 */
export function allIntervalsKnown(intervals: readonly string[]): boolean {
  return intervals.every((iv) => (VISIBILITY_INTERVALS as readonly string[]).includes(iv));
}
