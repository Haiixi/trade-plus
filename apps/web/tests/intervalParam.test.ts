import assert from 'node:assert/strict';
import test from 'node:test';

import { allowedCandleIntervals, parseIntervalParam } from '../src/features/markets/intervalParam.ts';
import type { CandleInterval } from '../src/features/markets/types.ts';

/**
 * 「查看行情」深链 `?interval=` 参数解析（M1）：
 * 合法且在该市场允许列表内 → 对应周期；空值 / 非法 / 不在列表 → null（走页面默认逻辑）。
 */

const CN = allowedCandleIntervals('CN_STOCK');
const CRYPTO = allowedCandleIntervals('CRYPTO');

test('allowedCandleIntervals mirrors the page period tables', () => {
  // A 股页签不含 4h（与 CN_PERIODS 一致），加密全量（与 PERIODS 一致）
  assert.deepEqual(CN, ['5m', '15m', '1h', '1d', '1w', '1M', '1y']);
  assert.deepEqual(CRYPTO, ['5m', '15m', '1h', '4h', '1d', '1w', '1M', '1y']);
  // 未知市场按全量兜底
  assert.deepEqual(allowedCandleIntervals('SOMETHING_NEW'), CRYPTO);
});

test('parseIntervalParam returns the interval for legal in-list values', () => {
  assert.equal(parseIntervalParam('1d', CN), '1d');
  assert.equal(parseIntervalParam('5m', CRYPTO), '5m');
  // 大小写敏感：'1M' 是合法周期，'1m' 不是
  assert.equal(parseIntervalParam('1M', CRYPTO), '1M');
  assert.equal(parseIntervalParam('1w', CN), '1w');
});

test('parseIntervalParam rejects empty, null and unknown values', () => {
  assert.equal(parseIntervalParam(null, CN), null);
  assert.equal(parseIntervalParam(undefined, CN), null);
  assert.equal(parseIntervalParam('', CN), null);
  // 不存在的周期 / 大小写不符 / 带空白不猜测
  assert.equal(parseIntervalParam('2h', CRYPTO), null);
  assert.equal(parseIntervalParam('4H', CRYPTO), null);
  assert.equal(parseIntervalParam('1d ', CRYPTO), null);
});

test('parseIntervalParam rejects values outside the market allow-list', () => {
  // 4h 只在加密市场可用
  assert.equal(parseIntervalParam('4h', CN), null);
  assert.equal(parseIntervalParam('4h', CRYPTO), '4h');
  // 空列表 / 单元素列表
  assert.equal(parseIntervalParam('1d', []), null);
  assert.equal(parseIntervalParam('1d', ['1d'] as CandleInterval[]), '1d');
});
