import assert from 'node:assert/strict';
import test from 'node:test';

import {
  hasTemplateTimeframeName,
  htfIntervalFor,
  usesAutoHtf,
} from '../src/features/trades/tradeTimeframe.ts';

test('htfIntervalFor mirrors the backend execution -> HTF mapping', () => {
  assert.equal(htfIntervalFor('1m'), '5m');
  assert.equal(htfIntervalFor('5m'), '15m');
  assert.equal(htfIntervalFor('15m'), '1h');
  assert.equal(htfIntervalFor('1h'), '4h');
  assert.equal(htfIntervalFor('4h'), '1d');
  assert.equal(htfIntervalFor('1d'), '1w');
  assert.equal(htfIntervalFor('1w'), '1w');
  // 与 Python core_htf_interval 一致：未识别周期回退 1h
  assert.equal(htfIntervalFor('1M'), '1h');
  assert.equal(htfIntervalFor('1y'), '1h');
  assert.equal(htfIntervalFor(''), '1h');
  assert.equal(htfIntervalFor(null), '1h');
});

test('usesAutoHtf detects Trend + SMC strategies only', () => {
  assert.equal(usesAutoHtf('趋势 + SMC 联动策略（HTF）'), true);
  assert.equal(usesAutoHtf('趋势 + SMC 联动策略 V2（实验）'), true);
  assert.equal(usesAutoHtf('趋势 + SMC 联动策略（MTF）'), true);
  assert.equal(usesAutoHtf('趋势+SMC'), true);
  assert.equal(usesAutoHtf('超级趋势特殊形态策略'), false);
  assert.equal(usesAutoHtf('纯趋势对照基线（Supertrend）'), false);
  assert.equal(usesAutoHtf('纯 SMC 对照基线（结构 + 区域）'), false);
  assert.equal(usesAutoHtf(null), false);
});

test('hasTemplateTimeframeName spots MTF / HTF template names', () => {
  assert.equal(hasTemplateTimeframeName('趋势 + SMC 联动策略（HTF）'), true);
  assert.equal(hasTemplateTimeframeName('趋势 + SMC 联动策略（MTF）'), true);
  assert.equal(hasTemplateTimeframeName('趋势 + SMC 联动策略'), false);
  assert.equal(hasTemplateTimeframeName(null), false);
});
