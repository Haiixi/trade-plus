import { apiFetch } from '../../shared/http';
import type {
  CreateStrategyBody,
  Signal,
  StrategyDetail,
  StrategySummary,
  UpdateStrategyExecutionBody,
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

export async function updateStrategyExecution(
  publicId: string,
  body: UpdateStrategyExecutionBody,
): Promise<StrategyDetail> {
  return apiFetch(`/api/v1/strategies/${encodeURIComponent(publicId)}/execution`, {
    method: 'PUT',
    body: JSON.stringify(body),
  });
}

export async function fetchSignals(publicId: string, limit = 100): Promise<Signal[]> {
  const q = new URLSearchParams({ limit: String(limit) });
  const res = await apiFetch<{ items: Signal[] }>(
    `/api/v1/strategies/${encodeURIComponent(publicId)}/signals?${q}`,
  );
  return res.items;
}
