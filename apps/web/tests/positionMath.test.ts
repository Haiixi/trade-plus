import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  AUDITS_PAGE_SIZE,
  derivePositionView,
  DEFAULT_LEVERAGE,
  estimateMargin,
  formatAmount,
  formatIsoDate,
  formatNumberHuman,
  formatPnl,
  formatPnlPct,
  formatPrice,
  formatQty,
  auditsHasMore,
  hasRejectReasonLabel,
  instrumentDisplayParts,
  isCnInstrument,
  isCryptoInstrument,
  LEVERAGE_OPTIONS,
  marketValue,
  mergeAuditItems,
  nextAuditsPage,
  orderFieldsForAction,
  pickAccountPublicId,
  positionDirection,
  positionRowKey,
  rejectReasonText,
  sideFactor,
  sumPresent,
  toNumber,
  unrealizedPnl,
  unrealizedPnlPct,
} from '../src/features/paper/positionMath.ts';
import type { Position } from '../src/features/paper/types.ts';

/**
 * 持仓纯计算契约（需求 §16.4 / §16.6）：
 * - 浮动盈亏 / 百分比 / 市值 / 合计：正、负、零（含 -0）、缺失各情形；
 * - 格式化：去长尾零（如 1400.000000000000000000）、千分位、盈亏带正负号且不输出「-0」；
 * - 拒绝原因：已知值映射中文 / 英文，未知值原样回退。
 */

function pos(overrides: Partial<Position> = {}): Position {
  return {
    instrumentId: 'CN:SPOT:000019.SZ',
    quantity: '1400',
    avgPrice: '6.357142857142857143',
    ...overrides,
  };
}

test('toNumber parses decimals and rejects junk', () => {
  assert.equal(toNumber('1400'), 1400);
  assert.equal(toNumber('0.1124'), 0.1124);
  assert.equal(toNumber(''), null);
  assert.equal(toNumber(null), null);
  assert.equal(toNumber('abc'), null);
});

test('unrealizedPnl covers positive, negative, zero, -0 and missing inputs', () => {
  assert.ok(Math.abs((unrealizedPnl(10, 11, 100) ?? 0) - 100) < 1e-9);
  assert.ok(Math.abs((unrealizedPnl(10, 9, 100) ?? 0) + 100) < 1e-9);
  assert.equal(unrealizedPnl(10, 10, 100), 0);
  // 数量为 0 会产生浮点 -0：归一为普通 0
  const zero = unrealizedPnl(10, 9.5, 0);
  assert.equal(zero, 0);
  assert.ok(!Object.is(zero, -0));
  assert.equal(unrealizedPnl(null, 10, 100), null);
  assert.equal(unrealizedPnl(10, null, 100), null);
  assert.equal(unrealizedPnl(10, 10, null), null);
});

test('unrealizedPnlPct is in percent units and guards divide-by-zero', () => {
  assert.ok(Math.abs((unrealizedPnlPct(100, 101) ?? 0) - 1) < 1e-9);
  assert.ok(Math.abs((unrealizedPnlPct(100, 99) ?? 0) + 1) < 1e-9);
  assert.equal(unrealizedPnlPct(0, 10), null);
  assert.equal(unrealizedPnlPct(null, 10), null);
});

test('marketValue multiplies mark price by quantity', () => {
  assert.equal(marketValue(6.35, 1400), 8890);
  assert.equal(marketValue(null, 1400), null);
});

test('sumPresent skips missing entries and returns null when everything is missing', () => {
  assert.equal(sumPresent([1, null, 2.5]), 3.5);
  assert.equal(sumPresent([null, undefined]), null);
  assert.equal(sumPresent([]), null);
  const negZero = sumPresent([-0.5, 0.5]);
  assert.equal(negZero, 0);
  assert.ok(!Object.is(negZero, -0));
});

test('formatNumberHuman trims trailing zeros and adds thousands separators', () => {
  assert.equal(formatNumberHuman(1400, 8), '1,400');
  assert.equal(formatNumberHuman(1400.5, 8), '1,400.5');
  assert.equal(formatNumberHuman(1234567.89, 2), '1,234,567.89');
  assert.equal(formatNumberHuman(-0.001, 2), '0');
  assert.equal(formatNumberHuman(-12.34, 2), '-12.34');
});

test('formatQty strips the long decimal tail from backend decimals', () => {
  assert.equal(formatQty('1400.000000000000000000'), '1,400');
  assert.equal(formatQty('0.010000000000'), '0.01');
  assert.equal(formatQty(null), null);
  assert.equal(formatQty('abc'), null);
});

test('formatPrice keeps precision without noise', () => {
  assert.equal(formatPrice('6.357142857142857143'), '6.357143');
  assert.equal(formatPrice('6.35'), '6.35');
  assert.equal(formatPrice('60000'), '60,000');
  // 低价币保留 8 位小数
  assert.equal(formatPrice('0.00000123'), '0.00000123');
  assert.equal(formatPrice(null), null);
});

test('formatAmount uses thousands separators and at most 2 decimals', () => {
  assert.equal(formatAmount(8890), '8,890');
  assert.equal(formatAmount('8890.50'), '8,890.5');
  assert.equal(formatAmount(null), null);
});

test('formatPnl signs amounts and never prints -0', () => {
  assert.equal(formatPnl(12.34), '+12.34');
  assert.equal(formatPnl(-9.99), '-9.99');
  assert.equal(formatPnl(0), '0.00');
  assert.equal(formatPnl(-0.001), '0.00');
  assert.equal(formatPnl(null), '—');
});

test('formatPnlPct renders percent values with sign', () => {
  // 后端契约：unrealizedPnlPct = -0.1124 表示 -0.1124%
  assert.equal(formatPnlPct(-0.1124), '-0.11%');
  assert.equal(formatPnlPct(0.5), '+0.50%');
  assert.equal(formatPnlPct(0), '0.00%');
  assert.equal(formatPnlPct(-0.001), '0.00%');
  assert.equal(formatPnlPct(null), '—');
});

test('formatIsoDate renders yyyy-MM-dd and degrades on bad input', () => {
  assert.equal(formatIsoDate('2026-11-05T12:00:00Z'), '2026-11-05');
  assert.equal(formatIsoDate(null), '');
  assert.equal(formatIsoDate('not-a-date'), 'not-a-date');
});

test('derivePositionView recomputes locally from the live WebSocket price', () => {
  const view = derivePositionView(pos(), 6.35);
  assert.equal(view.live, true);
  assert.equal(view.markPriceSource, 'LIVE');
  assert.ok(Math.abs((view.markPrice ?? 0) - 6.35) < 1e-9);
  // (6.35 − 6.357142857142857143) × 1400 ≈ −10
  assert.ok(Math.abs((view.unrealizedPnl ?? 0) + 10) < 1e-6);
  assert.ok(Math.abs((view.marketValue ?? 0) - 8890) < 1e-6);
});

test('derivePositionView passes through backend snapshot fields without a live price', () => {
  const view = derivePositionView(
    pos({ markPrice: '6.35', markPriceSource: 'CANDLE', unrealizedPnl: '-9.99' }),
    null,
  );
  assert.equal(view.live, false);
  assert.equal(view.markPriceSource, 'CANDLE');
  // 本地重算优先：(6.35 − 6.357142857142857143) × 1400 ≈ −10
  assert.ok(Math.abs((view.unrealizedPnl ?? 0) + 10) < 1e-6);
  // 后端没有 markPrice：全部为 null（旧后端兼容）
  const empty = derivePositionView(pos(), null);
  assert.equal(empty.markPrice, null);
  assert.equal(empty.markPriceSource, null);
  assert.equal(empty.unrealizedPnl, null);
  // AVG_PRICE 回退标记透传
  const avg = derivePositionView(pos({ markPrice: '6.357142857142857143', markPriceSource: 'AVG_PRICE' }), null);
  assert.equal(avg.markPriceSource, 'AVG_PRICE');
  // 完全没有本地价时回退后端盈亏快照
  const legacy = derivePositionView(pos({ unrealizedPnl: '-9.99', unrealizedPnlPct: '-0.1124' }), null);
  assert.equal(legacy.unrealizedPnl, -9.99);
  assert.equal(legacy.unrealizedPnlPct, -0.1124);
});

test('instrument market helpers follow the CN:/BINANCE|OKX: conventions', () => {
  assert.equal(isCryptoInstrument('BINANCE:SPOT:BTC-USDT'), true);
  assert.equal(isCryptoInstrument('OKX:SPOT:ETH-USDT'), true);
  assert.equal(isCryptoInstrument('CN:SPOT:000019.SZ'), false);
  assert.equal(isCnInstrument('CN:SPOT:000019.SZ'), true);
  assert.equal(isCnInstrument('BINANCE:SPOT:BTC-USDT'), false);
});

test('reject reasons map known values and fall back to the raw code', () => {
  assert.equal(rejectReasonText('insufficient cash', 'zh'), '现金不足');
  assert.equal(rejectReasonText('insufficient cash', 'en'), 'Insufficient cash');
  assert.equal(rejectReasonText('insufficient position', 'zh'), '持仓不足');
  assert.equal(rejectReasonText('RISK_MAX_ORDER_VALUE', 'zh'), '超过单笔名义限额');
  // 未知值原样返回
  assert.equal(rejectReasonText('venue said no', 'zh'), 'venue said no');
  assert.equal(rejectReasonText(null, 'zh'), '');
  assert.equal(rejectReasonText('', 'en'), '');
  assert.equal(hasRejectReasonLabel('insufficient cash'), true);
  assert.equal(hasRejectReasonLabel('venue said no'), false);
});

// ---- 走查修复 F2：标的「名称 + 编码」展示拆分 ----

test('instrumentDisplayParts: missing or identical name shows the code once', () => {
  // 旧后端不返回 instrumentName：只显示编码一次
  assert.deepEqual(instrumentDisplayParts('BINANCE:SWAP:ETH-USDT', null), {
    primary: 'BINANCE:SWAP:ETH-USDT',
    secondary: null,
  });
  assert.deepEqual(instrumentDisplayParts('BINANCE:SWAP:ETH-USDT', undefined), {
    primary: 'BINANCE:SWAP:ETH-USDT',
    secondary: null,
  });
  assert.deepEqual(instrumentDisplayParts('BINANCE:SWAP:ETH-USDT', ''), {
    primary: 'BINANCE:SWAP:ETH-USDT',
    secondary: null,
  });
  // 名称与编码相同（新后端对无名标的也会这样）：只显示编码一次
  assert.deepEqual(instrumentDisplayParts('CN:SPOT:000019.SZ', 'CN:SPOT:000019.SZ'), {
    primary: 'CN:SPOT:000019.SZ',
    secondary: null,
  });
  // 名称两侧空白按 trim 后比较
  assert.deepEqual(instrumentDisplayParts('CN:SPOT:000019.SZ', '  CN:SPOT:000019.SZ  '), {
    primary: 'CN:SPOT:000019.SZ',
    secondary: null,
  });
});

test('instrumentDisplayParts: a real name shows name + code', () => {
  assert.deepEqual(instrumentDisplayParts('CN:SPOT:000019.SZ', '深粮控股'), {
    primary: '深粮控股',
    secondary: 'CN:SPOT:000019.SZ',
  });
});

// ---- 走查修复 X4：历史被拒订单原因去检查码 + 风险档中文化（仅中文模式） ----

test('rejectReasonText: strips the check code from legacy risk reasons in zh', () => {
  // 生产样本：检查码去掉，说明与「风控校验未通过：」前缀保留
  assert.equal(
    rejectReasonText('风控校验未通过：ORDERS_PER_DAY 今日已下单 7 笔，上限 5 笔（LOW）', 'zh'),
    '风控校验未通过：今日已下单 7 笔，上限 5 笔（低风险）',
  );
  assert.equal(
    rejectReasonText('风控校验未通过：MAX_NOTIONAL 单笔名义 20000 超过上限 9000（MEDIUM）', 'zh'),
    '风控校验未通过：单笔名义 20000 超过上限 9000（中风险）',
  );
  assert.equal(
    rejectReasonText('风控校验未通过：RISK_TIER_MATCH 说明文本（HIGH）', 'zh'),
    '风控校验未通过：说明文本（高风险）',
  );
  // 没有说明时只留前缀
  assert.equal(rejectReasonText('风控校验未通过：MIN_NOTIONAL', 'zh'), '风控校验未通过：');
});

test('rejectReasonText: en keeps legacy reasons verbatim; other formats untouched', () => {
  // 英文模式原样透出（与 humanizeAlertTitle 的约定一致）
  assert.equal(
    rejectReasonText('风控校验未通过：ORDERS_PER_DAY 今日已下单 7 笔，上限 5 笔（LOW）', 'en'),
    '风控校验未通过：ORDERS_PER_DAY 今日已下单 7 笔，上限 5 笔（LOW）',
  );
  // 不带前缀的普通原因不做风险档替换
  assert.equal(rejectReasonText('数量必须大于 0（LOW）', 'zh'), '数量必须大于 0（LOW）');
  // 已知纯码 / 已是中文检查名的格式仍走原映射
  assert.equal(rejectReasonText('RISK_MAX_ORDER_VALUE', 'zh'), '超过单笔名义限额');
  assert.equal(rejectReasonText('insufficient cash', 'zh'), '现金不足');
});

// ---- 走查修复 X1：仓位风控页账户选中决策 ----

test('pickAccountPublicId: URL account wins whenever it exists in the list', () => {
  const ids = ['a', 'b', 'c'];
  assert.equal(pickAccountPublicId(ids, 'b', 'a'), 'b');
  assert.equal(pickAccountPublicId(ids, 'b', null), 'b');
  assert.equal(pickAccountPublicId(ids, 'b', 'missing'), 'b');
});

test('pickAccountPublicId: falls back to current selection, then to the first account', () => {
  const ids = ['a', 'b', 'c'];
  // wanted 不在列表（账户已删除 / 参数过期）→ 保持当前已选
  assert.equal(pickAccountPublicId(ids, 'gone', 'c'), 'c');
  // wanted 缺省（无 URL 参数）→ 保持当前已选
  assert.equal(pickAccountPublicId(ids, null, 'b'), 'b');
  // 都没有 → 第一个
  assert.equal(pickAccountPublicId(ids, null, null), 'a');
  assert.equal(pickAccountPublicId(ids, 'gone', 'missing'), 'a');
  // 空列表 → null（调用方维持现状）
  assert.equal(pickAccountPublicId([], 'a', 'b'), null);
});

// ---- 评审修复 P1：操作记录（审计）分页 ----

test('nextAuditsPage: derives the next page from loaded count and page size', () => {
  assert.equal(nextAuditsPage(0, AUDITS_PAGE_SIZE), 0); // 首屏从第 0 页开始
  assert.equal(nextAuditsPage(50, AUDITS_PAGE_SIZE), 1);
  assert.equal(nextAuditsPage(100, AUDITS_PAGE_SIZE), 2);
  // 防御：非整页数量时向上取整，宁可重叠也不跳页（重叠由 mergeAuditItems 去重兜底）
  assert.equal(nextAuditsPage(57, AUDITS_PAGE_SIZE), 2);
  assert.equal(AUDITS_PAGE_SIZE, 50);
});

test('auditsHasMore: compares loaded count with total; missing total means no more', () => {
  assert.equal(auditsHasMore(50, 120), true);
  assert.equal(auditsHasMore(120, 120), false);
  assert.equal(auditsHasMore(130, 120), false); // 超载（两次请求间有新增）也不出「加载更多」
  assert.equal(auditsHasMore(50, null), false);
  assert.equal(auditsHasMore(50, undefined), false);
  assert.equal(auditsHasMore(0, 0), false);
});

test('mergeAuditItems: appends new pages and dedupes by id to absorb page overlap', () => {
  const page1 = [
    { id: 3, accountPublicId: 'a', accountName: '甲', action: 'X', detail: null, createdAt: 't3' },
    { id: 2, accountPublicId: 'a', accountName: '甲', action: 'X', detail: null, createdAt: 't2' },
  ];
  const page2 = [
    { id: 2, accountPublicId: 'a', accountName: '甲', action: 'X', detail: null, createdAt: 't2' }, // 两次请求间新增记录导致的重叠
    { id: 1, accountPublicId: 'a', accountName: '甲', action: 'X', detail: null, createdAt: 't1' },
  ];
  const merged = mergeAuditItems(page1, page2);
  assert.deepEqual(merged.map((item) => item.id), [3, 2, 1]);
  // 不改入参
  assert.equal(page1.length, 2);
  assert.equal(page2.length, 2);
});

// ---- 模拟盘做空与杠杆：方向、下单映射、保证金估算 ----

test('sideFactor: SHORT flips the sign, LONG / missing stays long', () => {
  assert.equal(sideFactor('LONG'), 1);
  assert.equal(sideFactor('SHORT'), -1);
  assert.equal(sideFactor(null), 1);
  assert.equal(sideFactor(undefined), 1);
});

test('unrealizedPnl honours the position direction (short profits when price falls)', () => {
  // 多头：现价 9 < 均价 10 → 亏 100
  assert.ok(Math.abs((unrealizedPnl(10, 9, 100, 'LONG') ?? 0) + 100) < 1e-9);
  // 空头：现价 9 < 均价 10 → 盈 100
  assert.ok(Math.abs((unrealizedPnl(10, 9, 100, 'SHORT') ?? 0) - 100) < 1e-9);
  // 空头：现价 11 > 均价 10 → 亏 100
  assert.ok(Math.abs((unrealizedPnl(10, 11, 100, 'SHORT') ?? 0) + 100) < 1e-9);
  // 不传 side 保持旧口径（按多头）
  assert.ok(Math.abs((unrealizedPnl(10, 9, 100) ?? 0) + 100) < 1e-9);
  // 缺失输入仍然 null
  assert.equal(unrealizedPnl(10, 9, null, 'SHORT'), null);
});

test('unrealizedPnlPct honours the position direction and guards divide-by-zero', () => {
  assert.ok(Math.abs((unrealizedPnlPct(100, 99, 'LONG') ?? 0) + 1) < 1e-9);
  assert.ok(Math.abs((unrealizedPnlPct(100, 99, 'SHORT') ?? 0) - 1) < 1e-9);
  assert.equal(unrealizedPnlPct(0, 10, 'SHORT'), null);
  assert.equal(unrealizedPnlPct(null, 10, 'SHORT'), null);
});

test('derivePositionView recomputes a short position with the live price', () => {
  const short = pos({
    instrumentId: 'BINANCE:SPOT:BTC-USDT',
    side: 'SHORT',
    quantity: '2',
    avgPrice: '60000',
  });
  const view = derivePositionView(short, 58000);
  assert.equal(view.live, true);
  // 空头 × 价格下跌：(58000 − 60000) × 2 × −1 = +4000
  assert.ok(Math.abs((view.unrealizedPnl ?? 0) - 4000) < 1e-6);
  assert.ok(Math.abs((view.unrealizedPnlPct ?? 0) - 3.3333333333333335) < 1e-6);
  // 价格上涨 → 空头亏损
  const up = derivePositionView(short, 62000);
  assert.ok(Math.abs((up.unrealizedPnl ?? 0) + 4000) < 1e-6);
});

test('orderFieldsForAction maps actions to side/direction/effect and rejects bad leverage', () => {
  assert.deepEqual(orderFieldsForAction('OPEN_LONG', 1), {
    side: 'BUY',
    direction: 'LONG',
    positionEffect: 'OPEN',
    leverage: 1,
  });
  assert.deepEqual(orderFieldsForAction('OPEN_SHORT', 3), {
    side: 'SELL',
    direction: 'SHORT',
    positionEffect: 'OPEN',
    leverage: 3,
  });
  // 非法杠杆：0 / 11 / 2.5 / NaN 都返回 null（调用方提示而不是发请求）
  assert.equal(orderFieldsForAction('OPEN_LONG', 0), null);
  assert.equal(orderFieldsForAction('OPEN_LONG', 11), null);
  assert.equal(orderFieldsForAction('OPEN_SHORT', 2.5), null);
  assert.equal(orderFieldsForAction('OPEN_SHORT', Number.NaN), null);
  // 非法动作（类型层面之外的运行时防御）
  assert.equal(orderFieldsForAction('CLOSE' as unknown as 'OPEN_LONG', 2), null);
  // 杠杆选项与默认值
  assert.deepEqual([...LEVERAGE_OPTIONS], [1, 2, 3, 5, 10]);
  assert.equal(DEFAULT_LEVERAGE, 1);
});

test('estimateMargin divides notional by leverage and degrades on incomplete input', () => {
  assert.equal(estimateMargin(2, 60000, 2), 60000);
  assert.equal(estimateMargin(1, 100, 1), 100);
  assert.equal(estimateMargin(3, 100, 3), 100);
  // 输入不完整 / 非正 → null（界面显示「—」）
  assert.equal(estimateMargin(null, 100, 2), null);
  assert.equal(estimateMargin(1, null, 2), null);
  assert.equal(estimateMargin(0, 100, 2), null);
  assert.equal(estimateMargin(-1, 100, 2), null);
  assert.equal(estimateMargin(1, 0, 2), null);
  assert.equal(estimateMargin(Number.NaN, 100, 2), null);
  // 杠杆缺失 / 非法时按 1 倍兜底
  assert.equal(estimateMargin(2, 100, null), 200);
  assert.equal(estimateMargin(2, 100, 0), 200);
});

test('positionDirection / positionRowKey distinguish long and short rows of one instrument', () => {
  assert.equal(positionDirection('SHORT'), 'SHORT');
  assert.equal(positionDirection('LONG'), 'LONG');
  assert.equal(positionDirection(null), 'LONG'); // 旧后端无 side 按多头
  const id = 'BINANCE:SPOT:BTC-USDT';
  assert.equal(positionRowKey({ instrumentId: id, side: 'LONG' }), `${id}-LONG`);
  assert.equal(positionRowKey({ instrumentId: id, side: 'SHORT' }), `${id}-SHORT`);
  assert.notEqual(
    positionRowKey({ instrumentId: id, side: 'LONG' }),
    positionRowKey({ instrumentId: id, side: 'SHORT' }),
  );
});

test('positionRowKey appends the allocation only when present', () => {
  const id = 'BINANCE:SPOT:BTC-USDT';
  const allocation = '8f14e45f-ea5b-4c2b-9c1e-0a1b2c3d4e5f';
  // 同向多桶：带桶的 key 必须不同
  assert.equal(
    positionRowKey({ instrumentId: id, side: 'LONG', allocationPublicId: allocation }),
    `${id}-LONG-${allocation}`,
  );
  assert.notEqual(
    positionRowKey({ instrumentId: id, side: 'LONG', allocationPublicId: allocation }),
    positionRowKey({ instrumentId: id, side: 'LONG', allocationPublicId: 'other-bucket' }),
  );
  // 默认桶（null / 缺失）保持原样，现有 data-testid 不变
  assert.equal(positionRowKey({ instrumentId: id, side: 'LONG', allocationPublicId: null }), `${id}-LONG`);
  assert.equal(positionRowKey({ instrumentId: id, side: 'LONG' }), `${id}-LONG`);
});

test('reject reasons cover the 5 margin-trading codes', () => {
  assert.equal(rejectReasonText('insufficient margin', 'zh'), '保证金不足');
  assert.equal(rejectReasonText('position leverage mismatch', 'zh'), '持仓杠杆不一致');
  assert.equal(rejectReasonText('short not supported', 'zh'), '不支持做空');
  assert.equal(rejectReasonText('invalid leverage', 'zh'), '杠杆无效');
  assert.equal(rejectReasonText('side does not match direction', 'zh'), '方向与买卖方向不一致');
  assert.equal(rejectReasonText('insufficient margin', 'en'), 'Insufficient margin');
  assert.equal(hasRejectReasonLabel('invalid leverage'), true);
});
