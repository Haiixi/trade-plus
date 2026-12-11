import { apiFetch } from '../../shared/http';

/**
 * 后端信号接口客户端（B37）：`GET /api/v1/signals`。
 *
 * 返回当前用户自己的策略与策略组合在该标的、该周期产生的信号，按时间倒序（后端口径）。
 * `barTime` 是 K 线开盘时间，与周期对齐，可直接作为图表标记的时间。
 * 自定义策略的 `payload` 可能没有 `thesis`，页面必须降级显示。
 */

export type MarketSignal = {
  id: number;
  strategyPublicId: string | null;
  bookPublicId: string | null;
  sourceName: string;
  instrumentId: string;
  interval: string;
  side: 'BUY' | 'SELL' | string;
  strength: string;
  barTime: string;
  payload: Record<string, unknown> | null;
  createdAt: string;
};

export type MarketSignalList = {
  items: MarketSignal[];
};

/** 信号列表查询：limit 默认 200（与后端契约一致）。 */
export async function fetchMarketSignals(opts: {
  instrumentId: string;
  interval: string;
  limit?: number;
}): Promise<MarketSignalList> {
  const sp = new URLSearchParams();
  sp.set('instrumentId', opts.instrumentId);
  sp.set('interval', opts.interval);
  sp.set('limit', String(opts.limit ?? 200));
  return apiFetch(`/api/v1/signals?${sp.toString()}`);
}
