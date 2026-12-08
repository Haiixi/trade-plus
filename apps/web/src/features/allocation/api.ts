import { apiFetch } from '../../shared/http';

export type AllocationItem = {
  publicId: string;
  strategyPublicId: string | null;
  strategyName: string | null;
  allocatedAmount: string;
  usedAmount: string;
  availableAmount: string;
  realizedPnl: string;
  unrealizedPnl: string;
  fees: string;
  equity: string;
  closedTrades: number;
  winCount: number;
  winRate: string | null;
  riskPct: string | null;
  maxPositionNotional: string | null;
  status: 'ACTIVE' | 'PAUSED' | 'CLOSED' | string;
  origin: 'MANUAL' | 'DEFAULT' | string;
  createdAt: string;
  updatedAt: string;
};

export type AccountAllocations = {
  accountPublicId: string;
  accountCash: string;
  totalAllocated: string;
  unallocated: string;
  totalRealizedPnl: string;
  totalUnrealizedPnl: string;
  totalFees: string;
  items: AllocationItem[];
};

export function fetchAllocations(accountPublicId: string): Promise<AccountAllocations> {
  const q = new URLSearchParams({ accountPublicId });
  return apiFetch(`/api/v1/strategy-allocations?${q}`);
}

export function createAllocation(body: {
  accountPublicId: string;
  strategyPublicId: string;
  allocatedAmount: string;
  riskPct?: string | null;
}): Promise<AllocationItem> {
  return apiFetch('/api/v1/strategy-allocations', { method: 'POST', body: JSON.stringify(body) });
}

export function updateAllocation(
  publicId: string,
  body: { allocatedAmount?: string; riskPct?: string | null; status?: string },
): Promise<AllocationItem> {
  return apiFetch(`/api/v1/strategy-allocations/${encodeURIComponent(publicId)}`, {
    method: 'PUT',
    body: JSON.stringify(body),
  });
}

export function deleteAllocation(publicId: string): Promise<void> {
  return apiFetch(`/api/v1/strategy-allocations/${encodeURIComponent(publicId)}`, { method: 'DELETE' });
}
