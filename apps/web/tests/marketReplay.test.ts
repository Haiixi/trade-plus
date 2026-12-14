import assert from 'node:assert/strict';
import test from 'node:test';

import {
  datetimeLocalToIso,
  defaultReplayAsOf,
  isoToDatetimeLocal,
  replayIntervalMs,
  replayScreenshotName,
  shiftReplayAsOf,
} from '../src/features/markets/marketReplay.ts';
import { sliceReplayState } from '../src/features/markets/replayState.ts';
import type { ChartStudySessionState } from '../src/features/markets/chartStudyState.ts';

test('replayIntervalMs maps common intervals and falls back to 1m', () => {
  assert.equal(replayIntervalMs('5m'), 5 * 60_000);
  assert.equal(replayIntervalMs('15m'), 15 * 60_000);
  assert.equal(replayIntervalMs('1h'), 60 * 60_000);
  assert.equal(replayIntervalMs('4h'), 4 * 60 * 60_000);
  assert.equal(replayIntervalMs('1d'), 24 * 60 * 60_000);
  assert.equal(replayIntervalMs('unknown'), 60_000);
});

test('datetime-local and ISO conversion keeps the same instant', () => {
  const iso = '2026-12-13T04:00:00.000Z';
  const local = isoToDatetimeLocal(iso);
  assert.equal(local.length, 16);
  const roundTrip = datetimeLocalToIso(local);
  assert.equal(Date.parse(roundTrip!), Date.parse(iso));
  assert.equal(datetimeLocalToIso(''), null);
  assert.equal(datetimeLocalToIso('not-a-date'), null);
});

test('shiftReplayAsOf steps by interval and keeps ISO form', () => {
  assert.equal(shiftReplayAsOf('2026-01-01T00:00:00.000Z', '15m', 1), '2026-01-01T00:15:00.000Z');
  assert.equal(shiftReplayAsOf('2026-01-01T00:00:00.000Z', '15m', -2), '2025-12-31T23:30:00.000Z');
  assert.equal(shiftReplayAsOf('2026-01-01T00:00:00.000Z', '4h', 1), '2026-01-01T04:00:00.000Z');
  // 非法值不抛错，原样返回
  assert.equal(shiftReplayAsOf('bad', '15m', 1), 'bad');
});

test('defaultReplayAsOf prefers the latest candle time', () => {
  assert.equal(
    defaultReplayAsOf('2026-12-13T12:00:00.000Z'),
    '2026-12-13T12:00:00.000Z',
  );
  // 无最新 K 线时回退当前时间，至少是合法 ISO
  assert.ok(Number.isFinite(Date.parse(defaultReplayAsOf(null))));
});

test('replayScreenshotName is filesystem-safe and includes context', () => {
  const name = replayScreenshotName(
    'BINANCE:SWAP:ETH-USDT',
    '15m',
    '2026-12-13T12:00:00.000Z',
  );
  assert.equal(
    name,
    'tradepulse-replay-BINANCE-SWAP-ETH-USDT-15m-2026-12-13T12-00-00-000Z.png',
  );
  assert.ok(name.endsWith('.png'));
  assert.ok(!name.includes(':'));
});

test('sliceReplayState hides future bars, points, events and invalidated objects', () => {
  const candle = (openTime: string, closeTime: string) => ({
    openTime,
    closeTime,
    open: '100',
    high: '101',
    low: '99',
    close: '100',
    volume: '1',
    state: 'confirmed',
  });
  const inst = {
    instanceId: 's1',
    paneId: 'main',
    sourceRef: null,
    sourceDigest: null,
    studyStatus: 'ready' as const,
    params: {},
    series: {
      line: {
        decl: { id: 'line', kind: 'line' as const, visible: true, gapPolicy: 'segments' },
        points: [
          { t: '2026-12-13T11:45:00Z', v: '1' },
          { t: '2026-12-13T12:00:00Z', v: '2' },
        ],
      },
    },
    fills: [],
    events: {
      a: { id: 'a', kind: 'bos', order: 1, anchorTime: '2026-12-13T11:45:00Z', observedAt: null, confirmedAt: null, state: 'confirmed', marker: null },
      b: { id: 'b', kind: 'bos', order: 1, anchorTime: '2026-12-13T12:00:00Z', observedAt: null, confirmedAt: null, state: 'confirmed', marker: null },
    },
    objects: {
      live: { id: 'live', type: 'orderBlock', anchorTime: '2026-12-13T11:30:00Z', firstVisibleTime: '2026-12-13T11:30:00Z' },
      future: { id: 'future', type: 'orderBlock', anchorTime: '2026-12-13T12:00:00Z', firstVisibleTime: '2026-12-13T12:00:00Z' },
      dead: { id: 'dead', type: 'orderBlock', anchorTime: '2026-12-13T11:00:00Z', firstVisibleTime: '2026-12-13T11:00:00Z', invalidateTime: '2026-12-13T12:00:00Z' },
    },
    candleColors: { '2026-12-13T11:45:00Z': '#ff0000', '2026-12-13T12:00:00Z': '#00ff00' },
  };
  const state = {
    sessionId: 'x',
    epoch: 'e',
    revision: 1,
    streamable: false,
    asOf: '2026-12-13T12:00:00Z',
    dataAsOf: null,
    candles: [
      candle('2026-12-13T11:45:00Z', '2026-12-13T12:00:00Z'),
      candle('2026-12-13T12:00:00Z', '2026-12-13T12:15:00Z'),
    ],
    hasMore: false,
    studies: { s1: inst },
    status: 'live' as const,
  } as unknown as ChartStudySessionState;

  const sliced = sliceReplayState(state, '2026-12-13T12:00:00Z');
  assert.equal(sliced.candles.length, 1);
  assert.equal(sliced.candles[0].openTime, '2026-12-13T11:45:00Z');
  assert.deepEqual(sliced.studies.s1.series.line.points.map((p) => p.t), [
    '2026-12-13T11:45:00Z',
  ]);
  assert.deepEqual(Object.keys(sliced.studies.s1.events), ['a']);
  assert.deepEqual(Object.keys(sliced.studies.s1.objects), ['live']);
  assert.deepEqual(Object.keys(sliced.studies.s1.candleColors), ['2026-12-13T11:45:00Z']);
});

