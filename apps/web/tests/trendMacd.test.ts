import assert from 'node:assert/strict';
import test from 'node:test';
import { computeTrendMacd, ema } from '../src/features/markets/components/trendMacd.ts';

test('ema seeds with first value and converges toward constant input', () => {
  const out = ema([10, 10, 10, 10], 3);
  assert.deepEqual(out, [10, 10, 10, 10]);
});

test('ema reacts to a step with exponential decay', () => {
  const out = ema([0, 100], 2);
  assert.equal(out[0], 0);
  // k = 2/(2+1); first step moves 2/3 of the gap
  assert.ok(Math.abs((out[1] as number) - (200 / 3)) < 1e-9);
});

test('macd warms up after slow period and yields aligned arrays', () => {
  const prices = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20];
  const { dif, dea, hist } = computeTrendMacd(prices, 3, 6, 3);
  assert.equal(dif.length, prices.length);
  assert.equal(dea.length, prices.length);
  assert.equal(hist.length, prices.length);
  // EMA seeds at the first price, so values exist from index 0; but with
  // default 12/26 warmup, an early slice stays null — assert alignment only.
  for (let i = 0; i < prices.length; i++) {
    if (dif[i] == null || dea[i] == null) {
      assert.equal(hist[i], null);
    } else {
      assert.ok(
        Math.abs((hist[i] as number) - ((dif[i] as number) - (dea[i] as number))) < 1e-9,
      );
    }
  }
});

test('macd on rising series ends with positive dif', () => {
  const prices = Array.from({ length: 40 }, (_, i) => 100 + i);
  const { dif } = computeTrendMacd(prices);
  const last = dif[dif.length - 1];
  assert.ok(last != null && last > 0);
});
