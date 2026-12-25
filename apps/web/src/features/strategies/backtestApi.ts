import { apiFetch } from '../../shared/http';
import type {
  BacktestComparison,
  BacktestJob,
  BacktestResult,
  CompareBacktestBody,
  CreateBacktestBody,
  EquityPoint,
} from './backtestTypes';

export async function createBacktest(body: CreateBacktestBody): Promise<BacktestJob> {
  return apiFetch('/api/v1/backtests', {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

/** B42：一次创建纯趋势 / 纯 SMC / 趋势+SMC 三组对照回测。 */
export async function createBacktestComparison(
  body: CompareBacktestBody,
): Promise<BacktestComparison> {
  return apiFetch('/api/v1/backtests/compare', {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

export async function fetchBacktests(status?: string): Promise<BacktestJob[]> {
  const q = status ? `?status=${encodeURIComponent(status)}` : '';
  const res = await apiFetch<{ items: BacktestJob[] }>(`/api/v1/backtests${q}`);
  return res.items;
}

export async function fetchBacktest(publicId: string): Promise<BacktestJob> {
  return apiFetch(`/api/v1/backtests/${encodeURIComponent(publicId)}`);
}

export async function cancelBacktest(publicId: string): Promise<BacktestJob> {
  return apiFetch(`/api/v1/backtests/${encodeURIComponent(publicId)}/cancel`, {
    method: 'POST',
  });
}

export async function fetchBacktestResult(publicId: string): Promise<BacktestResult> {
  return apiFetch(`/api/v1/backtests/${encodeURIComponent(publicId)}/result`);
}

export async function fetchBacktestEquity(
  publicId: string,
  limit = 5000,
): Promise<EquityPoint[]> {
  const q = new URLSearchParams({ limit: String(limit) });
  const res = await apiFetch<{ items: EquityPoint[] }>(
    `/api/v1/backtests/${encodeURIComponent(publicId)}/equity?${q}`,
  );
  return res.items;
}
