import { chartPalette } from './chartTheme.ts';
import type { ChartRenderMarker } from './chartStudyRender.ts';
import type { MarketSignal } from './marketSignalsApi';

/**
 * 后端信号 → 图表标记 / thesis 行 / 按时间分组（B37）。
 *
 * 本模块不依赖 React，可被 node --experimental-strip-types --test 直接加载。
 * 口径：
 * - 买入画在 K 线下方（向上箭头，涨色），卖出画在 K 线上方（向下箭头，跌色）；
 * - thesis 的数值与枚举原样返回，本地化由组件负责；没有 thesis 时返回空数组；
 * - 按 K 线开盘时间（秒）分组，供悬停查询。
 */

function toSec(iso: string | null | undefined): number | null {
  if (!iso) return null;
  const ms = Date.parse(iso);
  if (!Number.isFinite(ms)) return null;
  return Math.floor(ms / 1000);
}

function asRecord(value: unknown): Record<string, unknown> | null {
  return value != null && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

/** 原始值 → 非空字符串；数字与字符串都按原样转文本。 */
function asText(value: unknown): string | null {
  if (typeof value === 'string') return value.trim() === '' ? null : value;
  if (typeof value === 'number' && Number.isFinite(value)) return String(value);
  return null;
}

/** 信号 → 图表标记：买入=下方向上箭头（涨色），卖出=上方向下箭头（跌色）。 */
export function signalToMarker(signal: MarketSignal): ChartRenderMarker {
  const buy = signal.side === 'BUY';
  return {
    time: (toSec(signal.barTime) ?? NaN) as ChartRenderMarker['time'],
    position: buy ? 'belowBar' : 'aboveBar',
    shape: buy ? 'arrowUp' : 'arrowDown',
    color: buy ? chartPalette.up : chartPalette.down,
    size: 1.5,
    id: `ms:${signal.id}`,
  };
}

export type SignalThesisLine = { key: string; value: string };

/**
 * 从 `payload.thesis` 提取要显示的行：
 * `trend.exec`、`trend.htf`、`trigger.type`、`zone.type`、`zone.status`。
 * 缺失/空值/类型不符的字段跳过；没有 thesis 时返回空数组（自定义策略降级）。
 */
export function signalThesisLines(signal: MarketSignal): SignalThesisLine[] {
  const thesis = asRecord(asRecord(signal.payload)?.thesis);
  if (!thesis) return [];
  const lines: SignalThesisLine[] = [];

  const trend = asRecord(thesis.trend);
  const exec = asText(trend?.exec);
  if (exec != null) lines.push({ key: 'trend.exec', value: exec });
  const htf = asText(trend?.htf);
  if (htf != null) lines.push({ key: 'trend.htf', value: htf });

  const trigger = asRecord(thesis.trigger);
  const triggerType = asText(trigger?.type);
  if (triggerType != null) lines.push({ key: 'trigger.type', value: triggerType });

  const zone = asRecord(thesis.zone);
  const zoneType = asText(zone?.type);
  if (zoneType != null) lines.push({ key: 'zone.type', value: zoneType });
  const zoneStatus = asText(zone?.status);
  if (zoneStatus != null) lines.push({ key: 'zone.status', value: zoneStatus });

  return lines;
}

/** 按 K 线开盘时间（秒）分组；时间无法解析的信号丢弃（无法定位到 K 线）。 */
export function groupSignalsByTime(signals: MarketSignal[]): Map<number, MarketSignal[]> {
  const grouped = new Map<number, MarketSignal[]>();
  for (const signal of signals) {
    const sec = toSec(signal.barTime);
    if (sec == null) continue;
    const list = grouped.get(sec);
    if (list) list.push(signal);
    else grouped.set(sec, [signal]);
  }
  return grouped;
}
