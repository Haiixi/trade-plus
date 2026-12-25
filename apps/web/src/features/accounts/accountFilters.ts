/**
 * 账户列表筛选 / 排序 / 分页的纯函数模块（需求 §4.5 列表 + 主会话任务 A）：
 * - 筛选与分页状态存 URL（与 features/alerts/alertFilters.ts 同一套做法）；
 * - 旧后端降级：新字段缺失时按默认值处理（category 缺省 OWN、status 缺省 ACTIVE、
 *   mode 缺省 PAPER），筛选与排序不能因此报错；
 * - 不依赖 DOM / React，可被 `node --experimental-strip-types --test` 直接加载。
 */

import type { AccountCategory, AccountMode, AccountOptions, AccountStatus, VenueOption } from './types';

export type AccountFilterCategory = '' | AccountCategory;
export type AccountFilterMode = '' | AccountMode;
export type AccountFilterStatus = '' | AccountStatus;
/** 排序键：创建时间（默认）/ 权益；权益缺失的账户始终排最后。 */
export type AccountSortKey = 'createdAt' | 'equity';
export type AccountSortDir = 'asc' | 'desc';

/** 筛选状态（分页 page / size 另存，见 readAccountPagination）。q = 名称关键字。 */
export type AccountFilters = {
  q: string;
  category: AccountFilterCategory;
  mode: AccountFilterMode;
  status: AccountFilterStatus;
  sort: AccountSortKey;
  dir: AccountSortDir;
};

export type AccountPagination = { page: number; size: number };

export const DEFAULT_ACCOUNT_PAGE_SIZE = 20;
export const ACCOUNT_PAGE_SIZES: readonly number[] = [20, 50, 100];

export const DEFAULT_ACCOUNT_FILTERS: AccountFilters = {
  q: '',
  category: '',
  mode: '',
  status: '',
  sort: 'createdAt',
  dir: 'desc',
};

const CATEGORY_VALUES: readonly AccountFilterCategory[] = ['', 'OWN', 'CRYPTO', 'A_SHARE'];
const MODE_VALUES: readonly AccountFilterMode[] = ['', 'PAPER', 'LIVE'];
const STATUS_VALUES: readonly AccountFilterStatus[] = ['', 'ACTIVE', 'FROZEN'];
const SORT_VALUES: readonly AccountSortKey[] = ['createdAt', 'equity'];

/** URL 里只接受白名单内的枚举值，非法值回退默认。 */
function pick<T extends string>(raw: string | null, allowed: readonly T[], fallback: T): T {
  return raw !== null && (allowed as readonly string[]).includes(raw) ? (raw as T) : fallback;
}

/** URL → 筛选状态；缺省键取默认值（与 accountFiltersToSearchParams 往返一致）。 */
export function readAccountFilters(searchParams: URLSearchParams): AccountFilters {
  const sort = pick(searchParams.get('sort'), SORT_VALUES, 'createdAt');
  return {
    q: searchParams.get('q') ?? '',
    category: pick(searchParams.get('category'), CATEGORY_VALUES, ''),
    mode: pick(searchParams.get('mode'), MODE_VALUES, ''),
    status: pick(searchParams.get('status'), STATUS_VALUES, ''),
    sort,
    // 创建时间只提供默认倒序；权益支持高→低 / 低→高
    dir: sort === 'equity' && searchParams.get('dir') === 'asc' ? 'asc' : 'desc',
  };
}

/** URL → 分页；page 只接受非负整数（0 起），size 只接受 20 / 50 / 100。 */
export function readAccountPagination(searchParams: URLSearchParams): AccountPagination {
  const rawPage = Number.parseInt(searchParams.get('page') ?? '', 10);
  const page = Number.isInteger(rawPage) && rawPage > 0 ? rawPage : 0;
  const rawSize = Number.parseInt(searchParams.get('size') ?? '', 10);
  const size = ACCOUNT_PAGE_SIZES.includes(rawSize) ? rawSize : DEFAULT_ACCOUNT_PAGE_SIZE;
  return { page, size };
}

/**
 * 筛选 + 分页 → URL；默认值不写入，保持 URL 短小可分享。
 * 不包含 ac / account / tab 等既有参数——调用方把它们合回 URL。
 */
export function accountFiltersToSearchParams(
  filters: AccountFilters,
  page: number,
  size: number,
): URLSearchParams {
  const params = new URLSearchParams();
  if (filters.q) params.set('q', filters.q);
  if (filters.category) params.set('category', filters.category);
  if (filters.mode) params.set('mode', filters.mode);
  if (filters.status) params.set('status', filters.status);
  if (filters.sort === 'equity') {
    params.set('sort', 'equity');
    if (filters.dir === 'asc') params.set('dir', 'asc');
  }
  if (page > 0) params.set('page', String(page));
  if (size !== DEFAULT_ACCOUNT_PAGE_SIZE) params.set('size', String(size));
  return params;
}

/** 参与筛选的单条账户形状（paper AccountSummary / AccountView 都满足）。 */
export type FilterableAccount = {
  publicId: string;
  name?: string | null;
  mode?: AccountMode | null;
  category?: AccountCategory | null;
  status?: AccountStatus | null;
};

/** 旧后端降级默认值：类别缺省自有账户。 */
export function accountCategoryOf(account: { category?: AccountCategory | null }): AccountCategory {
  return account.category ?? 'OWN';
}

/** 旧后端降级默认值：状态缺省正常。 */
export function accountStatusOf(account: { status?: AccountStatus | null }): AccountStatus {
  return account.status ?? 'ACTIVE';
}

/** 旧后端降级默认值：模式缺省模拟。 */
export function accountModeOf(account: { mode?: AccountMode | null }): AccountMode {
  return account.mode ?? 'PAPER';
}

function matchesOne(account: FilterableAccount, filters: AccountFilters): boolean {
  const q = filters.q.trim().toLowerCase();
  if (q) {
    const haystack = `${account.name ?? ''} ${account.publicId}`.toLowerCase();
    if (!haystack.includes(q)) return false;
  }
  if (filters.category && accountCategoryOf(account) !== filters.category) return false;
  if (filters.mode && accountModeOf(account) !== filters.mode) return false;
  if (filters.status && accountStatusOf(account) !== filters.status) return false;
  return true;
}

/** 单条账户是否命中筛选（深链账户被挡住时，调用方据此清掉筛选）。 */
export function matchesAccountFilters(account: FilterableAccount, filters: AccountFilters): boolean {
  return matchesOne(account, filters);
}

/** 过滤：关键字（名称 / publicId）+ 类别 + 模式 + 状态。 */
export function filterAccounts<T extends FilterableAccount>(
  list: readonly T[],
  filters: AccountFilters,
): T[] {
  return list.filter((a) => matchesOne(a, filters));
}

/** 参与排序的账户形状：创建时间 + 权益（旧后端没有 equity，按缺失处理）。 */
export type SortableAccount = {
  createdAt?: string | null;
  equity?: string | null;
};

/**
 * 排序：
 * - createdAt（默认，倒序）：缺失或非法的条目始终排最后；
 * - equity：按数值排序，缺失 / 非法始终排最后（升序降序都一样），同值保持原顺序。
 */
export function sortAccounts<T extends SortableAccount>(
  list: readonly T[],
  sort: AccountSortKey = 'createdAt',
  dir: AccountSortDir = 'desc',
): T[] {
  const time = (iso: string | null | undefined): number | null => {
    if (!iso) return null;
    const t = new Date(iso).getTime();
    return Number.isNaN(t) ? null : t;
  };
  const equity = (raw: string | null | undefined): number | null => {
    if (raw == null || raw === '') return null;
    const n = Number(raw);
    return Number.isFinite(n) ? n : null;
  };
  const entries = list.map((item, index) => ({
    item,
    index,
    createdAt: time(item.createdAt),
    equity: equity(item.equity),
  }));
  entries.sort((a, b) => {
    if (sort === 'equity') {
      if (a.equity == null || b.equity == null) {
        if (a.equity == null && b.equity == null) return a.index - b.index;
        return a.equity == null ? 1 : -1;
      }
      return (dir === 'asc' ? a.equity - b.equity : b.equity - a.equity) || a.index - b.index;
    }
    if (a.createdAt == null || b.createdAt == null) {
      if (a.createdAt == null && b.createdAt == null) return a.index - b.index;
      return a.createdAt == null ? 1 : -1;
    }
    return (dir === 'asc' ? a.createdAt - b.createdAt : b.createdAt - a.createdAt) || a.index - b.index;
  });
  return entries.map((entry) => entry.item);
}

export type AccountPageResult<T> = {
  items: T[];
  total: number;
  /** 总页数；空列表为 0。 */
  pages: number;
  /** 夹紧到有效范围后的页码（越界请求回退到最后一页 / 第 0 页）。 */
  page: number;
  size: number;
};

/** 分页：page 越界时夹紧到有效范围（筛选变严后旧页码可能超界）。 */
export function paginateAccounts<T>(list: readonly T[], page: number, size: number): AccountPageResult<T> {
  const total = list.length;
  const safeSize = size > 0 ? size : DEFAULT_ACCOUNT_PAGE_SIZE;
  const pages = Math.ceil(total / safeSize);
  const safePage = pages > 0 ? Math.min(Math.max(page, 0), pages - 1) : 0;
  const start = safePage * safeSize;
  return {
    items: list.slice(start, start + safeSize),
    total,
    pages,
    page: safePage,
    size: safeSize,
  };
}

/** 是否有任一筛选生效（分页不算）；用于「清除筛选」按钮的显隐。 */
export function hasActiveAccountFilters(filters: AccountFilters): boolean {
  return Boolean(filters.q.trim() || filters.category || filters.mode || filters.status);
}

/** 按交易所代码查 options.venues 条目；找不到返回 null。 */
export function venueOptionOf(options: AccountOptions, venue: string): VenueOption | null {
  return options.venues.find((v) => v.venue === venue) ?? null;
}

/**
 * 该交易所是否需要 Passphrase：优先用后端 options 的 requiresPassphrase；
 * options 里没有该交易所时按已知规则兜底（深币 / OKX 系需要，币安不需要）。
 */
export function venueRequiresPassphrase(options: AccountOptions, venue: string): boolean {
  const option = venueOptionOf(options, venue);
  if (option) return option.requiresPassphrase;
  return venue === 'DEEPCOIN' || venue.startsWith('OKX');
}

/**
 * 新建实盘账户「复用已有连接」（需求 §2.4 / Q-8）：
 * 从当前用户的交易所连接里筛出与所选交易所相同 venue 的连接。
 * venue 比较大小写不敏感、去首尾空白；venue 为空返回空列表。
 */
export function reusableConnections<T extends { venue?: string | null }>(
  connections: readonly T[],
  venue: string,
): T[] {
  const target = venue.trim().toUpperCase();
  if (!target) return [];
  return connections.filter((c) => (c.venue ?? '').trim().toUpperCase() === target);
}
