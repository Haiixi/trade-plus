import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  ACCOUNT_PAGE_SIZES,
  DEFAULT_ACCOUNT_FILTERS,
  DEFAULT_ACCOUNT_PAGE_SIZE,
  accountCategoryOf,
  accountFiltersToSearchParams,
  accountModeOf,
  accountStatusOf,
  filterAccounts,
  hasActiveAccountFilters,
  matchesAccountFilters,
  paginateAccounts,
  readAccountFilters,
  readAccountPagination,
  reusableConnections,
  sortAccounts,
  type AccountFilters,
} from '../src/features/accounts/accountFilters.ts';

/**
 * 账户列表筛选契约（需求 §4.5 / 任务 A）：
 * - 筛选与分页存 URL，往返一致、默认值不写入；
 * - 旧后端降级：category 缺省 OWN、status 缺省 ACTIVE、mode 缺省 PAPER；
 * - 分页越界夹紧；排序按创建时间倒序、坏时间兜底。
 */

type Row = {
  publicId: string;
  name?: string;
  mode?: 'PAPER' | 'LIVE';
  category?: 'OWN' | 'CRYPTO' | 'A_SHARE';
  status?: 'ACTIVE' | 'FROZEN';
  createdAt?: string;
};

function filled(overrides: Partial<AccountFilters>): AccountFilters {
  return { ...DEFAULT_ACCOUNT_FILTERS, ...overrides };
}

const ROWS: Row[] = [
  { publicId: 'aaa', name: '主账户', category: 'OWN', status: 'ACTIVE', mode: 'PAPER', createdAt: '2026-01-03T00:00:00Z' },
  { publicId: 'bbb', name: '币安实盘', category: 'CRYPTO', status: 'ACTIVE', mode: 'LIVE', createdAt: '2026-01-02T00:00:00Z' },
  { publicId: 'ccc', name: '旧账户', createdAt: '2026-01-01T00:00:00Z' },
  { publicId: 'ddd', name: '冻结户', category: 'CRYPTO', status: 'FROZEN', mode: 'PAPER', createdAt: '2026-01-05T00:00:00Z' },
];

test('URL round trip: filters and pagination map back to the same values', () => {
  const filters = filled({ q: '币安', category: 'CRYPTO', mode: 'LIVE', status: 'FROZEN' });
  const params = accountFiltersToSearchParams(filters, 3, 50);
  assert.deepEqual(readAccountFilters(params), filters);
  assert.deepEqual(readAccountPagination(params), { page: 3, size: 50 });

  // 权益排序（高→低 / 低→高）也要能往返
  const equityDesc = filled({ sort: 'equity', dir: 'desc' });
  const descParams = accountFiltersToSearchParams(equityDesc, 0, 20);
  assert.equal(descParams.get('sort'), 'equity');
  assert.equal(descParams.get('dir'), null);
  assert.deepEqual(readAccountFilters(descParams), equityDesc);

  const equityAsc = filled({ sort: 'equity', dir: 'asc' });
  assert.deepEqual(readAccountFilters(accountFiltersToSearchParams(equityAsc, 0, 20)), equityAsc);
});

test('defaults are not written into the URL', () => {
  const params = accountFiltersToSearchParams(DEFAULT_ACCOUNT_FILTERS, 0, DEFAULT_ACCOUNT_PAGE_SIZE);
  assert.equal(params.toString(), '');
  assert.deepEqual(readAccountFilters(params), DEFAULT_ACCOUNT_FILTERS);
  assert.deepEqual(readAccountPagination(params), { page: 0, size: DEFAULT_ACCOUNT_PAGE_SIZE });
});

test('URL values outside the whitelist fall back to defaults', () => {
  const params = new URLSearchParams(
    'category=BONUS&mode=SIM&status=GONE&page=-2&size=7&sort=profit&dir=up',
  );
  assert.deepEqual(readAccountFilters(params), DEFAULT_ACCOUNT_FILTERS);
  assert.deepEqual(readAccountPagination(params), { page: 0, size: DEFAULT_ACCOUNT_PAGE_SIZE });
});

test('filters combine: keyword + category + mode + status', () => {
  // 关键字命中名称
  assert.deepEqual(filterAccounts(ROWS, filled({ q: '币安' })).map((r) => r.publicId), ['bbb']);
  // 关键字也命中 publicId
  assert.deepEqual(filterAccounts(ROWS, filled({ q: 'AAA' })).map((r) => r.publicId), ['aaa']);
  // 类别 + 模式
  assert.deepEqual(filterAccounts(ROWS, filled({ category: 'CRYPTO', mode: 'PAPER' })).map((r) => r.publicId), ['ddd']);
  // 状态：旧后端无 status 字段的行按 ACTIVE 处理，筛 FROZEN 时被排除
  assert.deepEqual(filterAccounts(ROWS, filled({ status: 'ACTIVE' })).map((r) => r.publicId), ['aaa', 'bbb', 'ccc']);
  assert.deepEqual(filterAccounts(ROWS, filled({ status: 'FROZEN' })).map((r) => r.publicId), ['ddd']);
  // 组合无命中
  assert.equal(filterAccounts(ROWS, filled({ q: '不存在', category: 'A_SHARE' })).length, 0);
});

test('legacy rows default to OWN / ACTIVE / PAPER in filters', () => {
  const legacy = { publicId: 'xxx', name: '存量账户' };
  assert.equal(accountCategoryOf(legacy), 'OWN');
  assert.equal(accountStatusOf(legacy), 'ACTIVE');
  assert.equal(accountModeOf(legacy), 'PAPER');
  assert.equal(matchesAccountFilters(legacy, filled({ category: 'OWN', status: 'ACTIVE', mode: 'PAPER' })), true);
  assert.equal(matchesAccountFilters(legacy, filled({ mode: 'LIVE' })), false);
});

test('pagination clamps out-of-range pages and handles boundaries', () => {
  // 整除边界：5 条 × 每页 2 = 3 页
  const five = Array.from({ length: 5 }, (_, i) => ({ publicId: `r${i}` }));
  assert.deepEqual(paginateAccounts(five, 0, 2), {
    items: [{ publicId: 'r0' }, { publicId: 'r1' }],
    total: 5,
    pages: 3,
    page: 0,
    size: 2,
  });
  assert.equal(paginateAccounts(five, 2, 2).items.length, 1);
  // 越界回退最后一页
  assert.equal(paginateAccounts(five, 9, 2).page, 2);
  assert.equal(paginateAccounts(five, -1, 2).page, 0);
  // 空列表：pages = 0，页码夹到 0
  const empty = paginateAccounts([], 4, 20);
  assert.deepEqual(empty, { items: [], total: 0, pages: 0, page: 0, size: 20 });
  // 非法 size 回退默认每页条数
  assert.equal(paginateAccounts(five, 0, 0).size, DEFAULT_ACCOUNT_PAGE_SIZE);
});

test('sorting is createdAt desc by default, bad timestamps sink to the end', () => {
  const sorted = sortAccounts([
    { publicId: 'bad', createdAt: 'not-a-date' },
    { publicId: 'new', createdAt: '2026-02-01T00:00:00Z' },
    { publicId: 'old', createdAt: '2026-01-01T00:00:00Z' },
    { publicId: 'missing' },
  ]);
  assert.deepEqual(sorted.map((r) => r.publicId), ['new', 'old', 'bad', 'missing']);
  // 相同时间保持原有顺序（稳定排序）
  const same = sortAccounts([
    { publicId: 'a', createdAt: '2026-01-01T00:00:00Z' },
    { publicId: 'b', createdAt: '2026-01-01T00:00:00Z' },
  ]);
  assert.deepEqual(same.map((r) => r.publicId), ['a', 'b']);
});

test('sorting by equity supports both directions and sinks missing values', () => {
  const rows = [
    { publicId: 'mid', equity: '500' },
    { publicId: 'missing' },
    { publicId: 'high', equity: '1200.5' },
    { publicId: 'bad', equity: 'abc' },
    { publicId: 'low', equity: '0' },
  ];
  assert.deepEqual(
    sortAccounts(rows, 'equity', 'desc').map((r) => r.publicId),
    ['high', 'mid', 'low', 'missing', 'bad'],
  );
  assert.deepEqual(
    sortAccounts(rows, 'equity', 'asc').map((r) => r.publicId),
    ['low', 'mid', 'high', 'missing', 'bad'],
  );
});

test('hasActiveAccountFilters ignores pagination and whitespace-only keywords', () => {
  assert.equal(hasActiveAccountFilters(DEFAULT_ACCOUNT_FILTERS), false);
  assert.equal(hasActiveAccountFilters(filled({ q: '   ' })), false);
  assert.equal(hasActiveAccountFilters(filled({ q: 'a' })), true);
  assert.equal(hasActiveAccountFilters(filled({ status: 'FROZEN' })), true);
});

test('page sizes whitelist keeps 20 as the default', () => {
  assert.deepEqual(ACCOUNT_PAGE_SIZES, [20, 50, 100]);
  assert.deepEqual(readAccountPagination(new URLSearchParams('size=50')), { page: 0, size: 50 });
});

test('reusableConnections filters by venue, case-insensitive (Q-8)', () => {
  const connections = [
    { publicId: 'c1', venue: 'DEEPCOIN', label: '深币主用' },
    { publicId: 'c2', venue: 'DEEPCOIN', label: null },
    { publicId: 'c3', venue: 'BINANCE', label: '币安' },
    { publicId: 'c4', venue: 'okx', label: null },
    { publicId: 'c5', venue: '  OKX_DEMO  ', label: null },
  ];
  // 按交易所过滤、不混入其他交易所
  const deepcoin = reusableConnections(connections, 'DEEPCOIN');
  assert.deepEqual(deepcoin.map((c) => c.publicId), ['c1', 'c2']);
  assert.ok(deepcoin.every((c) => c.venue === 'DEEPCOIN'));
  // 大小写不敏感（查询侧小写）
  assert.deepEqual(reusableConnections(connections, 'deepcoin').map((c) => c.publicId), ['c1', 'c2']);
  // 大小写不敏感（连接侧小写 / 带空白）
  assert.deepEqual(reusableConnections(connections, 'OKX').map((c) => c.publicId), ['c4']);
  assert.deepEqual(reusableConnections(connections, 'okx_demo').map((c) => c.publicId), ['c5']);
  // 没有命中 → 空列表
  assert.deepEqual(reusableConnections(connections, 'BYBIT'), []);
  // venue 未选 / 空白 → 空列表
  assert.deepEqual(reusableConnections(connections, ''), []);
  assert.deepEqual(reusableConnections(connections, '   '), []);
  // 连接列表为空 → 空列表
  assert.deepEqual(reusableConnections([], 'DEEPCOIN'), []);
  // venue 缺失（null/undefined）的连接不参与匹配
  assert.deepEqual(reusableConnections([{ publicId: 'x', venue: null }], 'DEEPCOIN'), []);
});
