import assert from 'node:assert/strict';
import test from 'node:test';
import { syncCrosshairToChart } from '../src/features/markets/components/crosshairSync.ts';

test('syncs a timed crosshair position to the target chart', () => {
  const calls: unknown[][] = [];
  const target = {
    setCrosshairPosition: (...args: unknown[]) => calls.push(args),
    clearCrosshairPosition: () => calls.push(['clear']),
  };
  const series = { coordinateToPrice: () => 42, data: () => [{ time: 123 }] };

  const synced = syncCrosshairToChart(target, series, {
    time: 123,
    point: { x: 80, y: 12 },
  });

  assert.equal(synced, true);
  assert.deepEqual(calls, [[42, 123, series]]);
});

test('clears the target crosshair when the source leaves its data area', () => {
  const calls: string[] = [];
  const target = {
    setCrosshairPosition: () => calls.push('set'),
    clearCrosshairPosition: () => calls.push('clear'),
  };
  const series = { coordinateToPrice: () => 42, data: () => [{ time: 123 }] };

  const synced = syncCrosshairToChart(target, series, { point: undefined });

  assert.equal(synced, false);
  assert.deepEqual(calls, ['clear']);
});

test('does not sync before the target series has data', () => {
  const calls: string[] = [];
  const target = {
    setCrosshairPosition: () => {
      calls.push('set');
      throw new Error('Value is null');
    },
    clearCrosshairPosition: () => calls.push('clear'),
  };
  const series = { coordinateToPrice: () => 42, data: () => [] };

  const synced = syncCrosshairToChart(target, series, {
    time: 123,
    point: { x: 80, y: 12 },
  });

  assert.equal(synced, false);
  assert.deepEqual(calls, ['clear']);
});
