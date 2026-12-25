import assert from 'node:assert/strict';
import test from 'node:test';

import {
  PLATFORM_STRATEGY_DETAIL_KEYS,
  platformStrategyDetailFor,
} from '../src/features/strategies/platformStrategyDetails.ts';

const EXPECTED_KEYS = [
  'TREND_SMC_COMBO',
  'TREND_SMC_COMBO_V2',
  'TREND_SMC_MTF',
  'TREND_SMC_HTF',
  'PURE_TREND_BASELINE',
  'PURE_SMC_BASELINE',
  'SUPERTREND_SPECIAL_PATTERNS',
];

test('every platform strategy builtinKey has complete bilingual details', () => {
  assert.deepEqual([...PLATFORM_STRATEGY_DETAIL_KEYS].sort(), [...EXPECTED_KEYS].sort());
  for (const key of EXPECTED_KEYS) {
    const copy = platformStrategyDetailFor(key);
    assert.ok(copy, `${key} details must exist`);
    for (const lang of ['zh', 'en'] as const) {
      assert.ok(copy.category[lang].trim().length > 0, `${key}.category.${lang}`);
      assert.ok(copy.summary[lang].trim().length > 0, `${key}.summary.${lang}`);
      assert.ok(copy.entry[lang].trim().length > 0, `${key}.entry.${lang}`);
      assert.ok(copy.stopLoss[lang].trim().length > 0, `${key}.stopLoss.${lang}`);
      assert.ok(copy.takeProfit[lang].trim().length > 0, `${key}.takeProfit.${lang}`);
    }
    assert.ok(copy.rules.length > 0, `${key}.rules`);
    for (const [index, rule] of copy.rules.entries()) {
      assert.ok(rule.zh.trim().length > 0, `${key}.rules[${index}].zh`);
      assert.ok(rule.en.trim().length > 0, `${key}.rules[${index}].en`);
    }
  }
});

test('unknown platform strategy has no detail copy', () => {
  assert.equal(platformStrategyDetailFor('UNKNOWN_STRATEGY'), null);
  assert.equal(platformStrategyDetailFor(null), null);
});
