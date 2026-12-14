import assert from 'node:assert/strict';
import test from 'node:test';

import {
  alignDatetimeLocalToInterval,
  datetimeLocalToIso,
  defaultReplayAsOf,
  isoToDatetimeLocal,
  replayIntervalMs,
  replaySessionWindowEnd,
  replayScreenshotName,
  shiftReplayAsOf,
} from '../src/features/markets/marketReplay.ts';
import { sliceReplayState } from '../src/features/markets/replayState.ts';
import {
  clampReplayDockPosition,
  formatReplayDockTime,
  replayDockProgress,
  replaySeekIso,
} from '../src/features/markets/marketReplayDock.ts';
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

test('alignDatetimeLocalToInterval snaps the cutoff to candle boundaries', () => {
  assert.equal(alignDatetimeLocalToInterval('2026-12-12T18:01', '5m'), '2026-12-12T18:00');
  assert.equal(alignDatetimeLocalToInterval('2026-12-12T18:07', '5m'), '2026-12-12T18:05');
  assert.equal(alignDatetimeLocalToInterval('2026-12-12T18:14', '15m'), '2026-12-12T18:00');
  assert.equal(alignDatetimeLocalToInterval('2026-12-12T18:59', '1h'), '2026-12-12T18:00');
  assert.equal(alignDatetimeLocalToInterval('2026-12-12T19:30', '4h'), '2026-12-12T16:00');
  assert.equal(alignDatetimeLocalToInterval('2026-12-12T18:01', '1d'), '2026-12-12T18:00');
  assert.equal(alignDatetimeLocalToInterval('', '5m'), '');
});

test('defaultReplayAsOf prefers the latest candle time', () => {
  assert.equal(
    defaultReplayAsOf('2026-12-13T12:00:00.000Z'),
    '2026-12-13T12:00:00.000Z',
  );
  // 无最新 K 线时回退当前时间，至少是合法 ISO
  assert.ok(Number.isFinite(Date.parse(defaultReplayAsOf(null))));
});

test('replaySessionWindowEnd never exceeds the last closed candle', () => {
  const start = '2026-12-12T18:00:00.000Z';
  const now = Date.parse('2026-12-14T07:15:41.000Z');
  assert.equal(
    replaySessionWindowEnd(start, '15m', {
      now,
      lastClosedAt: '2026-12-14T07:00:00.000Z',
    }),
    '2026-12-14T07:00:00.000Z',
  );
  // 游标较早时保留完整 300 根前瞻，不受当前收盘时间影响
  assert.equal(
    replaySessionWindowEnd('2026-12-01T00:00:00.000Z', '15m', {
      now,
      lastClosedAt: '2026-12-14T07:00:00.000Z',
    }),
    '2026-12-04T03:00:00.000Z',
  );
  // 无收盘时间时向下对齐并留出时钟差余量
  assert.equal(
    replaySessionWindowEnd('2026-12-14T00:00:00.000Z', '15m', { now }),
    '2026-12-14T07:00:00.000Z',
  );
  // 非法起点原样返回
  assert.equal(replaySessionWindowEnd('bad', '15m', { now }), 'bad');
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

test('replayDockProgress maps the session window to 0..1', () => {
  assert.equal(
    replayDockProgress(
      '2026-12-12T00:00:00.000Z',
      '2026-12-12T04:00:00.000Z',
      '2026-12-12T01:00:00.000Z',
    ),
    0.25,
  );
  assert.equal(
    replayDockProgress(
      '2026-12-12T00:00:00.000Z',
      '2026-12-12T04:00:00.000Z',
      '2026-12-12T04:00:00.000Z',
    ),
    1,
  );
  assert.equal(replayDockProgress(null, 'x', 'y'), null);
  assert.equal(replayDockProgress('2026-12-12T04:00:00Z', '2026-12-12T00:00:00Z', 'x'), null);
  assert.equal(
    replayDockProgress(
      '2026-12-12T00:00:00.000Z',
      '2026-12-12T04:00:00.000Z',
      '2026-12-11T00:00:00.000Z',
    ),
    0,
  );
});

test('clampReplayDockPosition keeps the dock inside the viewport', () => {
  assert.deepEqual(clampReplayDockPosition(-20, 900, 400, 60, 1280, 720), {
    left: 8,
    top: 652,
  });
  assert.deepEqual(clampReplayDockPosition(1200, 10, 400, 60, 1280, 720), {
    left: 872,
    top: 10,
  });
  // 视口比控制条还窄时至少保留左侧留白，避免出现负坐标
  assert.deepEqual(clampReplayDockPosition(50, 50, 400, 60, 360, 200), {
    left: 8,
    top: 50,
  });
});

test('replaySeekIso maps slider fractions back to a clamped timestamp', () => {
  const start = '2026-12-12T00:00:00.000Z';
  const end = '2026-12-12T04:00:00.000Z';
  assert.equal(replaySeekIso(start, end, 0.25), '2026-12-12T01:00:00.000Z');
  assert.equal(replaySeekIso(start, end, -1), start);
  assert.equal(replaySeekIso(start, end, 2), end);
  assert.equal(replaySeekIso(start, end, Number.NaN), null);
  assert.equal(replaySeekIso(end, start, 0.5), null);
});

test('formatReplayDockTime uses local date/time and marks cross-year timestamps', () => {
  const sameYear = formatReplayDockTime(
    '2026-12-13T12:05:00.000Z',
    new Date('2026-12-14T00:00:00.000Z'),
  );
  assert.match(sameYear.date, /^\d{2}\/\d{2}$/);
  assert.match(sameYear.time, /^\d{2}:\d{2}$/);
  const crossYear = formatReplayDockTime(
    '2025-12-13T12:05:00.000Z',
    new Date('2026-12-14T00:00:00.000Z'),
  );
  assert.match(crossYear.date, /^2025\/\d{2}\/\d{2}$/);
  assert.equal(formatReplayDockTime(null).time, '--:--');
});

test('sliceReplayState hides future bars, unconfirmed events and unseen objects', () => {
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
  const event = (
    id: string,
    anchorTime: string,
    confirmedAt: string | null,
    observedAt: string | null = confirmedAt,
  ) => ({
    id,
    kind: 'bos',
    order: 1,
    anchorTime,
    observedAt,
    confirmedAt,
    state: 'confirmed',
    marker: null,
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
      closed: event('closed', '2026-12-13T11:45:00Z', '2026-12-13T12:00:00Z'),
      next: event('next', '2026-12-13T12:00:00Z', '2026-12-13T12:15:00Z'),
      observedOnly: event('observedOnly', '2026-12-13T11:45:00Z', null, '2026-12-13T12:15:00Z'),
    },
    objects: {
      // 11:45 首次产出，12:00 已收盘 → 可见
      live: {
        id: 'live',
        type: 'orderBlock',
        anchorTime: '2026-12-13T11:30:00Z',
        firstVisibleTime: '2026-12-13T11:30:00Z',
        firstSeenAt: '2026-12-13T11:45:00Z',
      },
      // 结构线锚点在 11:00，但 12:00 那根 bar 才首次产出 → 12:00 时不可见
      premature: {
        id: 'premature',
        type: 'bos',
        anchorTime: '2026-12-13T11:00:00Z',
        firstSeenAt: '2026-12-13T12:00:00Z',
        confirmTime: '2026-12-13T12:15:00Z',
        invalidateTime: '2026-12-13T12:00:00Z',
      },
      future: {
        id: 'future',
        type: 'orderBlock',
        anchorTime: '2026-12-13T12:00:00Z',
        firstVisibleTime: '2026-12-13T12:00:00Z',
        firstSeenAt: '2026-12-13T12:15:00Z',
      },
      // 已失效但属于历史：仍保留，交给渲染层按 invalidateTime 裁剪
      dead: {
        id: 'dead',
        type: 'orderBlock',
        anchorTime: '2026-12-13T11:00:00Z',
        firstVisibleTime: '2026-12-13T11:00:00Z',
        firstSeenAt: '2026-12-13T11:30:00Z',
        invalidateTime: '2026-12-13T12:00:00Z',
      },
      deleted: {
        id: 'deleted',
        type: 'orderBlock',
        status: 'deleted',
        anchorTime: '2026-12-13T11:00:00Z',
        firstSeenAt: '2026-12-13T11:30:00Z',
      },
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

  // 服务端时间不带毫秒，游标带毫秒：必须按时间值比较，而不是字典序
  const sliced = sliceReplayState(state, '2026-12-13T12:00:00.000Z');
  assert.equal(sliced.candles.length, 1);
  assert.equal(sliced.candles[0].openTime, '2026-12-13T11:45:00Z');
  assert.equal(sliced.candles[0].closeTime, '2026-12-13T12:00:00Z');
  assert.deepEqual(sliced.studies.s1.series.line.points.map((p) => p.t), [
    '2026-12-13T11:45:00Z',
  ]);
  assert.deepEqual(Object.keys(sliced.studies.s1.events), ['closed']);
  assert.deepEqual(Object.keys(sliced.studies.s1.objects).sort(), ['dead', 'live']);
  assert.deepEqual(Object.keys(sliced.studies.s1.candleColors), ['2026-12-13T11:45:00Z']);

  const next = sliceReplayState(state, '2026-12-13T12:30:00.000Z');
  assert.deepEqual(Object.keys(next.studies.s1.events).sort(), ['closed', 'next', 'observedOnly']);
  assert.deepEqual(Object.keys(next.studies.s1.objects).sort(), [
    'dead',
    'future',
    'live',
    'premature',
  ]);
});

test('sliceReplayState reconstructs object geometry from version history', () => {
  const inst = {
    instanceId: 's1',
    paneId: 'main',
    sourceRef: null,
    sourceDigest: null,
    studyStatus: 'ready' as const,
    params: {},
    series: {},
    fills: [],
    events: {},
    objects: {
      // 会话终点几何（未来）只作为兜底，有历史时不应被采用
      zone: {
        id: 'zone',
        type: 'premiumZone',
        anchorTime: '2026-12-13T13:00:00Z',
        firstSeenAt: '2026-12-13T13:00:00Z',
        price: { top: 999, bottom: 998 },
        status: 'active',
      },
    },
    objectHistory: [
      {
        id: 'zone',
        type: 'premiumZone',
        at: '2026-12-13T11:00:00Z',
        anchorTime: '2026-12-13T10:00:00Z',
        price: { top: 10, bottom: 9 },
        status: 'active',
      },
      {
        id: 'zone',
        type: 'premiumZone',
        at: '2026-12-13T12:00:00Z',
        anchorTime: '2026-12-13T11:30:00Z',
        price: { top: 20, bottom: 19 },
        status: 'active',
      },
      {
        id: 'gone',
        type: 'orderBlock',
        at: '2026-12-13T11:15:00Z',
        anchorTime: '2026-12-13T11:00:00Z',
        price: { top: 5, bottom: 4 },
        status: 'active',
      },
      {
        id: 'gone',
        type: 'orderBlock',
        at: '2026-12-13T12:15:00Z',
        status: 'deleted',
      },
    ],
    candleColors: {},
  };
  const state = {
    sessionId: 'x',
    epoch: 'e',
    revision: 1,
    streamable: false,
    asOf: '2026-12-13T14:00:00Z',
    dataAsOf: null,
    candles: [],
    hasMore: false,
    studies: { s1: inst },
    status: 'live' as const,
  } as unknown as ChartStudySessionState;

  const before = sliceReplayState(state, '2026-12-13T11:45:00.000Z');
  assert.deepEqual(before.studies.s1.objects.zone.price, { top: 10, bottom: 9 });
  assert.ok(before.studies.s1.objects.gone);

  // 12:00 的版本在 12:00 那根 bar 收盘后才可用
  const atOpen = sliceReplayState(state, '2026-12-13T12:00:00.000Z');
  assert.deepEqual(atOpen.studies.s1.objects.zone.price, { top: 10, bottom: 9 });

  const after = sliceReplayState(state, '2026-12-13T12:15:00.000Z');
  assert.deepEqual(after.studies.s1.objects.zone.price, { top: 20, bottom: 19 });
  assert.ok(after.studies.s1.objects.gone);

  const deleted = sliceReplayState(state, '2026-12-13T12:30:00.000Z');
  assert.equal(deleted.studies.s1.objects.gone, undefined);
  assert.ok(!('at' in deleted.studies.s1.objects.zone));
});
