import { apiFetch, apiFetchRaw, apiFetchResponse, ApiError } from '../../shared/http';
import type {
  BatchDisableTradeTasksResult,
  BatchEnableTradeTasksResult,
  CopyTradeTaskResult,
  CreateTradeTaskBody,
  EnableTradeTaskBody,
  EnableTradeTaskResult,
  PatchTradeTaskBody,
  RealExecutionEligibility,
  ResumeByReasonBody,
  ResumeByReasonResponse,
  SubmitIntent,
  TradeDetailPage,
  TradeDetailTab,
  TradeDiagnosis,
  TradeFillItem,
  TradeLogItem,
  TradeOptions,
  TradeOrderItem,
  TradePlanItem,
  TradePositionItem,
  TradeShadowItem,
  TradeSignalItem,
  TradeTaskListResponse,
  TradeTaskView,
} from './types';

/**
 * 交易管理（阶段二）接口封装（/api/v1/trade-tasks）。
 * 判定「后端未升级」：GET /api/v1/trade-tasks/options 返回 404 / 405
 * （isTradeBackendNotUpgraded），与 features/accounts/api.ts 的探测同一套做法。
 * 开启交易用 apiFetchRaw：后端把校验失败（422）当普通响应体返回，不走全局错误体，
 * apiFetch 拿不到它。
 */

const BASE = '/api/v1/trade-tasks';

export async function fetchTradeOptions(): Promise<TradeOptions> {
  return apiFetch<TradeOptions>(`${BASE}/options`);
}

/** 404 / 405 = 后端没有这个接口（未升级）。 */
export function isTradeBackendNotUpgraded(err: unknown): boolean {
  return err instanceof ApiError && (err.status === 404 || err.status === 405);
}

let optionsPromise: Promise<TradeOptions> | null = null;

/**
 * 会话内缓存 options 探测结果（交易页、账户页「关联交易」与三处旧入口都要用）。
 * 失败（含 404）不缓存——后端升级后刷新页面即可进入新模式。
 */
export function loadTradeOptions(): Promise<TradeOptions> {
  if (!optionsPromise) {
    optionsPromise = fetchTradeOptions().catch((err: unknown) => {
      optionsPromise = null;
      throw err;
    });
  }
  return optionsPromise;
}

/** GET /api/v1/trade-tasks：筛选 + 分页（query 由 tradeFilters.buildTradeQuery 组装）。 */
export async function fetchTradeTasks(
  query: Record<string, string | number | undefined>,
): Promise<TradeTaskListResponse> {
  const sp = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value === undefined || value === '') continue;
    sp.set(key, String(value));
  }
  const suffix = sp.toString() ? `?${sp.toString()}` : '';
  return apiFetch<TradeTaskListResponse>(`${BASE}${suffix}`);
}

/** GET /api/v1/trade-tasks/{publicId}。 */
export async function fetchTradeTask(publicId: string): Promise<TradeTaskView> {
  return apiFetch<TradeTaskView>(`${BASE}/${encodeURIComponent(publicId)}`);
}

/** GET /{publicId}/diagnosis：运行诊断（需求 §5.8 / T9）。 */
export async function fetchTradeDiagnosis(publicId: string): Promise<TradeDiagnosis> {
  return apiFetch<TradeDiagnosis>(`${BASE}/${encodeURIComponent(publicId)}/diagnosis`);
}

/** POST /{publicId}/backtest：用交易参数创建回测（需求 §5.6 / T12）。 */
export async function createTradeBacktest(publicId: string): Promise<{
  publicId: string;
  strategyPublicId: string | null;
  status: string;
}> {
  return apiFetch(`${BASE}/${encodeURIComponent(publicId)}/backtest`, { method: 'POST' });
}

/** POST /disable-batch：批量关闭（逐条执行，失败不影响其它）。 */
export async function disableTradeTasksBatch(
  publicIds: string[],
  closePositions = false,
): Promise<BatchDisableTradeTasksResult> {
  return apiFetch<BatchDisableTradeTasksResult>(`${BASE}/disable-batch`, {
    method: 'POST',
    body: JSON.stringify({ publicIds, closePositions }),
  });
}

/** POST /enable-batch：批量开启（逐条校验，返回逐项失败原因）。 */
export async function enableTradeTasksBatch(
  publicIds: string[],
  acknowledgedRisk = false,
): Promise<BatchEnableTradeTasksResult> {
  return apiFetch<BatchEnableTradeTasksResult>(`${BASE}/enable-batch`, {
    method: 'POST',
    body: JSON.stringify({ publicIds, acknowledgedRisk }),
  });
}

/** GET /{publicId}/export?type=orders|fills|logs：明细 CSV（UTF-8 BOM）。 */
export async function exportTradeCsv(
  publicId: string,
  type: 'orders' | 'fills' | 'logs',
): Promise<Blob> {
  const q = new URLSearchParams({ type });
  const res = await apiFetchResponse(
    `${BASE}/${encodeURIComponent(publicId)}/export?${q}`,
  );
  return res.blob();
}

/** POST /{publicId}/copy：复制到多个标的（T11）。 */
export async function copyTradeTask(
  publicId: string,
  body: { instrumentIds: string[]; interval?: string; amount?: string; namePrefix?: string },
): Promise<CopyTradeTaskResult> {
  return apiFetch<CopyTradeTaskResult>(`${BASE}/${encodeURIComponent(publicId)}/copy`, {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

/** 真实执行资格查询参数（规格 §4.5）：tradeTaskPublicId 与 accountPublicId+instrumentId 二选一。 */
export type RealExecutionEligibilityQuery =
  | { tradeTaskPublicId: string; accountPublicId?: undefined; instrumentId?: undefined; connectionPublicId?: undefined }
  | { tradeTaskPublicId?: undefined; accountPublicId: string; instrumentId: string; connectionPublicId?: string };

/**
 * GET /api/v1/execution/eligibility：真实执行准入资格（界面资格面板 / 开启弹窗）。
 * 新建交易用 accountPublicId + instrumentId (+ connectionPublicId)；编辑 / 已存在交易用 tradeTaskPublicId。
 */
export async function fetchRealExecutionEligibility(
  query: RealExecutionEligibilityQuery,
): Promise<RealExecutionEligibility> {
  const sp = new URLSearchParams();
  if (query.tradeTaskPublicId) sp.set('tradeTaskPublicId', query.tradeTaskPublicId);
  if (query.accountPublicId) sp.set('accountPublicId', query.accountPublicId);
  if (query.instrumentId) sp.set('instrumentId', query.instrumentId);
  if (query.connectionPublicId) sp.set('connectionPublicId', query.connectionPublicId);
  const suffix = sp.toString() ? `?${sp.toString()}` : '';
  return apiFetch<RealExecutionEligibility>(`/api/v1/execution/eligibility${suffix}`);
}

/**
 * GET /api/v1/trade-tasks/{publicId}/submit-intents：本交易真实执行订单意图（按 id 倒序）。
 * 兼容裸数组与 { items } 包装；不返回 raw_last_response。
 */
export async function fetchSubmitIntents(publicId: string): Promise<SubmitIntent[]> {
  const res = await apiFetch<SubmitIntent[] | { items?: SubmitIntent[] }>(
    `${BASE}/${encodeURIComponent(publicId)}/submit-intents`,
  );
  if (Array.isArray(res)) return res;
  return Array.isArray(res?.items) ? res.items : [];
}

/** POST /api/v1/trade-tasks：201 返回视图；默认未开启，不产生任何下单。 */
export async function createTradeTask(body: CreateTradeTaskBody): Promise<TradeTaskView> {
  return apiFetch<TradeTaskView>(BASE, { method: 'POST', body: JSON.stringify(body) });
}

/** PATCH /api/v1/trade-tasks/{publicId}：只发改动的字段。 */
export async function patchTradeTask(
  publicId: string,
  body: PatchTradeTaskBody,
): Promise<TradeTaskView> {
  return apiFetch<TradeTaskView>(`${BASE}/${encodeURIComponent(publicId)}`, {
    method: 'PATCH',
    body: JSON.stringify(body),
  });
}

/**
 * POST /{publicId}/enable：开启 / 恢复。
 * 200 → enabled（附 noticeZh）；422 → validation（failures 逐条）；其它 → error。
 */
export async function enableTradeTask(
  publicId: string,
  body: EnableTradeTaskBody = {},
): Promise<EnableTradeTaskResult> {
  const res = await apiFetchRaw<{
    ok: boolean;
    task: TradeTaskView | null;
    noticeZh?: string | null;
    /** 真实执行开启成功的提示（规格 §4.4 新字段；兼容只回 noticeZh 的实现）。 */
    realNoticeZh?: string | null;
    failures?: { code: string; messageZh: string | null; hintZh: string | null }[];
  }>(`${BASE}/${encodeURIComponent(publicId)}/enable`, {
    method: 'POST',
    body: JSON.stringify(body),
  });
  if (res.ok) {
    return {
      kind: 'enabled',
      task: res.body?.task ?? null,
      noticeZh: res.body?.noticeZh ?? res.body?.realNoticeZh ?? null,
    };
  }
  if (res.status === 422) {
    return {
      kind: 'validation',
      task: res.body?.task ?? null,
      failures: res.body?.failures ?? [],
    };
  }
  return { kind: 'error', status: res.status };
}

/** POST /{publicId}/disable：关闭并停用。closePositions=true 时同时平掉模拟持仓（§5.4 T10）。 */
export async function disableTradeTask(
  publicId: string,
  closePositions = false,
): Promise<TradeTaskView> {
  return apiFetch<TradeTaskView>(`${BASE}/${encodeURIComponent(publicId)}/disable`, {
    method: 'POST',
    body: JSON.stringify({ closePositions }),
  });
}

/** POST /{publicId}/archive：开启中的不能归档（后端 409）。 */
export async function archiveTradeTask(publicId: string): Promise<TradeTaskView> {
  return apiFetch<TradeTaskView>(`${BASE}/${encodeURIComponent(publicId)}/archive`, {
    method: 'POST',
  });
}

/** POST /{publicId}/unarchive。 */
export async function unarchiveTradeTask(publicId: string): Promise<TradeTaskView> {
  return apiFetch<TradeTaskView>(`${BASE}/${encodeURIComponent(publicId)}/unarchive`, {
    method: 'POST',
  });
}

/** DELETE /{publicId}?releaseAllocation=…：204；有运行记录 409。 */
export async function deleteTradeTask(
  publicId: string,
  releaseAllocation: boolean,
): Promise<void> {
  const suffix = releaseAllocation ? '?releaseAllocation=true' : '?releaseAllocation=false';
  await apiFetch(`${BASE}/${encodeURIComponent(publicId)}${suffix}`, { method: 'DELETE' });
}

/** POST /resume-by-reason：Q-7 解冻后批量恢复该账户下因指定原因暂停的交易。 */
export async function resumeTradeTasksByReason(
  body: ResumeByReasonBody,
): Promise<ResumeByReasonResponse> {
  return apiFetch<ResumeByReasonResponse>(`${BASE}/resume-by-reason`, {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

const DETAIL_TAB_PATHS: Record<TradeDetailTab, string> = {
  signals: 'signals',
  plans: 'plans',
  orders: 'orders',
  fills: 'fills',
  positions: 'positions',
  'shadow-orders': 'shadow-orders',
  logs: 'logs',
};

/**
 * 明细页签：GET /{publicId}/{tab}?page&size → { items, page, size, total }。
 * 各页签条目形状不同，调用方按 tab 传入对应的条目类型。
 */
export async function fetchTradeDetailPage<T>(
  publicId: string,
  tab: TradeDetailTab,
  page = 0,
  size = 20,
): Promise<TradeDetailPage<T>> {
  const q = new URLSearchParams({ page: String(page), size: String(size) });
  return apiFetch<TradeDetailPage<T>>(
    `${BASE}/${encodeURIComponent(publicId)}/${DETAIL_TAB_PATHS[tab]}?${q}`,
  );
}

// 便于按页签静态检查条目类型（不参与运行时逻辑）：
export type TradeDetailItemOf = {
  signals: TradeSignalItem;
  plans: TradePlanItem;
  orders: TradeOrderItem;
  fills: TradeFillItem;
  positions: TradePositionItem;
  'shadow-orders': TradeShadowItem;
  logs: TradeLogItem;
};
