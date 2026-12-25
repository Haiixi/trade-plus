import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  DEFAULT_TRADE_FILTERS,
  DEFAULT_TRADE_PAGE_SIZE,
  buildTradeQuery,
  hasActiveTradeFilters,
  readDateParam,
  readTradeFilters,
  readTradePagination,
  tradeFiltersToSearchParams,
  TRADE_PAGE_SIZES,
  type TradeFilters,
} from '../src/features/trades/tradeFilters.ts';

/**
 * 交易列表筛选契约（需求 §5.7 / 任务 D、K）：
 * - 筛选与分页存 URL，往返一致、默认值不写入；
 * - 白名单校验：非法枚举值回退默认；
 * - 分页：page 0 起（0 不写入 URL），size 只接受 20 / 50 / 100；
 * - buildTradeQuery：空值不传、archived 只在非默认时传、q 去首尾空白。
 */

function filled(overrides: Partial<TradeFilters>): TradeFilters {
  return { ...DEFAULT_TRADE_FILTERS, ...overrides };
}

test('URL round trip: filters and pagination map back to the same values', () => {
  const filters = filled({
    status: 'RUNNING',
    accountPublicId: 'acc-1',
    strategyPublicId: 'stg-1',
    interval: '1h',
    instrumentId: 'BINANCE:SPOT:BTCUSDT',
    mode: 'LIVE',
    origin: 'IMPORTED',
    archived: 'all',
    q: '币安',
    from: '2026-01-01',
    to: '2026-12-31',
    sort: 'totalPnl',
    dir: 'asc',
  });
  const params = tradeFiltersToSearchParams(filters, 3, 50);
  assert.deepEqual(readTradeFilters(params), filters);
  assert.deepEqual(readTradePagination(params), { page: 3, size: 50 });
});

test('defaults are not written into the URL', () => {
  const params = tradeFiltersToSearchParams(DEFAULT_TRADE_FILTERS, 0, DEFAULT_TRADE_PAGE_SIZE);
  assert.equal(params.toString(), '');
  assert.deepEqual(readTradeFilters(params), DEFAULT_TRADE_FILTERS);
  assert.deepEqual(readTradePagination(params), { page: 0, size: DEFAULT_TRADE_PAGE_SIZE });
});

test('URL values outside the whitelist fall back to defaults', () => {
  const params = new URLSearchParams(
    'status=BONUS&mode=SIM&origin=GIFT&archived=meh&interval=2h&page=-2&size=7'
      + '&from=2026-02-31&to=abc&sort=profit&dir=up',
  );
  assert.deepEqual(readTradeFilters(params), DEFAULT_TRADE_FILTERS);
  assert.deepEqual(readTradePagination(params), { page: 0, size: DEFAULT_TRADE_PAGE_SIZE });
});

test('date range accepts real yyyy-MM-dd values only', () => {
  assert.equal(readDateParam('2026-01-01'), '2026-01-01');
  assert.equal(readDateParam('2024-02-29'), '2024-02-29');
  assert.equal(readDateParam('2026-02-29'), '');
  assert.equal(readDateParam('2026-13-01'), '');
  assert.equal(readDateParam('2026-1-1'), '');
  assert.equal(readDateParam(''), '');
  assert.equal(readDateParam(null), '');
});

test('pagination: page beyond 0 is kept; size accepts 20/50/100 only', () => {
  assert.deepEqual(readTradePagination(new URLSearchParams('page=12&size=100')), {
    page: 12,
    size: 100,
  });
  assert.deepEqual(readTradePagination(new URLSearchParams('page=0')), { page: 0, size: 20 });
  assert.deepEqual(readTradePagination(new URLSearchParams('page=abc')), { page: 0, size: 20 });
  assert.deepEqual(TRADE_PAGE_SIZES, [20, 50, 100]);
});

test('buildTradeQuery omits empty values and default archived', () => {
  assert.deepEqual(buildTradeQuery(DEFAULT_TRADE_FILTERS, 0, DEFAULT_TRADE_PAGE_SIZE), {});
  const query = buildTradeQuery(
    filled({ q: '  主账户  ', archived: 'true', mode: 'PAPER' }),
    2,
    50,
  );
  assert.deepEqual(query, {
    archived: 'true',
    mode: 'PAPER',
    q: '主账户',
    page: 2,
    size: 50,
  });
  // archived=all 显式传给后端（全部 = 已归档 + 未归档）
  const all = buildTradeQuery(filled({ archived: 'all' }), 0, DEFAULT_TRADE_PAGE_SIZE);
  assert.deepEqual(all, { archived: 'all' });
});

test('buildTradeQuery trims the instrument filter', () => {
  const query = buildTradeQuery(filled({ instrumentId: '  CN:SPOT:000001.SZ  ' }), 0, 20);
  assert.deepEqual(query, { instrumentId: 'CN:SPOT:000001.SZ' });
});

test('buildTradeQuery forwards date range and sort direction', () => {
  const query = buildTradeQuery(
    filled({
      from: '2026-01-01',
      to: '2026-01-31',
      sort: 'totalPnl',
      dir: 'asc',
    }),
    0,
    20,
  );
  assert.deepEqual(query, {
    from: '2026-01-01',
    to: '2026-01-31',
    sort: 'totalPnl',
    dir: 'asc',
  });
  // 没有排序键时 sort / dir 都不下推
  const dateOnly = buildTradeQuery(filled({ from: '2026-01-01', dir: 'asc' }), 0, 20);
  assert.deepEqual(dateOnly, { from: '2026-01-01' });
});

test('hasActiveTradeFilters ignores pagination and counts archived=non-default', () => {
  assert.equal(hasActiveTradeFilters(DEFAULT_TRADE_FILTERS), false);
  assert.equal(hasActiveTradeFilters(filled({ status: 'PAUSED' })), true);
  assert.equal(hasActiveTradeFilters(filled({ q: ' x ' })), true);
  assert.equal(hasActiveTradeFilters(filled({ instrumentId: 'X' })), true);
  assert.equal(hasActiveTradeFilters(filled({ archived: 'true' })), true);
  assert.equal(hasActiveTradeFilters(filled({ archived: 'all' })), true);
  assert.equal(hasActiveTradeFilters(filled({ from: '2026-01-01' })), true);
  assert.equal(hasActiveTradeFilters(filled({ to: '2026-01-31' })), true);
  assert.equal(hasActiveTradeFilters(filled({ sort: 'totalPnl' })), true);
});
