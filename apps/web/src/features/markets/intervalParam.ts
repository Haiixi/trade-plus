import type { CandleInterval } from './types';

/**
 * 「查看行情」深链的 `?interval=` 参数解析（M1）：
 * 提醒中心带 `interval=<周期>` 打开行情页时作为初始 K 线周期；
 * 非法、空值或不在该市场允许列表的值一律忽略（调用方走现有默认逻辑）。
 * 纯函数模块——node --experimental-strip-types --test 直接加载，不依赖 DOM。
 */

/** 行情页全部 K 线周期（与 MarketAnalysisPage 的 PERIODS 表保持一致，增删周期时同步）。 */
const ALL_CANDLE_INTERVALS: CandleInterval[] = ['5m', '15m', '1h', '4h', '1d', '1w', '1M', '1y'];

/** 某个市场可用的 K 线周期：A 股页签不含 4h（与 CN_PERIODS 一致），加密全量。 */
export function allowedCandleIntervals(assetClass: string): CandleInterval[] {
  if (assetClass === 'CN_STOCK') return ALL_CANDLE_INTERVALS.filter((key) => key !== '4h');
  return [...ALL_CANDLE_INTERVALS];
}

/**
 * 解析 `?interval=` 原始值：在 allowed 列表内 → 对应周期；
 * null / 空串 / 不在列表（含大小写不符，如 '1m'、'4H'）→ null（调用方忽略走默认）。
 */
export function parseIntervalParam(
  raw: string | null | undefined,
  allowed: ReadonlyArray<CandleInterval>,
): CandleInterval | null {
  if (raw == null || raw === '') return null;
  return (allowed as readonly string[]).includes(raw) ? (raw as CandleInterval) : null;
}
