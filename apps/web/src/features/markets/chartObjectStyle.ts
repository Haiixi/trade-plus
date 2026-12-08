import { objectGroupOf } from './chartStudyState.ts';

/** 单类对象的样式覆盖（对应 TV 「样式」页签里逐元素的颜色 / 线型 / 线宽 / 字号）。 */
export type ObjectStyleOverride = {
  /** 覆盖颜色（#RRGGBB）；缺省回落到脚本/主题默认色。 */
  color?: string;
  lineStyle?: 'solid' | 'dashed' | 'dotted';
  lineWidth?: number;
  labelSize?: 'tiny' | 'small' | 'normal';
};

/** 某个图层的样式覆盖：对象类别 → 覆盖值。 */
export type LayerStyleOverrides = Record<string, ObjectStyleOverride>;

/** 全部图层的样式覆盖：图层来源键（studySourceKey） → 类别覆盖。 */
export type ObjectStyleOverrides = Record<string, LayerStyleOverrides>;

export const STYLE_LINE_STYLES = ['solid', 'dashed', 'dotted'] as const;
export const STYLE_LABEL_SIZES = ['tiny', 'small', 'normal'] as const;
export const STYLE_LINE_WIDTHS = [1, 2, 3] as const;

/** 颜色覆盖的合法形状：#RRGGBB（加载时校验，非法值丢弃）。 */
const COLOR_HEX_RE = /^#[0-9A-Fa-f]{6}$/;

export function isValidStyleColor(value: unknown): value is string {
  return typeof value === 'string' && COLOR_HEX_RE.test(value);
}

/** 可见范围：这些周期上隐藏该图层。与行情页周期按钮完全一致（无 1m）。 */
export const VISIBILITY_INTERVALS = ['5m', '15m', '1h', '4h', '1d', '1w', '1M', '1y'] as const;

const STYLE_KEY = 'tradepulse.chartObjectStyle';
const VISIBILITY_KEY = 'tradepulse.chartObjectVisibility';

function storage(): Storage | null {
  try {
    return typeof localStorage === 'undefined' ? null : localStorage;
  } catch {
    return null;
  }
}

function readJson<T>(key: string, fallback: T): T {
  const store = storage();
  if (!store) return fallback;
  try {
    const raw = store.getItem(key);
    if (!raw) return fallback;
    return JSON.parse(raw) as T;
  } catch {
    return fallback;
  }
}

function writeJson(key: string, value: unknown): void {
  const store = storage();
  if (!store) return;
  try {
    store.setItem(key, JSON.stringify(value));
  } catch {
    /* 配额 / 隐私模式：忽略 */
  }
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === 'object' && !Array.isArray(value);
}

export function loadStyleOverrides(): ObjectStyleOverrides {
  const raw = readJson<unknown>(STYLE_KEY, {});
  if (!isPlainObject(raw)) return {};
  const out: ObjectStyleOverrides = {};
  for (const [owner, groups] of Object.entries(raw)) {
    if (!isPlainObject(groups)) continue;
    const layer: LayerStyleOverrides = {};
    for (const [group, value] of Object.entries(groups)) {
      if (!isPlainObject(value)) continue;
      const entry: ObjectStyleOverride = {};
      if (isValidStyleColor(value.color)) {
        entry.color = value.color.toUpperCase();
      }
      if ((STYLE_LINE_STYLES as readonly unknown[]).includes(value.lineStyle)) {
        entry.lineStyle = value.lineStyle as ObjectStyleOverride['lineStyle'];
      }
      if ((STYLE_LABEL_SIZES as readonly unknown[]).includes(value.labelSize)) {
        entry.labelSize = value.labelSize as ObjectStyleOverride['labelSize'];
      }
      if (typeof value.lineWidth === 'number' && (STYLE_LINE_WIDTHS as readonly number[]).includes(value.lineWidth)) {
        entry.lineWidth = value.lineWidth;
      }
      if (Object.keys(entry).length > 0) layer[group] = entry;
    }
    if (Object.keys(layer).length > 0) out[owner] = layer;
  }
  return out;
}

export function saveStyleOverrides(overrides: ObjectStyleOverrides): void {
  writeJson(STYLE_KEY, overrides);
}

/** 读取某对象的最终样式：脚本 style → 用户覆盖 → 兜底。 */
export function resolveObjectStyle(
  objectType: string,
  base: { color?: string; opacity?: number; lineStyle?: 'solid' | 'dashed' | 'dotted'; labelSize?: 'tiny' | 'small' | 'normal' },
  overrides: LayerStyleOverrides | undefined,
): { color?: string; opacity?: number; lineStyle: 'solid' | 'dashed' | 'dotted'; lineWidth: number; labelSize: 'tiny' | 'small' | 'normal' } {
  const group = objectGroupOf(objectType);
  const override = overrides?.[group] ?? {};
  return {
    color: override.color ?? base.color,
    opacity: base.opacity,
    lineStyle: override.lineStyle ?? base.lineStyle ?? 'dashed',
    lineWidth: override.lineWidth ?? 1,
    labelSize: override.labelSize ?? base.labelSize ?? 'small',
  };
}

export function loadHiddenIntervals(): Record<string, string[]> {
  const raw = readJson<unknown>(VISIBILITY_KEY, {});
  if (!isPlainObject(raw)) return {};
  const out: Record<string, string[]> = {};
  for (const [owner, list] of Object.entries(raw)) {
    if (!Array.isArray(list)) continue;
    const cleaned = list.filter(
      (v): v is string => typeof v === 'string' && (VISIBILITY_INTERVALS as readonly string[]).includes(v),
    );
    if (cleaned.length > 0) out[owner] = cleaned;
  }
  return out;
}

export function saveHiddenIntervals(value: Record<string, string[]>): void {
  writeJson(VISIBILITY_KEY, value);
}

/** 当前周期是否对该图层隐藏。 */
export function isLayerHiddenOn(owner: string, interval: string, hidden: Record<string, string[]>): boolean {
  return (hidden[owner] ?? []).includes(interval);
}
