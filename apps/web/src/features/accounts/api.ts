import { apiFetch, ApiError } from '../../shared/http';
import type {
  AccountOptions,
  AccountView,
  CashLedgerPage,
  CashOperationBody,
  CreateAccountBody,
  FreezeAccountBody,
  FreezeAccountResult,
  PatchAccountBody,
  UpdateAuthorizationBody,
} from './types';

/**
 * 账户管理（阶段一）新接口封装。
 * 判定「后端未升级」：GET /api/v1/accounts/options 返回 404（isBackendNotUpgraded）。
 * 旧后端下降级：页面继续走 /api/v1/paper/* 旧接口，新字段按可选处理。
 */

export async function fetchAccountOptions(): Promise<AccountOptions> {
  return apiFetch<AccountOptions>('/api/v1/accounts/options');
}

/** 404 / 405 = 后端没有这个接口（未升级）。 */
export function isBackendNotUpgraded(err: unknown): boolean {
  return err instanceof ApiError && (err.status === 404 || err.status === 405);
}

let optionsPromise: Promise<AccountOptions> | null = null;

/**
 * 会话内缓存 options 探测结果（账户页与设置页都要用）。
 * 失败（含 404）不缓存——后端升级后刷新页面即可进入新模式。
 */
export function loadAccountOptions(): Promise<AccountOptions> {
  if (!optionsPromise) {
    optionsPromise = fetchAccountOptions().catch((err: unknown) => {
      optionsPromise = null;
      throw err;
    });
  }
  return optionsPromise;
}

/** POST /api/v1/accounts：三步新建（自有 / 币圈）。 */
export async function createAccountV2(body: CreateAccountBody): Promise<AccountView> {
  return apiFetch<AccountView>('/api/v1/accounts', {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

/** GET /api/v1/accounts/{publicId}。 */
export async function fetchAccountView(publicId: string): Promise<AccountView> {
  return apiFetch<AccountView>(`/api/v1/accounts/${encodeURIComponent(publicId)}`);
}

/** PATCH /api/v1/accounts/{publicId}：改名称 / 备注，冻结中也可用。 */
export async function patchAccountView(
  publicId: string,
  body: PatchAccountBody,
): Promise<AccountView> {
  return apiFetch<AccountView>(`/api/v1/accounts/${encodeURIComponent(publicId)}`, {
    method: 'PATCH',
    body: JSON.stringify(body),
  });
}

/** POST /api/v1/accounts/{publicId}/freeze：默认撤销未成交挂单；已冻结 409。 */
export async function freezeAccount(
  publicId: string,
  body: FreezeAccountBody = {},
): Promise<FreezeAccountResult> {
  return apiFetch<FreezeAccountResult>(
    `/api/v1/accounts/${encodeURIComponent(publicId)}/freeze`,
    { method: 'POST', body: JSON.stringify(body) },
  );
}

/** POST /api/v1/accounts/{publicId}/unfreeze：实盘要求授权有效，否则 400。 */
export async function unfreezeAccount(publicId: string): Promise<AccountView> {
  return apiFetch<AccountView>(`/api/v1/accounts/${encodeURIComponent(publicId)}/unfreeze`, {
    method: 'POST',
  });
}

/** POST /api/v1/accounts/{publicId}/cash：入金 / 出金 / 重置；冻结中 400。 */
export async function adjustAccountCash(
  publicId: string,
  body: CashOperationBody,
): Promise<AccountView> {
  return apiFetch<AccountView>(`/api/v1/accounts/${encodeURIComponent(publicId)}/cash`, {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

/** GET /api/v1/accounts/{publicId}/cash-ledger?page=0&size=20。 */
export async function fetchCashLedger(
  publicId: string,
  page = 0,
  size = 20,
): Promise<CashLedgerPage> {
  const q = new URLSearchParams({ page: String(page), size: String(size) });
  return apiFetch<CashLedgerPage>(
    `/api/v1/accounts/${encodeURIComponent(publicId)}/cash-ledger?${q}`,
  );
}

/** PUT /api/v1/accounts/{publicId}/authorization：仅实盘币圈；成功后状态变 PENDING。 */
export async function updateAccountAuthorization(
  publicId: string,
  body: UpdateAuthorizationBody,
): Promise<AccountView> {
  return apiFetch<AccountView>(
    `/api/v1/accounts/${encodeURIComponent(publicId)}/authorization`,
    { method: 'PUT', body: JSON.stringify(body) },
  );
}

/** POST /api/v1/accounts/{publicId}/authorization/verify：深币返回 400（后端给提示文案）。 */
export async function verifyAccountAuthorization(publicId: string): Promise<AccountView> {
  return apiFetch<AccountView>(
    `/api/v1/accounts/${encodeURIComponent(publicId)}/authorization/verify`,
    { method: 'POST' },
  );
}
