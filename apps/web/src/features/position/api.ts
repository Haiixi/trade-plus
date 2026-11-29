import { apiFetch } from '../../shared/http';
import type {
  Allocation,
  CalculateBody,
  CalculationResult,
  Plan,
  PlanList,
  PlanStatus,
  PrecheckResult,
} from './types';

export async function calculatePosition(body: CalculateBody): Promise<CalculationResult> {
  return apiFetch('/api/v1/position-plans/calculate', {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

export async function savePlan(body: CalculateBody, note?: string): Promise<Plan> {
  return apiFetch('/api/v1/position-plans', {
    method: 'POST',
    body: JSON.stringify({ plan: body, note }),
  });
}

export async function fetchPlans(status?: PlanStatus): Promise<PlanList> {
  const query = status ? `?status=${encodeURIComponent(status)}` : '';
  return apiFetch(`/api/v1/position-plans${query}`);
}

export async function approvePlan(publicId: string): Promise<Plan> {
  return apiFetch(`/api/v1/position-plans/${encodeURIComponent(publicId)}/approve`, {
    method: 'POST',
  });
}

export async function rejectPlan(publicId: string, reason?: string): Promise<Plan> {
  return apiFetch(`/api/v1/position-plans/${encodeURIComponent(publicId)}/reject`, {
    method: 'POST',
    body: JSON.stringify({ reason: reason ?? '' }),
  });
}

export async function deletePlan(publicId: string): Promise<void> {
  return apiFetch(`/api/v1/position-plans/${encodeURIComponent(publicId)}`, {
    method: 'DELETE',
  });
}

export async function fetchAllocation(
  accountPublicId: string,
  leverage?: number,
): Promise<Allocation> {
  const params = new URLSearchParams({ accountPublicId });
  if (leverage != null) {
    params.set('leverage', String(leverage));
  }
  return apiFetch(`/api/v1/positions/allocation?${params.toString()}`);
}

export type PrecheckBody = {
  accountPublicId: string;
  instrumentId: string;
  side: string;
  qty: string;
  entry: string;
  stop?: string;
  leverage?: number;
};

export async function precheck(body: PrecheckBody): Promise<PrecheckResult> {
  return apiFetch('/api/v1/risk/precheck', {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

export async function executePlan(publicId: string, orderToken: string): Promise<Plan> {
  return apiFetch(`/api/v1/position-plans/${encodeURIComponent(publicId)}/execute`, {
    method: 'POST',
    body: JSON.stringify({ orderToken }),
  });
}
