import { apiFetch } from '../../shared/http';
import type {
  AccountDetail,
  AccountRisk,
  AccountStats,
  AccountSummary,
  ClosePositionBody,
  CreateAccountBody,
  CreateOrderBody,
  Order,
  PaperAuditList,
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
): Promise<AccountRisk> {
  return apiFetch(`/api/v1/paper/accounts/${encodeURIComponent(publicId)}/risk`, {
    method: 'PUT',
    body: JSON.stringify(body),
  });
}

export async function deleteAccount(
  publicId: string,
  opts: { force?: boolean } = {},
): Promise<void> {
  // force=true：连同持仓删除账户（仅测试账户，需求 §16.6）。
  const suffix = opts.force ? '?force=true' : '';
  await apiFetch(`/api/v1/paper/accounts/${encodeURIComponent(publicId)}${suffix}`, {
    method: 'DELETE',
  });
}

/** 标记 / 取消测试账户标记；返回更新后的账户详情。 */
export async function setTestAccount(
  publicId: string,
  testAccount: boolean,
): Promise<AccountDetail> {
  return apiFetch(`/api/v1/paper/accounts/${encodeURIComponent(publicId)}/test-account`, {
    method: 'PUT',
    body: JSON.stringify({ testAccount }),
  });
}

/** 平仓：提交 NEW 平仓单，由撮合引擎异步成交后持仓消失。instrumentId 含冒号，必须编码。 */
export async function closePosition(
  publicId: string,
  instrumentId: string,
  body: ClosePositionBody = {},
): Promise<Order> {
  return apiFetch(
    `/api/v1/paper/accounts/${encodeURIComponent(publicId)}/positions/${encodeURIComponent(
      instrumentId,
    )}/close`,
    {
      method: 'POST',
      body: JSON.stringify(body),
    },
  );
}

/**
 * 强制删除单条持仓记录（仅测试账户，不结算现金）。
 * 同一标的可多空并存：direction / allocationPublicId 有值时作为查询参数传给后端定位具体持仓。
 */
export async function forceDeletePosition(
  publicId: string,
  instrumentId: string,
  opts: { direction?: string; allocationPublicId?: string | null } = {},
): Promise<void> {
  const q = new URLSearchParams();
  if (opts.direction) q.set('direction', opts.direction);
  if (opts.allocationPublicId) q.set('allocationPublicId', opts.allocationPublicId);
  const suffix = q.size > 0 ? `?${q}` : '';
  await apiFetch(
    `/api/v1/paper/accounts/${encodeURIComponent(publicId)}/positions/${encodeURIComponent(
      instrumentId,
    )}${suffix}`,
    { method: 'DELETE' },
  );
}

/**
 * 当前用户的模拟盘操作审计，按时间倒序（走查 X5）：
 * accountPublicId 可选，不传时返回全部账户的记录（含已删除账户，条目带 accountName 快照）。
 */
export async function fetchPaperAudits(
  accountPublicId?: string,
  page = 0,
  size = 20,
): Promise<PaperAuditList> {
  const q = new URLSearchParams({ page: String(page), size: String(size) });
  if (accountPublicId) q.set('accountPublicId', accountPublicId);
  return apiFetch(`/api/v1/paper/audits?${q}`);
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
