import { apiFetch } from '../../shared/http';
import type {
  Allocation,
  CalculateBody,
  CalculationResult,
  ExecutionMode,
  ExecutionModeKind,
  Plan,
  PlanList,
  PlanStatus,
  PrecheckResult,
  ShadowOrderList,
  ShadowOrderStatus,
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

/**
 * 影子订单列表（需求 §15.3 Q7）：只返回当前用户；status 为空 = 全部；
 * summary 是该用户全量口径，不受 status 过滤影响。
 */
export async function fetchShadowOrders(
  status?: ShadowOrderStatus,
  page = 0,
  size = 20,
): Promise<ShadowOrderList> {
  const params = new URLSearchParams({ page: String(page), size: String(size) });
  if (status) {
    params.set('status', status);
  }
  return apiFetch(`/api/v1/shadow-orders?${params.toString()}`);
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
  period?: string;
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

export async function autoExecutePlan(publicId: string): Promise<Plan> {
  return apiFetch(`/api/v1/position-plans/${encodeURIComponent(publicId)}/auto-execute`, {
    method: 'POST',
  });
}

export async function fetchExecutionMode(
  accountPublicId: string,
  instrumentId: string,
): Promise<ExecutionMode> {
  const params = new URLSearchParams({ accountPublicId, instrumentId });
  return apiFetch(`/api/v1/execution-modes?${params.toString()}`);
}

export type UpdateExecutionModeBody = {
  accountPublicId: string;
  instrumentId?: string;
  mode: ExecutionModeKind;
  maxNotionalPerOrder?: string;
  maxAutoOrdersPerDay?: number;
  acknowledgedRisk?: boolean;
};

export async function updateExecutionMode(body: UpdateExecutionModeBody): Promise<ExecutionMode> {
  return apiFetch('/api/v1/execution-modes', {
    method: 'PUT',
    body: JSON.stringify(body),
  });
}