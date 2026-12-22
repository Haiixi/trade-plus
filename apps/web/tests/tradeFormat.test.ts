import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  defaultTradeName,
  fillTemplate,
  grossPnlText,
  intervalWithTier,
  netPnlText,
  parseArchivedFilter,
  periodTierOf,
  pnlText,
  pnlToneClass,
  profitFactorText,
  tradeAmountDisplay,
  tradeStatusBadgeClass,
  tradeStatusTone,
  TRADE_STATUS_TONES,
  tradeWinRateText,
} from '../src/features/trades/tradeFormat.ts';

/**
 * 交易格式化契约（需求 §5.7 / §5.8 / 任务 K）：
 * - 周期 → 周期档（剥头皮 1m/5m、短线 15m/1h、波段 4h/1d、长线 1w 及以上）；
 * - 默认交易名「策略名 · 标的 · 周期」；
 * - 累计盈亏 = realized + unrealized；净盈亏 = realized + unrealized − fees（字符串转数字）；
 * - 胜率 = winCount / closedTrades，无平仓显示「—」；
 * - 状态 → 徽标色调；已归档筛选值解析；金额展示区分整桶 / 子额度。
 */

test('periodTierOf maps the nine intervals to the four tiers', () => {
  assert.equal(periodTierOf('1m'), 'SCALP');
  assert.equal(periodTierOf('5m'), 'SCALP');
  assert.equal(periodTierOf('15m'), 'INTRADAY');
  assert.equal(periodTierOf('1h'), 'INTRADAY');
  assert.equal(periodTierOf('4h'), 'SWING');
  assert.equal(periodTierOf('1d'), 'SWING');
  assert.equal(periodTierOf('1w'), 'POSITION');
  assert.equal(periodTierOf('1M'), 'POSITION');
  assert.equal(periodTierOf('1y'), 'POSITION');
  assert.equal(periodTierOf('2h'), null);
  assert.equal(periodTierOf(null), null);
  assert.equal(periodTierOf(''), null);
});

test('intervalWithTier appends the localized tier label', () => {
  assert.equal(intervalWithTier('1h', 'zh'), '1h · 短线');
  assert.equal(intervalWithTier('1h', 'en'), '1h · Intraday');
  assert.equal(intervalWithTier('1m', 'zh'), '1m · 剥头皮');
  // 未知周期原样返回
  assert.equal(intervalWithTier('2h', 'zh'), '2h');
});

test('defaultTradeName joins strategy, instrument and interval', () => {
  assert.equal(defaultTradeName('双均线', 'BINANCE:SPOT:BTCUSDT', '1h'), '双均线 · BINANCE:SPOT:BTCUSDT · 1h');
  assert.equal(defaultTradeName(' 双均线 ', ' BTC ', ' 1d '), '双均线 · BTC · 1d');
  // 空段跳过
  assert.equal(defaultTradeName('双均线', null, '1h'), '双均线 · 1h');
  assert.equal(defaultTradeName('', '', ''), '');
  assert.equal(defaultTradeName(undefined, undefined, undefined), '');
});

test('grossPnlText sums realized and unrealized from decimal strings', () => {
  assert.equal(grossPnlText('12.5', '0.25'), '+12.75');
  // formatPnl 去尾零（零值显示 0.00）
  assert.equal(grossPnlText('-10', '2'), '-8');
  assert.equal(grossPnlText('0', '0'), '0.00');
  // 缺失按 0 计
  assert.equal(grossPnlText(null, undefined), '0.00');
  // 非法值按 0 计
  assert.equal(grossPnlText('abc', '1.5'), '+1.5');
});

test('netPnlText subtracts fees', () => {
  assert.equal(netPnlText('10', '2', '0.5'), '+11.5');
  assert.equal(netPnlText('10', '0', '12'), '-2');
  assert.equal(netPnlText(null, null, null), '0.00');
});

test('profitFactorText handles ratios, infinity and missing values', () => {
  assert.equal(profitFactorText('2.5'), '2.50');
  assert.equal(profitFactorText('0.5'), '0.50');
  assert.equal(profitFactorText('INF'), '∞');
  assert.equal(profitFactorText('inf'), '∞');
  assert.equal(profitFactorText(null), '—');
  assert.equal(profitFactorText(''), '—');
  assert.equal(profitFactorText('abc'), '—');
});

test('pnlText / pnlToneClass format and color summary values', () => {
  assert.equal(pnlText('12.5'), '+12.5');
  assert.equal(pnlText('-3'), '-3');
  assert.equal(pnlText('0'), '0.00');
  assert.equal(pnlText(null), '0.00');
  assert.equal(pnlText(4.2), '+4.2');
  assert.equal(pnlText('abc'), '0.00');
  assert.equal(pnlToneClass('1'), 'success');
  assert.equal(pnlToneClass(-1), 'danger');
  assert.equal(pnlToneClass('0'), '');
  assert.equal(pnlToneClass(null), '');
});

test('tradeWinRateText divides winCount by closedTrades', () => {
  assert.equal(tradeWinRateText(3, 4), '75%');
  assert.equal(tradeWinRateText(1, 3), '33.3%');
  assert.equal(tradeWinRateText(2, 2), '100%');
  // 没有平仓记录显示占位符
  assert.equal(tradeWinRateText(0, 0), '—');
  assert.equal(tradeWinRateText(2, 0), '—');
  assert.equal(tradeWinRateText(null, null), '—');
});

test('tradeStatusTone maps each status to a badge tone', () => {
  assert.equal(tradeStatusTone('OFF'), 'neutral');
  assert.equal(tradeStatusTone('RUNNING'), 'success');
  assert.equal(tradeStatusTone('PAUSED'), 'warn');
  assert.equal(tradeStatusTone('SHADOW'), 'shadow');
  assert.equal(tradeStatusTone('???'), 'neutral');
  assert.equal(tradeStatusTone(null), 'neutral');
});

test('tradeStatusBadgeClass renders badge modifiers and full tone map is stable', () => {
  assert.equal(tradeStatusBadgeClass('OFF'), 'badge');
  assert.equal(tradeStatusBadgeClass('RUNNING'), 'badge badge-success');
  assert.equal(tradeStatusBadgeClass('PAUSED'), 'badge badge-warn');
  assert.equal(tradeStatusBadgeClass('SHADOW'), 'badge badge-shadow');
  assert.deepEqual(TRADE_STATUS_TONES, {
    OFF: 'neutral',
    RUNNING: 'success',
    PAUSED: 'warn',
    SHADOW: 'shadow',
  });
});

test('parseArchivedFilter accepts only false / true / all', () => {
  assert.equal(parseArchivedFilter('false'), 'false');
  assert.equal(parseArchivedFilter('true'), 'true');
  assert.equal(parseArchivedFilter('all'), 'all');
  assert.equal(parseArchivedFilter('TRUE'), 'false');
  assert.equal(parseArchivedFilter('yes'), 'false');
  assert.equal(parseArchivedFilter(''), 'false');
  assert.equal(parseArchivedFilter(null), 'false');
  assert.equal(parseArchivedFilter(undefined), 'false');
});

test('tradeAmountDisplay separates sub-quota and whole-bucket views', () => {
  // 子额度型：已用 / 额度
  assert.equal(tradeAmountDisplay('100', '1000', false, '整桶', '未建桶'), '100 / 1000');
  // 旧响应没有 sharedBucket 字段 → 按 false 处理
  assert.equal(tradeAmountDisplay('100', '1000', undefined, '整桶', '未建桶'), '100 / 1000');
  // 整桶型：已用 X · 整桶 Y
  assert.equal(tradeAmountDisplay('100', '1000', true, '整桶', '未建桶'), '100 · 整桶 1000');
  // 未建桶：占位文案
  assert.equal(tradeAmountDisplay('0', null, false, '整桶', '未建桶'), '0 / 未建桶');
  assert.equal(tradeAmountDisplay('0', '', true, '整桶', '未建桶'), '0 / 未建桶');
  // 未开启 / 子额度型：显示交易已配置金额
  assert.equal(tradeAmountDisplay('0', null, false, '整桶', '未建桶', '200'), '0 / 200');
  assert.equal(tradeAmountDisplay('0', '500', false, '整桶', '未建桶', '100'), '0 / 100');
  assert.equal(tradeAmountDisplay('0', '500', true, '整桶', '未建桶', '100'), '0 · 整桶 500');
});

test('fillTemplate replaces named placeholders and keeps unknown ones', () => {
  assert.equal(fillTemplate('恢复 {resumed} 个，失败 {failed} 个', { resumed: 2, failed: 1 }), '恢复 2 个，失败 1 个');
  assert.equal(fillTemplate('第 {page} / {pages} 页', { page: 1, pages: 5 }), '第 1 / 5 页');
  assert.equal(fillTemplate('确定删除交易「{name}」？', {}), '确定删除交易「{name}」？');
});
