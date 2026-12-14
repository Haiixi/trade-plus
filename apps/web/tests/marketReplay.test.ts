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
