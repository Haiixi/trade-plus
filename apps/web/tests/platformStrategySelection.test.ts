import assert from 'node:assert/strict';
import test from 'node:test';

import {
  isPrimaryPlatformStrategy,
  isSlotTemplatePlatformStrategy,
  orderPlatformStrategies,
  pickPlatformStrategy,
  platformStrategyKind,
} from '../src/features/strategies/platformStrategySelection.ts';

const v2 = {
  publicId: 'v2',
  builtinKey: 'TREND_SMC_COMBO_V2',
  name: '趋势 + SMC 联动策略 V2（实验）',
};
const htf = {
  publicId: 'htf',
  builtinKey: 'TREND_SMC_HTF',
  name: '趋势 + SMC 联动策略（HTF）',
  timeframeRole: 'HTF',
};
const mtf = {
  publicId: 'mtf',
  builtinKey: 'TREND_SMC_MTF',
  name: '趋势 + SMC 联动策略（MTF）',
  timeframeRole: 'MTF',
};
const combo = {
  publicId: 'combo',
  builtinKey: 'TREND_SMC_COMBO',
  name: '趋势 + SMC 联动策略',
};
const supertrend = {
  publicId: 'st',
  builtinKey: 'SUPERTREND_SPECIAL_PATTERNS',
  name: '超级趋势特殊形态策略',
};
const pureTrend = {
  publicId: 'pt',
  builtinKey: 'PURE_TREND_BASELINE',
  name: '纯趋势对照基线（Supertrend）',
};

test('orderPlatformStrategies puts main strategies first and V2 last', () => {
  const ordered = orderPlatformStrategies([v2, htf, supertrend, mtf, combo, pureTrend]);
  assert.deepEqual(
    ordered.map((item) => item.publicId),
    ['combo', 'st', 'pt', 'mtf', 'htf', 'v2'],
  );
});

test('pickPlatformStrategy defaults to V1 main strategy, not a slot template', () => {
  const ordered = orderPlatformStrategies([v2, htf, supertrend, mtf, combo, pureTrend]);
  assert.equal(pickPlatformStrategy(ordered, null)?.publicId, 'combo');
  assert.equal(pickPlatformStrategy(ordered, 'v2')?.publicId, 'v2');
  assert.equal(pickPlatformStrategy(ordered, 'htf')?.publicId, 'htf');
  assert.equal(pickPlatformStrategy(ordered, 'missing')?.publicId, 'combo');
});

test('platform strategy kinds separate main / baseline / template / experimental', () => {
  assert.equal(platformStrategyKind(combo), 'main');
  assert.equal(platformStrategyKind(supertrend), 'main');
  assert.equal(platformStrategyKind(pureTrend), 'baseline');
  assert.equal(platformStrategyKind(mtf), 'template');
  assert.equal(platformStrategyKind(htf), 'template');
  assert.equal(platformStrategyKind(v2), 'experimental');
  assert.equal(isPrimaryPlatformStrategy(combo), true);
  assert.equal(isPrimaryPlatformStrategy(v2), true);
  assert.equal(isPrimaryPlatformStrategy(htf), false);
  assert.equal(isSlotTemplatePlatformStrategy(htf), true);
  assert.equal(pickPlatformStrategy([v2], null)?.publicId, 'v2');
  assert.equal(pickPlatformStrategy([], null), null);
});
