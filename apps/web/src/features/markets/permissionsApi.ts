import { apiFetch } from '../../shared/http';

/** 入场权限可观测视图（B30）：当前用户可见策略的最新权限状态。 */
export type PermissionStateView = {
  ownerKey: string;
  strategyId: number | null;
  strategyPublicId: string | null;
  strategyName: string | null;
  bookId: number | null;
  instrumentId: string;
  interval: string;
  state: string;
  allowLong: boolean;
  allowShort: boolean;
  sizeMultiplier: string;
  reason: string | null;
  checks: Record<string, unknown>[];
  previousState: string | null;
  transitionCount: number;
  changedAt: string;
  updatedAt: string;
};

type PermissionStateList = { items: PermissionStateView[] };

export async function fetchPermissionStates(
  instrumentId: string,
  interval: string,
): Promise<PermissionStateView[]> {
  const query = new URLSearchParams({ instrumentId, interval });
  const body = await apiFetch<PermissionStateList>(
    `/api/v1/permission-states?${query.toString()}`,
  );
  return body.items;
}
