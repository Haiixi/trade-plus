import { apiFetch } from '../../shared/http';

/**
 * 图表信号（B37）：跨策略读取当前用户可见的后端信号。
 * payload 透传策略输出（`thesis`、`trend_state`、`zone_id`、`permission` 等）。
 */
export type ChartSignal = {
  id: number;
  strategyPublicId: string;
  instrumentId: string;
  interval: string;
  side: 'BUY' | 'SELL' | string;
  strength: string | null;
  barTime: string;
  payload: Record<string, unknown> | null;
  runnerId: string | null;
  createdAt: string;
};

export type ChartSignalList = { items: ChartSignal[] };

export async function fetchChartSignals(
  instrumentId: string,
  interval: string,
  limit = 200,
): Promise<ChartSignal[]> {
  const query = new URLSearchParams({
    instrumentId,
    interval,
    limit: String(Math.max(1, Math.min(limit, 500))),
  });
  const body = await apiFetch<ChartSignalList>(`/api/v1/signals?${query.toString()}`);
  return body.items;
}
