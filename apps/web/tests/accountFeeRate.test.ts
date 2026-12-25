import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  feeRateErrorKey,
  formatFeeRate,
  normalizeFeeRate,
  percentInputToRate,
  rateToPercentInput,
} from '../src/features/accounts/feeRate.ts';

/**
 * 账户级每边手续费率纯函数契约（A02）：
 * - 费率（小数）与界面百分数输入互换，不能带浮点噪声；
 * - 空值 = 未设置 / 清除，展示回退默认文案；
 * - 输入校验：非数字、范围 [0, 100)、百分数最多 4 位小数；
 * - 全部以十进制字符串计算，不经过 Number 乘法。
 */

test('rateToPercentInput converts decimal rates to percent text', () => {
  assert.equal(rateToPercentInput('0.0005'), '0.05');
  assert.equal(rateToPercentInput('0.0008'), '0.08');
  assert.equal(rateToPercentInput('0.001'), '0.1');
  assert.equal(rateToPercentInput('0.01'), '1');
  assert.equal(rateToPercentInput('0.999999'), '99.9999');
  assert.equal(rateToPercentInput('0.123456'), '12.3456');
  // 尾零去掉；整数结果不带小数点
  assert.equal(rateToPercentInput('0.00080'), '0.08');
  assert.equal(rateToPercentInput('0'), '0');
  assert.equal(rateToPercentInput('0.000000'), '0');
});

test('rateToPercentInput treats missing / malformed values as empty', () => {
  assert.equal(rateToPercentInput(null), '');
  assert.equal(rateToPercentInput(undefined), '');
  assert.equal(rateToPercentInput(''), '');
  assert.equal(rateToPercentInput('abc'), '');
});

test('percentInputToRate converts percent text to decimal rates without float noise', () => {
  assert.deepEqual(percentInputToRate('0.05'), { ok: true, rate: '0.0005' });
  assert.deepEqual(percentInputToRate('0.1'), { ok: true, rate: '0.001' });
  assert.deepEqual(percentInputToRate('1'), { ok: true, rate: '0.01' });
  // 经典浮点噪声点：0.1 / 0.07 / 0.29（Number(x) * 0.01 会带长尾）
  assert.deepEqual(percentInputToRate('0.07'), { ok: true, rate: '0.0007' });
  assert.deepEqual(percentInputToRate('0.29'), { ok: true, rate: '0.0029' });
  assert.deepEqual(percentInputToRate('12.3456'), { ok: true, rate: '0.123456' });
  // 多余前导 / 尾随零被规范化
  assert.deepEqual(percentInputToRate('000.50'), { ok: true, rate: '0.005' });
  assert.deepEqual(percentInputToRate('0.10000'), { ok: true, rate: '0.001' });
  assert.deepEqual(percentInputToRate('.5'), { ok: true, rate: '0.005' });
});

test('percentInputToRate treats blank input as clear (null)', () => {
  assert.deepEqual(percentInputToRate(''), { ok: true, rate: null });
  assert.deepEqual(percentInputToRate('   '), { ok: true, rate: null });
  assert.deepEqual(percentInputToRate('\t\n '), { ok: true, rate: null });
});

test('percentInputToRate rejects non-numbers as invalid', () => {
  for (const raw of ['abc', '0.0.5', '1e-3', '1,5', '五', '--1', '0x10', 'NaN', 'Infinity', '.']) {
    assert.deepEqual(percentInputToRate(raw), { ok: false, reason: 'invalid' }, raw);
  }
});

test('percentInputToRate accepts 0 and rejects negative / >= 100 as range', () => {
  assert.deepEqual(percentInputToRate('0'), { ok: true, rate: '0' });
  assert.deepEqual(percentInputToRate('0.0000'), { ok: true, rate: '0' });
  // -0 视为 0
  assert.deepEqual(percentInputToRate('-0'), { ok: true, rate: '0' });
  for (const raw of ['-1', '-0.0001', '100', '100.0', '100.0000', '100.5', '250']) {
    assert.deepEqual(percentInputToRate(raw), { ok: false, reason: 'range' }, raw);
  }
});

test('percentInputToRate range boundary: 99.9999 accepted, 100 rejected', () => {
  assert.deepEqual(percentInputToRate('99.9999'), { ok: true, rate: '0.999999' });
  assert.deepEqual(percentInputToRate('99.99990'), { ok: true, rate: '0.999999' });
  assert.deepEqual(percentInputToRate('100'), { ok: false, reason: 'range' });
});

test('percentInputToRate precision boundary: 4 decimals accepted, 5 rejected', () => {
  assert.deepEqual(percentInputToRate('0.0001'), { ok: true, rate: '0.000001' });
  assert.deepEqual(percentInputToRate('0.1234'), { ok: true, rate: '0.001234' });
  assert.deepEqual(percentInputToRate('0.12345'), { ok: false, reason: 'precision' });
  assert.deepEqual(percentInputToRate('1.00001'), { ok: false, reason: 'precision' });
  // 超过 4 位但只是尾零：规范化后有效位不超过 4，仍可接受
  assert.deepEqual(percentInputToRate('0.10000'), { ok: true, rate: '0.001' });
});

test('range is checked before precision (100.12345 is a range error)', () => {
  assert.deepEqual(percentInputToRate('100.12345'), { ok: false, reason: 'range' });
});

test('normalizeFeeRate canonicalises equivalent backend strings', () => {
  assert.equal(normalizeFeeRate('0.0008'), '0.0008');
  assert.equal(normalizeFeeRate('0.00080'), '0.0008');
  assert.equal(normalizeFeeRate('0.000800'), '0.0008');
  assert.equal(normalizeFeeRate('00.10'), '0.1');
  assert.equal(normalizeFeeRate('0'), '0');
  assert.equal(normalizeFeeRate(null), null);
  assert.equal(normalizeFeeRate(undefined), null);
  assert.equal(normalizeFeeRate(''), null);
  assert.equal(normalizeFeeRate('abc'), null);
  // 比较用途：等价写法应相等
  assert.equal(normalizeFeeRate('0.0010'), normalizeFeeRate('0.001'));
});

test('formatFeeRate renders percent text and falls back for unset values', () => {
  assert.equal(formatFeeRate('0.0008', '默认费率'), '0.08%');
  assert.equal(formatFeeRate('0.0005', '默认费率'), '0.05%');
  assert.equal(formatFeeRate('0.001', '默认费率'), '0.1%');
  assert.equal(formatFeeRate('0', '默认费率'), '0%');
  // 未设置 / 非法值回退默认文案
  assert.equal(formatFeeRate(null, '默认费率'), '默认费率');
  assert.equal(formatFeeRate(undefined, '默认费率'), '默认费率');
  assert.equal(formatFeeRate('', '默认费率'), '默认费率');
  assert.equal(formatFeeRate('abc', '默认费率'), '默认费率');
});

test('rateToPercentInput and percentInputToRate round-trip legal rates', () => {
  for (const rate of ['0', '0.000001', '0.0005', '0.0008', '0.001234', '0.123456', '0.999999']) {
    const percent = rateToPercentInput(rate);
    assert.notEqual(percent, '', rate);
    assert.deepEqual(percentInputToRate(percent), { ok: true, rate }, rate);
  }
});

test('feeRateErrorKey maps reasons to i18n keys', () => {
  assert.equal(feeRateErrorKey('invalid'), 'account_fee_rate_invalid');
  assert.equal(feeRateErrorKey('range'), 'account_fee_rate_range');
  assert.equal(feeRateErrorKey('precision'), 'account_fee_rate_precision');
});
