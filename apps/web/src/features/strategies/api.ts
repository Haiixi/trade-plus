import { apiFetch } from '../../shared/http';
import type {
  CreateStrategyBody,
  LadderState,
  Signal,
  StrategyDetail,
  StrategySummary,
} from './types';

export async function fetchStrategies(): Promise<StrategySummary[]> {
  const res = await apiFetch<{ items: StrategySummary[] }>('/api/v1/strategies');
  return res.items;
}

export async function fetchStrategy(publicId: string): Promise<StrategyDetail> {
  return apiFetch(`/api/v1/strategies/${encodeURIComponent(publicId)}`);
}

export async function createStrategy(body: CreateStrategyBody): Promise<StrategyDetail> {
  return apiFetch('/api/v1/strategies', {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

export async function createStrategyVersion(
  publicId: string,
  sourceText: string,
): Promise<StrategyDetail> {
  return apiFetch(`/api/v1/strategies/${encodeURIComponent(publicId)}/versions`, {
    method: 'POST',
    body: JSON.stringify({ sourceText }),
  });
}

export async function pauseStrategy(publicId: string): Promise<StrategyDetail> {
  return apiFetch(`/api/v1/strategies/${encodeURIComponent(publicId)}/pause`, {
    method: 'POST',
  });
}

export async function resumeStrategy(publicId: string): Promise<StrategyDetail> {
  return apiFetch(`/api/v1/strategies/${encodeURIComponent(publicId)}/resume`, {
    method: 'POST',
  });
}

export async function fetchStrategyLadder(publicId: string): Promise<LadderState> {
  return apiFetch(`/api/v1/strategies/${encodeURIComponent(publicId)}/ladder`);
}

/** 人工确认风险进入 L1；必须 acknowledgedRisk=true，否则后端 400。 */
export async function confirmStrategyLadder(publicId: string): Promise<LadderState> {
  return apiFetch(`/api/v1/strategies/${encodeURIComponent(publicId)}/ladder/confirm`, {
    method: 'POST',
    body: JSON.stringify({ acknowledgedRisk: true }),
  });
}

export async function fetchSignals(publicId: string, limit = 100): Promise<Signal[]> {
  const q = new URLSearchParams({ limit: String(limit) });
  const res = await apiFetch<{ items: Signal[] }>(
    `/api/v1/strategies/${encodeURIComponent(publicId)}/signals?${q}`,
  );
  return res.items;
}

/** 删除策略（级联清理版本/订阅/回测/组合成员/阶梯/信号）。 */
export async function deleteStrategy(publicId: string): Promise<void> {
  await apiFetch(`/api/v1/strategies/${encodeURIComponent(publicId)}`, { method: 'DELETE' });
}