import { apiFetch } from '../../shared/http';
import type {
  AccountDetail,
  AccountStats,
  AccountSummary,
  CreateAccountBody,
  CreateOrderBody,
  Order,
  UpdateAccountBody,
  UpdateRiskBody,
} from './types';

export async function fetchAccounts(): Promise<AccountSummary[]> {
  const res = await apiFetch<{ items: AccountSummary[] }>('/api/v1/paper/accounts');
  return res.items;
}

export async function fetchAccount(publicId: string): Promise<AccountDetail> {
  return apiFetch(`/api/v1/paper/accounts/${encodeURIComponent(publicId)}`);
}

export async function fetchAccountStats(publicId: string): Promise<AccountStats> {
  return apiFetch(`/api/v1/paper/accounts/${encodeURIComponent(publicId)}/stats`);
}

export async function createAccount(body: CreateAccountBody): Promise<AccountDetail> {
  return apiFetch('/api/v1/paper/accounts', {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

export async function updateAccount(
  publicId: string,
  body: UpdateAccountBody,
): Promise<AccountDetail> {
  return apiFetch(`/api/v1/paper/accounts/${encodeURIComponent(publicId)}`, {
    method: 'PATCH',
    body: JSON.stringify(body),
  });
}

export async function updateAccountRisk(
  publicId: string,
  body: UpdateRiskBody,
): Promise<NonNullable<AccountDetail['risk']>> {
  return apiFetch(`/api/v1/paper/accounts/${encodeURIComponent(publicId)}/risk`, {
    method: 'PUT',
    body: JSON.stringify(body),
  });
}

export async function deleteAccount(publicId: string): Promise<void> {
  await apiFetch(`/api/v1/paper/accounts/${encodeURIComponent(publicId)}`, {
    method: 'DELETE',
  });
}

export async function fetchOrders(accountPublicId: string): Promise<Order[]> {
  const q = new URLSearchParams({ accountPublicId });
  const res = await apiFetch<{ items: Order[] }>(`/api/v1/paper/orders?${q}`);
  return res.items;
}

export async function createOrder(body: CreateOrderBody): Promise<Order> {
  return apiFetch('/api/v1/paper/orders', {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

export async function cancelOrder(publicId: string): Promise<Order> {
  return apiFetch(`/api/v1/paper/orders/${encodeURIComponent(publicId)}/cancel`, {
    method: 'POST',
  });
}
