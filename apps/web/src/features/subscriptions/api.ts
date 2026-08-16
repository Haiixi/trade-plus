import { apiFetch } from '../../shared/http';
import type {
  CreateSubscriptionBody,
  PatchSubscriptionBody,
  StrategySubscription,
  UpdateSubscriptionExecutionBody,
} from './types';

export async function fetchSubscriptions(
  strategyPublicId?: string,
): Promise<StrategySubscription[]> {
  const q = strategyPublicId
    ? `?strategyPublicId=${encodeURIComponent(strategyPublicId)}`
    : '';
  const res = await apiFetch<{ items: StrategySubscription[] }>(
    `/api/v1/strategy-subscriptions${q}`,
  );
  return res.items;
}

export async function createSubscription(
  body: CreateSubscriptionBody,
): Promise<StrategySubscription> {
  return apiFetch('/api/v1/strategy-subscriptions', {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

export async function patchSubscription(
  publicId: string,
  body: PatchSubscriptionBody,
): Promise<StrategySubscription> {
  return apiFetch(`/api/v1/strategy-subscriptions/${encodeURIComponent(publicId)}`, {
    method: 'PATCH',
    body: JSON.stringify(body),
  });
}

export async function updateSubscriptionExecution(
  publicId: string,
  body: UpdateSubscriptionExecutionBody,
): Promise<StrategySubscription> {
  return apiFetch(
    `/api/v1/strategy-subscriptions/${encodeURIComponent(publicId)}/execution`,
    {
      method: 'PUT',
      body: JSON.stringify(body),
    },
  );
}

export async function deleteSubscription(publicId: string): Promise<void> {
  await apiFetch(`/api/v1/strategy-subscriptions/${encodeURIComponent(publicId)}`, {
    method: 'DELETE',
  });
}
