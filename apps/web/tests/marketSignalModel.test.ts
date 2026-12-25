import assert from 'node:assert/strict';
import { test } from 'node:test';
import { chartPalette } from '../src/features/markets/chartTheme.ts';
import {
  groupSignalsByTime,
  signalThesisLines,
  signalToMarker,
} from '../src/features/markets/marketSignalModel.ts';
import type { MarketSignal } from '../src/features/markets/marketSignalsApi.ts';

/**
 * 后端信号模型（B37）：信号 → 图表标记、thesis 行提取、按时间分组。
 * 纯函数模块，node --experimental-strip-types 直接加载。
 */

const BAR_TIME = '2026-12-11T01:45:00Z';
const BAR_SEC = Math.floor(Date.parse(BAR_TIME) / 1000);

function signal(overrides: Partial<MarketSignal> = {}): MarketSignal {
  return {
    id: 123,
    strategyPublicId: '11111111-2222-3333-4444-555555555555',
    bookPublicId: null,
    sourceName: '趋势 SMC 组合',
    instrumentId: 'BINANCE:SWAP:BTC-USDT',
    interval: '15m',
    side: 'BUY',
    strength: '0.80000000',
    barTime: BAR_TIME,
    payload: {
      thesis: {
        trend: { exec: 'BULL', htf: 'BEAR' },
        trigger: { type: 'BOS', anchor: '2026-12-11T01:30:00Z', level: '90000.00000000' },
        zone: { type: 'ORDER_BLOCK', status: 'ACTIVE', top: '90100', bottom: '89900' },
      },
    },
    createdAt: '2026-12-11T01:46:02Z',
    ...overrides,
  };
}

test('BUY signal maps to an upward arrow below the bar with the up color and ms: id', () => {
  const marker = signalToMarker(signal());
  assert.equal(marker.time, BAR_SEC);
  assert.equal(marker.position, 'belowBar');
  assert.equal(marker.shape, 'arrowUp');
  assert.equal(marker.color, chartPalette.up);
  assert.equal(marker.id, 'ms:123');
});

test('SELL signal maps to a downward arrow above the bar with the down color', () => {
  const marker = signalToMarker(signal({ id: 9, side: 'SELL' }));
  assert.equal(marker.time, BAR_SEC);
  assert.equal(marker.position, 'aboveBar');
  assert.equal(marker.shape, 'arrowDown');
  assert.equal(marker.color, chartPalette.down);
  assert.equal(marker.id, 'ms:9');
});

test('barTime is parsed to whole seconds', () => {
  const marker = signalToMarker(signal({ barTime: '2026-12-11T01:45:59.999Z' }));
  assert.equal(marker.time, Math.floor(Date.parse('2026-12-11T01:45:59.999Z') / 1000));
});

test('signalThesisLines extracts trend, trigger, zone type and zone status', () => {
  const lines = signalThesisLines(signal());
  assert.deepEqual(lines, [
    { key: 'trend.exec', value: 'BULL' },
    { key: 'trend.htf', value: 'BEAR' },
    { key: 'trigger.type', value: 'BOS' },
    { key: 'zone.type', value: 'ORDER_BLOCK' },
    { key: 'zone.status', value: 'ACTIVE' },
  ]);
});

test('signalThesisLines keeps whatever subset of fields exists', () => {
  const partial = signal({
    payload: {
      thesis: {
        trend: { exec: 'BEAR' },
        zone: { status: 'MITIGATED' },
      },
    },
  });
  assert.deepEqual(signalThesisLines(partial), [
    { key: 'trend.exec', value: 'BEAR' },
    { key: 'zone.status', value: 'MITIGATED' },
  ]);
});

test('signalThesisLines skips empty / wrong-typed fields without dropping valid ones', () => {
  const messy = signal({
    payload: {
      thesis: {
        trend: { exec: '  ', htf: 2 },
        trigger: { type: null },
        zone: { type: 7, status: 'ACTIVE' },
      },
    },
  });
  assert.deepEqual(signalThesisLines(messy), [
    { key: 'trend.htf', value: '2' },
    { key: 'zone.type', value: '7' },
    { key: 'zone.status', value: 'ACTIVE' },
  ]);
});

test('signalThesisLines returns an empty array when thesis is missing or malformed', () => {
  assert.deepEqual(signalThesisLines(signal({ payload: null })), []);
  assert.deepEqual(signalThesisLines(signal({ payload: {} })), []);
  assert.deepEqual(signalThesisLines(signal({ payload: { reason: 'trend_bull+smc_bos' } })), []);
  assert.deepEqual(signalThesisLines(signal({ payload: { thesis: 'nope' } })), []);
  assert.deepEqual(signalThesisLines(signal({ payload: { thesis: {} } })), []);
});

test('groupSignalsByTime groups by bar open time in seconds, preserving input order', () => {
  const a = signal({ id: 1, barTime: '2026-12-11T01:30:00Z' });
  const b = signal({ id: 2, barTime: '2026-12-11T01:45:00Z' });
  const c = signal({ id: 3, barTime: '2026-12-11T01:30:00Z', side: 'SELL' });
  const grouped = groupSignalsByTime([a, b, c]);
  assert.equal(grouped.size, 2);
  assert.deepEqual(
    grouped.get(Math.floor(Date.parse('2026-12-11T01:30:00Z') / 1000))?.map((s) => s.id),
    [1, 3],
  );
  assert.deepEqual(
    grouped.get(BAR_SEC)?.map((s) => s.id),
    [2],
  );
});

test('groupSignalsByTime drops signals whose barTime cannot be parsed', () => {
  const bad = signal({ id: 7, barTime: 'not-a-date' });
  const grouped = groupSignalsByTime([bad, signal({ id: 8 })]);
  assert.equal(grouped.size, 1);
  assert.deepEqual([...grouped.values()].flat().map((s) => s.id), [8]);
  assert.equal(groupSignalsByTime([]).size, 0);
});
