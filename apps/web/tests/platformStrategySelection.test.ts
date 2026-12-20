import assert from 'node:assert/strict';
import test from 'node:test';

import {
  isExperimentalPlatformStrategy,
  orderPlatformStrategies,
  pickPlatformStrategy,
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
};
const combo = {
  publicId: 'combo',
  builtinKey: 'TREND_SMC_COMBO',
  name: '趋势 + SMC 联动策略',
};

test('orderPlatformStrategies keeps V1 order and appends experimental V2', () => {
  const ordered = orderPlatformStrategies([v2, htf, combo]);
  assert.deepEqual(
    ordered.map((item) => item.publicId),
    ['htf', 'combo', 'v2'],
  );
});

test('pickPlatformStrategy defaults to V1 even when the API returns V2 first', () => {
  const ordered = orderPlatformStrategies([v2, htf, combo]);
  assert.equal(pickPlatformStrategy(ordered, null)?.publicId, 'htf');
  assert.equal(pickPlatformStrategy(ordered, 'combo')?.publicId, 'combo');
  assert.equal(pickPlatformStrategy(ordered, 'v2')?.publicId, 'v2');
  assert.equal(pickPlatformStrategy(ordered, 'missing')?.publicId, 'htf');
});

test('pickPlatformStrategy falls back to V2 only when no V1 strategy exists', () => {
  assert.equal(isExperimentalPlatformStrategy(v2), true);
  assert.equal(isExperimentalPlatformStrategy(combo), false);
  assert.equal(pickPlatformStrategy([v2], null)?.publicId, 'v2');
  assert.equal(pickPlatformStrategy([], null), null);
});
