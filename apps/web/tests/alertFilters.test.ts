import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  ALERT_PAGE_SIZES,
  DEFAULT_ALERT_FILTERS,
  DEFAULT_PAGE_SIZE,
  applyLegacyExclusive,
  buildAlertLink,
  buildQuery,
  eventsErrorText,
  factDisplayText,
  hasActiveFilters,
  humanizeAlertTitle,
  humanizeEventText,
  readFilters,
  readPagination,
  resolveTimeRange,
  toSearchParams,
  type AlertFilters,
} from '../src/features/alerts/alertFilters.ts';
import { ApiError } from '../src/shared/http/errors.ts';
import type { DictKey } from '../src/shared/i18n';
import type { AlertDetailLink, AlertFact } from '../src/features/alerts/types.ts';

/**
 * 提醒中心筛选契约（需求 §16.7）：
 * - 筛选与分页全部存 URL，往返一致、默认值不写入；
 * - 时间范围预设 / 自定义区间解析稳定，非法自定义返回 null；
 * - 深链路由由前端拼接（行情图 / 仓位 / 模拟盘 / 策略）；
 * - 正文长尾小数只影响数字，不改其它内容。
 */

const NOW = new Date('2026-12-07T10:30:00Z');

function filled(overrides: Partial<AlertFilters>): AlertFilters {
  return { ...DEFAULT_ALERT_FILTERS, ...overrides };
}

test('URL round trip: every key maps back to the same filter value', () => {
  const filters = filled({
    level: 'WARN',
    market: 'CRYPTO',
    instrumentId: 'CN:SPOT:000019.SZ',
    eventType: 'ORDER_FILLED',
    range: 'custom',
    from: '2026-12-01T08:30',
    to: '2026-12-07T10:00',
    q: '成交',
    unread: true,
  });
  const params = toSearchParams(filters, 3, 50);
  assert.deepEqual(readFilters(params), filters);
  assert.deepEqual(readPagination(params), { page: 3, size: 50 });
});

test('defaults are not written into the URL', () => {
  const params = toSearchParams(DEFAULT_ALERT_FILTERS, 0, DEFAULT_PAGE_SIZE);
  assert.equal(params.toString(), '');
  assert.deepEqual(readFilters(params), DEFAULT_ALERT_FILTERS);
  assert.deepEqual(readPagination(params), { page: 0, size: 20 });
});

test('invalid URL values fall back to defaults instead of breaking', () => {
  const params = new URLSearchParams(
    'level=HUGE&market=BONDS&range=year&unread=yes&page=-3&size=777',
  );
  const filters = readFilters(params);
  assert.equal(filters.level, '');
  assert.equal(filters.market, '');
  assert.equal(filters.range, 'all');
  assert.equal(filters.unread, false);
  assert.deepEqual(readPagination(params), { page: 0, size: 20 });
});

test('range=custom is kept in the URL even before both datetimes are filled', () => {
  const filters = filled({ range: 'custom', from: '2026-12-01T08:00' });
  const params = toSearchParams(filters, 0, 20);
  assert.equal(params.get('range'), 'custom');
  assert.equal(params.get('from'), '2026-12-01T08:00');
  assert.equal(params.get('to'), null);
  assert.deepEqual(readFilters(params), filters);
});

test('resolveTimeRange: today starts at local midnight and ends at now', () => {
  // 本地时区无关的断言：先取本地 0 点再比较 ISO
  const now = new Date(2026, 11, 7, 18, 30); // 本地时间 2026-12-07 18:30
  const range = resolveTimeRange('today', '', '', now);
  assert.ok(range);
  const midnight = new Date(2026, 11, 7, 0, 0, 0, 0);
  assert.equal(range.from, midnight.toISOString());
  assert.equal(range.to, now.toISOString());
});

test('resolveTimeRange: 7d / 30d subtract days from now without an upper bound', () => {
  const seven = resolveTimeRange('7d', '', '', NOW);
  const thirty = resolveTimeRange('30d', '', '', NOW);
  assert.deepEqual(seven, { from: '2026-11-30T10:30:00.000Z', to: null });
  assert.deepEqual(thirty, { from: '2026-11-07T10:30:00.000Z', to: null });
});

test('resolveTimeRange: all is empty; custom converts local datetimes to ISO', () => {
  assert.deepEqual(resolveTimeRange('all', '', '', NOW), { from: null, to: null });
  const custom = resolveTimeRange('custom', '2026-12-01T08:30', '2026-12-07T10:00', NOW);
  // 无时区的 date-time 按 ES 规范解析为本地时间，与 new Date(2026, 11, 1, 8, 30) 一致
  assert.equal(custom?.from, new Date(2026, 11, 1, 8, 30).toISOString());
  assert.equal(custom?.to, new Date(2026, 11, 7, 10, 0).toISOString());
});

test('resolveTimeRange: custom with a missing end, from >= to, or garbage returns null', () => {
  assert.equal(resolveTimeRange('custom', '2026-12-01T08:30', '', NOW), null);
  assert.equal(resolveTimeRange('custom', '', '2026-12-07T10:00', NOW), null);
  assert.equal(resolveTimeRange('custom', '2026-12-07T10:00', '2026-12-01T08:30', NOW), null);
  assert.equal(resolveTimeRange('custom', '2026-12-07T10:00', '2026-12-07T10:00', NOW), null);
  assert.equal(resolveTimeRange('custom', 'not-a-date', '2026-12-07T10:00', NOW), null);
});

test('buildQuery: empty values are omitted and page/size only when non-default', () => {
  assert.deepEqual(buildQuery(DEFAULT_ALERT_FILTERS, 0, 20, NOW), {});
  const filters = filled({ level: 'CRITICAL', unread: true, q: '  成交  ' });
  assert.deepEqual(buildQuery(filters, 2, 50, NOW), {
    unread: true,
    level: 'CRITICAL',
    q: '成交',
    page: 2,
    size: 50,
  });
});

test('buildQuery: preset ranges translate into ISO from/to; unread=false is omitted', () => {
  const query = buildQuery(filled({ range: 'today', unread: false }), 0, 20, NOW);
  const midnight = new Date(NOW);
  midnight.setHours(0, 0, 0, 0);
  assert.deepEqual(query, { from: midnight.toISOString(), to: NOW.toISOString() });
  const week = buildQuery(filled({ range: '7d' }), 0, 20, NOW);
  assert.deepEqual(week, { from: '2026-11-30T10:30:00.000Z' });
});

test('buildQuery: invalid custom range returns null so the UI can warn instead of fetching', () => {
  assert.equal(buildQuery(filled({ range: 'custom', from: '2026-12-07T10:00' }), 0, 20, NOW), null);
  assert.equal(
    buildQuery(filled({ range: 'custom', to: '2026-12-01T00:00', from: '2026-12-07T00:00' }), 0, 20, NOW),
    null,
  );
});

test('hasActiveFilters covers every dimension but not pagination', () => {
  assert.equal(hasActiveFilters(DEFAULT_ALERT_FILTERS), false);
  for (const patch of [
    { level: 'INFO' as const },
    { market: 'CN_STOCK' as const },
    { instrumentId: 'CN:SPOT:000019.SZ' },
    { eventType: 'ORDER_FILLED' },
    { q: '成交' },
    { unread: true },
    { range: '7d' as const },
    { range: 'custom' as const, from: '2026-12-01T00:00', to: '2026-12-07T00:00' },
  ]) {
    assert.equal(hasActiveFilters(filled(patch)), true, JSON.stringify(patch));
  }
});

test('buildAlertLink: market encodes the instrument id and optional interval', () => {
  const link: AlertDetailLink = {
    kind: 'market',
    instrumentId: 'CN:SPOT:000019.SZ',
    interval: '1h',
  };
  assert.equal(buildAlertLink(link), '/markets/cn-stock/CN%3ASPOT%3A000019.SZ?interval=1h');
  const crypto = buildAlertLink({ kind: 'market', instrumentId: 'BINANCE:SPOT:BTCUSDT' });
  assert.equal(crypto, '/markets/crypto/BINANCE%3ASPOT%3ABTCUSDT');
  assert.equal(buildAlertLink({ kind: 'market' }), null);
});

test('buildAlertLink: position / paper / strategy paths', () => {
  assert.equal(
    buildAlertLink({ kind: 'position', accountPublicId: 'acc/1&2' }),
    '/position?account=acc%2F1%262',
  );
  // trade 深链：打开交易管理并定位到该交易明细
  assert.equal(
    buildAlertLink({ kind: 'trade', tradeTaskPublicId: 't/1&2' }),
    '/trades?task=t%2F1%262',
  );
  assert.equal(buildAlertLink({ kind: 'trade' }), null);
  // paper：账户拿不到资产类别，用事件上的 assetClass 兜底
  assert.equal(
    buildAlertLink({ kind: 'paper', accountPublicId: 'a1' }, { instrumentId: null, assetClass: 'CRYPTO' }),
    '/paper?ac=CRYPTO&account=a1',
  );
  assert.equal(
    buildAlertLink({ kind: 'paper', accountPublicId: 'a1' }, { instrumentId: null, assetClass: null }),
    '/paper?account=a1',
  );
  assert.equal(buildAlertLink({ kind: 'paper' }, { instrumentId: null, assetClass: null }), '/paper');
  assert.equal(buildAlertLink({ kind: 'paper' }), '/paper');
  // strategy：带 id 定位
  assert.equal(
    buildAlertLink({ kind: 'strategy', strategyPublicId: 'st-9' }),
    '/strategies?id=st-9',
  );
  assert.equal(buildAlertLink({ kind: 'strategy' }), '/strategies');
  assert.equal(buildAlertLink({ kind: 'position' }), null);
});

test('buildAlertLink: paper deep link lands on the exact account (P2)', () => {
  // 有 accountPublicId + 有 ac：市场过滤与账户定位同时生效
  assert.equal(
    buildAlertLink(
      { kind: 'paper', accountPublicId: 'acc-9' },
      { instrumentId: null, assetClass: 'CN_STOCK' },
    ),
    '/paper?ac=CN_STOCK&account=acc-9',
  );
  // 有 accountPublicId 无 ac：只带 account
  assert.equal(
    buildAlertLink({ kind: 'paper', accountPublicId: 'acc/9&x' }),
    '/paper?account=acc%2F9%26x',
  );
  // 都没有：回退列表页
  assert.equal(buildAlertLink({ kind: 'paper' }), '/paper');
});

test('humanizeEventText trims long-tail decimals only', () => {
  assert.equal(
    humanizeEventText('数量 200.000000000000000000 @ 6.170000000000000000'),
    '数量 200 @ 6.17',
  );
  // 普通精度数字与其它内容不受影响
  assert.equal(humanizeEventText('价格 6.17 数量 200'), '价格 6.17 数量 200');
  assert.equal(humanizeEventText('比例 0.500 -> 0.5'), '比例 0.500 -> 0.5');
  assert.equal(humanizeEventText(''), '');
  assert.equal(humanizeEventText('无数字文本'), '无数字文本');
  // 全零小数收敛为整数
  assert.equal(humanizeEventText('量 1000.000000000000000000 股'), '量 1000 股');
});

test('page size whitelist stays 20 / 50 / 100 with default 20', () => {
  assert.deepEqual([...ALERT_PAGE_SIZES], [20, 50, 100]);
  assert.equal(DEFAULT_PAGE_SIZE, 20);
});

// A1：事件列表加载失败的文案选择（需求 §16.0 第 1、4 条）
const FAKE_LOAD_FAILED_TEXT = '提醒没有加载出来：网络可能中断。请点重试。';
const fakeT = (key: DictKey): string => (key === 'alerts_load_failed' ? FAKE_LOAD_FAILED_TEXT : key);

test('eventsErrorText: ApiError keeps apiErrorText (backend zh message first)', () => {
  const err = new ApiError(503, 'X', 'upstream unavailable', '服务暂不可用');
  assert.equal(eventsErrorText(err, 'zh', fakeT), '服务暂不可用');
  assert.equal(eventsErrorText(err, 'en', fakeT), 'upstream unavailable');
  // 走查 W7 随动：5xx 无 messageZh 时 apiErrorText 在中文模式返回人话文案，
  // eventsErrorText 委托 apiErrorText，因而继承同一行为
  assert.equal(
    eventsErrorText(new ApiError(500, 'X', 'internal error'), 'zh', fakeT),
    '服务暂时不可用，请稍后重试（后端可能正在重启）',
  );
});

test('eventsErrorText: network-layer failure (TypeError from fetch) uses the alerts copy', () => {
  // Chrome / Firefox / Safari 三种措辞都不是 ApiError，走 alerts_load_failed
  for (const message of ['Failed to fetch', 'NetworkError when attempting to fetch resource.', 'Load failed']) {
    assert.equal(eventsErrorText(new TypeError(message), 'zh', fakeT), FAKE_LOAD_FAILED_TEXT);
    assert.equal(eventsErrorText(new TypeError(message), 'en', fakeT), FAKE_LOAD_FAILED_TEXT);
  }
});

// P1：关键数值条目的显示文本（时间类按本地时区，文本类原样）
test('factDisplayText: time entries render localized local time, not the raw ISO string', () => {
  const fact: AlertFact = { label: '信号时间', value: null, time: '2026-12-06T08:30:00Z' };
  for (const lang of ['zh', 'en'] as const) {
    const text = factDisplayText(fact, lang);
    assert.ok(text, 'localized time text should be non-empty');
    assert.notEqual(text, fact.time, 'must not show the raw ISO string');
    assert.match(text, /2026/, 'should still show the same moment (year is timezone-safe)');
  }
  // time 优先于 value
  assert.equal(factDisplayText({ label: 'x', value: '旧文本', time: '2026-12-06T08:30:00Z' }, 'zh'), factDisplayText({ label: 'x', time: '2026-12-06T08:30:00Z' }, 'zh'));
});

test('factDisplayText: value-only entries unchanged; empty entries return null', () => {
  // 纯数字 / 文本类条目显示不变（旧后端兼容）
  assert.equal(factDisplayText({ label: '成交数量', value: '200' }, 'zh'), '200');
  assert.equal(factDisplayText({ label: '成交价', value: '6.17 CNY' }, 'en'), '6.17 CNY');
  assert.equal(factDisplayText({ label: 'x', value: '' }, 'zh'), null);
  assert.equal(factDisplayText({ label: 'x', value: null }, 'zh'), null);
  assert.equal(factDisplayText({ label: 'x' }, 'en'), null);
  // 旧后端把时间放在 value 里的场景（有 value 无 time）原样显示
  assert.equal(factDisplayText({ label: '信号时间', value: '2026-12-06 08:30 UTC' }, 'zh'), '2026-12-06 08:30 UTC');
});

// 走查修复 F4：历史提醒标题中文化（只认两种已知格式，其余原样）
test('humanizeAlertTitle: signal titles become 买入/卖出 · 短代码 周期', () => {
  // 生产样本（方向不分大小写）
  assert.equal(humanizeAlertTitle('SELL · CN:SPOT:000768.SZ 1d'), '卖出 · 000768.SZ 1d');
  assert.equal(humanizeAlertTitle('buy · BINANCE:SWAP:ETH-USDT 4h'), '买入 · ETH-USDT 4h');
  // 短代码：分段不少于 3 段取最后一段
  assert.equal(humanizeAlertTitle('BUY   ·   CN:SPOT:600000.SH 1h'), '买入 · 600000.SH 1h');
});

test('humanizeAlertTitle: order titles keep the prefix and translate the side', () => {
  assert.equal(humanizeAlertTitle('已成交 BUY CN:SPOT:000019.SZ'), '已成交 买入 000019.SZ');
  assert.equal(humanizeAlertTitle('订单被拒 sell BINANCE:SWAP:ETH-USDT'), '订单被拒 卖出 ETH-USDT');
});

test('humanizeAlertTitle: other titles are returned as-is', () => {
  // 已是中文 / 其它格式不会被匹配（新后端改写历史标题后这段逻辑自动不生效）
  assert.equal(humanizeAlertTitle('订单已成交：ETH-USDT（批量 2）'), '订单已成交：ETH-USDT（批量 2）');
  assert.equal(humanizeAlertTitle('止盈换仓 SELL BINANCE:SWAP:ETH-USDT'), '止盈换仓 SELL BINANCE:SWAP:ETH-USDT');
  assert.equal(humanizeAlertTitle('信号触发：ETH-USDT'), '信号触发：ETH-USDT');
  assert.equal(humanizeAlertTitle('日止损/回撤 2.3%'), '日止损/回撤 2.3%');
  assert.equal(humanizeAlertTitle(''), '');
  // 短代码：分段不足 3 段原样保留
  assert.equal(humanizeAlertTitle('已成交 BUY ETH-USDT'), '已成交 买入 ETH-USDT');
});

// 走查修复 F6：旧后端下「级别」与「只看未读」互斥
test('applyLegacyExclusive: unread and level clear each other; other patches pass through', () => {
  // 勾选只看未读 → 清掉已选级别
  assert.deepEqual(applyLegacyExclusive({ unread: true }), { unread: true, level: '' });
  // 点某个级别 → 取消只看未读
  assert.deepEqual(applyLegacyExclusive({ level: 'WARN' }), { level: 'WARN', unread: false });
  // 取消勾选 / 清空级别 / 其它筛选：原样透传
  assert.deepEqual(applyLegacyExclusive({ unread: false }), { unread: false });
  assert.deepEqual(applyLegacyExclusive({ level: '' }), { level: '' });
  assert.deepEqual(applyLegacyExclusive({ q: '成交' }), { q: '成交' });
  assert.deepEqual(applyLegacyExclusive({ market: 'CN_STOCK' }), { market: 'CN_STOCK' });
});
