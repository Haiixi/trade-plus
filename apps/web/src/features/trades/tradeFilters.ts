/**
 * 交易列表筛选 / 分页的纯函数模块（需求 §5.7 + 主会话任务 D）：
 * - 筛选与分页状态存 URL（与 features/accounts/accountFilters.ts 同一套做法）：
 *   往返一致、默认值不写入、白名单校验非法值回退默认；
 * - 深链参数 task（明细）/ new（新建弹窗）由页面单独读写，不进本模块；
 * - 不依赖 DOM / React，可被 `node --experimental-strip-types --test` 直接加载。
 */

import type { TradeStatus } from './types';

export type TradeFilterStatus = '' | TradeStatus;
export type TradeFilterMode = '' | 'PAPER' | 'LIVE';
export type TradeFilterOrigin = '' | 'MANUAL' | 'IMPORTED';
/** archived：缺省 false 只看未归档；true 只看已归档；all 全部（与后端一致）。 */
export type TradeFilterArchived = 'false' | 'true' | 'all';
/** 列表排序键：空串 = 后端默认（创建时间倒序）；其余下推 from/to/sort/dir。 */
export type TradeSortKey = '' | 'createdAt' | 'totalPnl' | 'todayPnl' | 'winRate' | 'name';
export type TradeSortDir = 'asc' | 'desc';

/** 筛选状态（分页 page / size 另存，见 readTradePagination）。q = 名称关键字。 */
export type TradeFilters = {
  status: TradeFilterStatus;
  accountPublicId: string;
  strategyPublicId: string;
  interval: string;
  instrumentId: string;
  mode: TradeFilterMode;
  origin: TradeFilterOrigin;
  archived: TradeFilterArchived;
  q: string;
  /** 创建日期范围（yyyy-MM-dd，含首尾）；空串 = 不限。 */
  from: string;
  to: string;
  sort: TradeSortKey;
  dir: TradeSortDir;
};

export type TradePagination = { page: number; size: number };

export const DEFAULT_TRADE_PAGE_SIZE = 20;
export const TRADE_PAGE_SIZES: readonly number[] = [20, 50, 100];

export const DEFAULT_TRADE_FILTERS: TradeFilters = {
  status: '',
  accountPublicId: '',
  strategyPublicId: '',
  interval: '',
  instrumentId: '',
  mode: '',
  origin: '',
  archived: 'false',
  q: '',
  from: '',
  to: '',
  sort: '',
  dir: 'desc',
};

const STATUS_VALUES: readonly TradeFilterStatus[] = ['', 'OFF', 'RUNNING', 'PAUSED', 'SHADOW'];
const MODE_VALUES: readonly TradeFilterMode[] = ['', 'PAPER', 'LIVE'];
const ORIGIN_VALUES: readonly TradeFilterOrigin[] = ['', 'MANUAL', 'IMPORTED'];
const ARCHIVED_VALUES: readonly TradeFilterArchived[] = ['false', 'true', 'all'];
const SORT_VALUES: readonly TradeSortKey[] = [
  '',
  'createdAt',
  'totalPnl',
  'todayPnl',
  'winRate',
  'name',
];
/** 周期白名单（与后端 ExecutionConfigFactory.SUPPORTED_INTERVALS 一致）。 */
export const TRADE_INTERVALS: readonly string[] = [
  '1m',
  '5m',
  '15m',
  '1h',
  '4h',
  '1d',
  '1w',
  '1M',
  '1y',
];

/** URL 里只接受白名单内的枚举值，非法值回退默认。 */
function pick<T extends string>(raw: string | null, allowed: readonly T[], fallback: T): T {
  return raw !== null && (allowed as readonly string[]).includes(raw) ? (raw as T) : fallback;
}

/** yyyy-MM-dd 且真实存在（拒绝 2026-02-31）；否则空串。 */
export function readDateParam(raw: string | null): string {
  if (!raw || !/^\d{4}-\d{2}-\d{2}$/.test(raw)) return '';
  const [y, m, d] = raw.split('-').map(Number);
  const date = new Date(Date.UTC(y, m - 1, d));
  return date.getUTCFullYear() === y &&
    date.getUTCMonth() === m - 1 &&
    date.getUTCDate() === d
    ? raw
    : '';
}

/** URL → 筛选状态；缺省键取默认值（与 tradeFiltersToSearchParams 往返一致）。 */
export function readTradeFilters(searchParams: URLSearchParams): TradeFilters {
  const sort = pick(searchParams.get('sort'), SORT_VALUES, '');
  return {
    status: pick(searchParams.get('status'), STATUS_VALUES, ''),
    accountPublicId: searchParams.get('accountPublicId') ?? '',
    strategyPublicId: searchParams.get('strategyPublicId') ?? '',
    interval: pick(searchParams.get('interval'), TRADE_INTERVALS, ''),
    instrumentId: searchParams.get('instrumentId') ?? '',
    mode: pick(searchParams.get('mode'), MODE_VALUES, ''),
    origin: pick(searchParams.get('origin'), ORIGIN_VALUES, ''),
    archived: pick(searchParams.get('archived'), ARCHIVED_VALUES, 'false'),
    q: searchParams.get('q') ?? '',
    from: readDateParam(searchParams.get('from')),
    to: readDateParam(searchParams.get('to')),
    sort,
    // 没有排序键时方向没有意义，统一回落 desc，保证 URL 往返一致
    dir: sort && searchParams.get('dir') === 'asc' ? 'asc' : 'desc',
  };
}

/** URL → 分页；page 只接受非负整数（0 起，0 不写入 URL），size 只接受 20 / 50 / 100。 */
export function readTradePagination(searchParams: URLSearchParams): TradePagination {
  const rawPage = Number.parseInt(searchParams.get('page') ?? '', 10);
  const page = Number.isInteger(rawPage) && rawPage > 0 ? rawPage : 0;
  const rawSize = Number.parseInt(searchParams.get('size') ?? '', 10);
  const size = TRADE_PAGE_SIZES.includes(rawSize) ? rawSize : DEFAULT_TRADE_PAGE_SIZE;
  return { page, size };
}

/**
 * 筛选 + 分页 → URL；默认值不写入，保持 URL 短小可分享。
 * 深链参数 task / new 不在本模块职责内——调用方需要保留时自行合回。
 */
export function tradeFiltersToSearchParams(
  filters: TradeFilters,
  page: number,
  size: number,
): URLSearchParams {
  const params = new URLSearchParams();
  if (filters.status) params.set('status', filters.status);
  if (filters.accountPublicId) params.set('accountPublicId', filters.accountPublicId);
  if (filters.strategyPublicId) params.set('strategyPublicId', filters.strategyPublicId);
  if (filters.interval) params.set('interval', filters.interval);
  if (filters.instrumentId) params.set('instrumentId', filters.instrumentId);
  if (filters.mode) params.set('mode', filters.mode);
  if (filters.origin) params.set('origin', filters.origin);
  if (filters.archived !== 'false') params.set('archived', filters.archived);
  if (filters.q) params.set('q', filters.q);
  if (filters.from) params.set('from', filters.from);
  if (filters.to) params.set('to', filters.to);
  if (filters.sort) params.set('sort', filters.sort);
  if (filters.sort && filters.dir === 'asc') params.set('dir', 'asc');
  if (page > 0) params.set('page', String(page));
  if (size !== DEFAULT_TRADE_PAGE_SIZE) params.set('size', String(size));
  return params;
}

/**
 * 筛选 + 分页 → 后端查询参数（GET /api/v1/trade-tasks）。
 * 空值不传；archived 只在非默认（true / all）时传——缺省即 false。
 */
export function buildTradeQuery(
  filters: TradeFilters,
  page: number,
  size: number,
): Record<string, string | number | undefined> {
  const q = filters.q.trim();
  return {
    ...(filters.status ? { status: filters.status } : {}),
    ...(filters.accountPublicId ? { accountPublicId: filters.accountPublicId } : {}),
    ...(filters.strategyPublicId ? { strategyPublicId: filters.strategyPublicId } : {}),
    ...(filters.interval ? { interval: filters.interval } : {}),
    ...(filters.instrumentId.trim() ? { instrumentId: filters.instrumentId.trim() } : {}),
    ...(filters.mode ? { mode: filters.mode } : {}),
    ...(filters.origin ? { origin: filters.origin } : {}),
    ...(filters.archived !== 'false' ? { archived: filters.archived } : {}),
    ...(q ? { q } : {}),
    ...(filters.from ? { from: filters.from } : {}),
    ...(filters.to ? { to: filters.to } : {}),
    ...(filters.sort ? { sort: filters.sort, dir: filters.dir } : {}),
    ...(page > 0 ? { page } : {}),
    ...(size !== DEFAULT_TRADE_PAGE_SIZE ? { size } : {}),
  };
}

/** 是否有任一筛选生效（分页不算）；用于「清除筛选」按钮的显隐。 */
export function hasActiveTradeFilters(filters: TradeFilters): boolean {
  return Boolean(
    filters.status ||
      filters.accountPublicId ||
      filters.strategyPublicId ||
      filters.interval ||
      filters.instrumentId.trim() ||
      filters.mode ||
      filters.origin ||
      filters.q.trim() ||
      filters.archived !== 'false' ||
      filters.from ||
      filters.to ||
      filters.sort,
  );
}
