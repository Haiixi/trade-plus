import assert from 'node:assert/strict';
import test from 'node:test';
import {
  applyPatch,
  applySnapshot,
  eventCounts,
  eventsAt,
  isGap,
  sessionCandleUpserts,
} from '../src/features/markets/chartStudyState.ts';
import type {
  ChartCandleRow,
  ChartPatchFrame,
  ChartStudySnapshot,
} from '../src/features/markets/chartStudiesApi.ts';

function candle(openTime: string, close: string): ChartCandleRow {
  return {
    openTime,
    closeTime: openTime.replace('T00:00', 'T00:05').replace('T00:05', 'T00:10'),
    open: '100',
    high: '104',
    low: '99',
    close,
    volume: '18',
    state: 'confirmed',
  };
}

function snapshot(): ChartStudySnapshot {
  return {
    schemaVersion: 2,
    sessionId: 'cs1',
    epoch: 'e1',
    revision: 10,
    snapshotToken: 'tok10',
    instrumentId: 'BINANCE:SPOT:BTCUSDT',
    interval: '5m',
    mode: 'confirmed',
    streamable: true,
    asOf: '2026-11-27T00:05:00Z',
    dataAsOf: '2026-11-27T00:05:00Z',
    candles: [candle('2026-11-27T00:05:00Z', '101'), candle('2026-11-27T00:00:00Z', '100')],
    studies: [
      {
        instanceId: 'trend',
        paneId: 'main',
        sourceRef: { kind: 'artifact', artifactId: 'art1' },
        sourceDigest: 'aa',
        status: 'ready',
        params: { factor: 6 },
        series: [
          {
            id: 'lower',
            kind: 'line',
            visible: true,
            gapPolicy: 'segments',
            style: { color: '#E84A54', width: 2 },
            points: [
              { t: '2026-11-27T00:05:00Z', v: '97', segmentId: 'up1' },
              { t: '2026-11-27T00:00:00Z', v: '96', segmentId: 'up1' },
            ],
          },
          {
            id: 'hl2',
            kind: 'line',
            visible: false,
            gapPolicy: 'segments',
            points: [{ t: '2026-11-27T00:00:00Z', v: '98', segmentId: 'src1' }],
          },
        ],
        fills: [
          {
            id: 'upFill',
            a: 'lower',
            b: 'hl2',
            gapPolicy: 'intersection',
            style: { color: '#E84A54', opacity: 0.1 },
          },
        ],
        objects: [],
        events: [
          {
            id: 'trend-0002',
            kind: 'openShort',
            order: 1,
            anchorTime: '2026-11-27T00:05:00Z',
            observedAt: '2026-11-27T00:05:00Z',
            confirmedAt: '2026-11-27T00:05:00Z',
            state: 'confirmed',
            marker: {
              position: 'aboveBar',
              shape: 'labelDown',
              text: '开空',
              color: '#E84A54',
              size: 'small',
            },
          },
          {
            id: 'trend-0001',
            kind: 'reversalDown',
            order: 0,
            anchorTime: '2026-11-27T00:05:00Z',
            observedAt: '2026-11-27T00:05:00Z',
            confirmedAt: null,
            state: 'confirmed',
            marker: {
              position: 'aboveBar',
              shape: 'labelDown',
              text: '形态出',
              color: '#E84A54',
              size: 'tiny',
            },
          },
        ],
      },
    ],
  };
}

function patchFrame(overrides: Partial<ChartPatchFrame>, ops: ChartPatchFrame['ops']): ChartPatchFrame {
  return {
    type: 'chart.patch',
    schemaVersion: 2,
    sessionId: 'cs1',
    epoch: 'e1',
    baseRevision: 10,
    revision: 11,
    asOf: '2026-11-27T00:10:00Z',
    ops,
    ...overrides,
  };
}

test('applySnapshot builds sorted, keyed state from a snapshot', () => {
  const state = applySnapshot(null, snapshot());
  assert.equal(state.sessionId, 'cs1');
  assert.equal(state.epoch, 'e1');
  assert.equal(state.revision, 10);
  assert.equal(state.status, 'live');
  // K 线按 openTime 升序（快照故意乱序给出）
  assert.deepEqual(
    state.candles.map((c) => c.openTime),
    ['2026-11-27T00:00:00Z', '2026-11-27T00:05:00Z'],
  );
  const inst = state.studies.trend;
  assert.equal(inst.studyStatus, 'ready');
  assert.deepEqual(inst.params, { factor: 6 });
  // 序列点按 t 升序
  assert.deepEqual(
    inst.series.lower.points.map((p) => p.t),
    ['2026-11-27T00:00:00Z', '2026-11-27T00:05:00Z'],
  );
  // 隐藏序列保留声明与点值（供填充使用）
  assert.equal(inst.series.hl2.decl.visible, false);
  assert.equal(inst.series.hl2.points.length, 1);
  // 事件按 id 键控
  assert.ok(inst.events['trend-0001']);
  assert.ok(inst.events['trend-0002']);
  assert.equal(inst.fills.length, 1);
});

test('applies patches in order: candles, points, events', () => {
  const state = applySnapshot(null, snapshot());
  const first = patchFrame({}, [
    {
      op: 'candle.upsert',
      row: candle('2026-11-27T00:10:00Z', '102'),
    },
    { op: 'series.point.upsert', instanceId: 'trend', seriesId: 'lower', row: { t: '2026-11-27T00:10:00Z', v: '98', segmentId: 'up1' } },
    {
      op: 'event.upsert',
      instanceId: 'trend',
      row: {
        id: 'trend-0003',
        kind: 'closeShort',
        order: 2,
        anchorTime: '2026-11-27T00:10:00Z',
        observedAt: '2026-11-27T00:10:00Z',
        confirmedAt: null,
        state: 'confirmed',
        marker: null,
      },
    },
  ]);
  const r1 = applyPatch(state, first);
  assert.equal(r1.outcome, 'applied');
  assert.ok(r1.state);
  assert.equal(r1.state.revision, 11);
  assert.deepEqual(
    r1.state.candles.map((c) => c.openTime),
    ['2026-11-27T00:00:00Z', '2026-11-27T00:05:00Z', '2026-11-27T00:10:00Z'],
  );
  assert.deepEqual(
    r1.state.studies.trend.series.lower.points.map((p) => p.t),
    ['2026-11-27T00:00:00Z', '2026-11-27T00:05:00Z', '2026-11-27T00:10:00Z'],
  );
  assert.ok(r1.state.studies.trend.events['trend-0003']);
  assert.equal(r1.state.asOf, '2026-11-27T00:10:00Z');

  const second = patchFrame({ baseRevision: 11, revision: 12 }, [
    { op: 'candle.delete', openTime: '2026-11-27T00:00:00Z' },
    { op: 'series.point.delete', instanceId: 'trend', seriesId: 'lower', t: '2026-11-27T00:00:00Z' },
    { op: 'event.delete', instanceId: 'trend', id: 'trend-0001' },
  ]);
  const r2 = applyPatch(r1.state, second);
  assert.equal(r2.outcome, 'applied');
  assert.ok(r2.state);
  assert.equal(r2.state.revision, 12);
  assert.deepEqual(
    r2.state.candles.map((c) => c.openTime),
    ['2026-11-27T00:05:00Z', '2026-11-27T00:10:00Z'],
  );
  assert.deepEqual(
    r2.state.studies.trend.series.lower.points.map((p) => p.t),
    ['2026-11-27T00:05:00Z', '2026-11-27T00:10:00Z'],
  );
  assert.equal(r2.state.studies.trend.events['trend-0001'], undefined);
  assert.ok(r2.state.studies.trend.events['trend-0003']);
});

test('replaces an existing point in place (upsert by t)', () => {
  const state = applySnapshot(null, snapshot());
  const r = applyPatch(
    state,
    patchFrame({}, [
      {
        op: 'series.point.upsert',
        instanceId: 'trend',
        seriesId: 'lower',
        row: { t: '2026-11-27T00:00:00Z', v: '96.5', segmentId: 'up1' },
      },
    ]),
  );
  assert.equal(r.outcome, 'applied');
  const points = r.state!.studies.trend.series.lower.points;
  assert.equal(points.length, 2);
  assert.equal(points[0].v, '96.5');
});

test('ignores stale and duplicate revisions', () => {
  const state = applySnapshot(null, snapshot());
  const first = applyPatch(state, patchFrame({}, [
    { op: 'candle.upsert', row: candle('2026-11-27T00:10:00Z', '102') },
  ]));
  assert.equal(first.outcome, 'applied');
  const replay = applyPatch(first.state, patchFrame({ revision: 11 }, []));
  assert.equal(replay.outcome, 'ignored');
  assert.equal(replay.state!.revision, 11);
  const stale = applyPatch(first.state, patchFrame({ revision: 9 }, []));
  assert.equal(stale.outcome, 'ignored');
  assert.equal(stale.state!.candles.length, 3);
});

test('ignores foreign session or epoch frames', () => {
  const state = applySnapshot(null, snapshot());
  const otherSession = applyPatch(
    state,
    patchFrame({ sessionId: 'cs2' }, [{ op: 'candle.upsert', row: candle('2026-11-27T00:10:00Z', '102') }]),
  );
  assert.equal(otherSession.outcome, 'ignored');
  assert.equal(otherSession.state!.candles.length, 2);
  const otherEpoch = applyPatch(
    state,
    patchFrame({ epoch: 'e2' }, [{ op: 'candle.upsert', row: candle('2026-11-27T00:10:00Z', '102') }]),
  );
  assert.equal(otherEpoch.outcome, 'ignored');
  assert.equal(otherEpoch.state!.candles.length, 2);
});

test('isGap detects baseRevision mismatch only for forward frames', () => {
  const state = applySnapshot(null, snapshot());
  assert.equal(
    isGap(patchFrame({ baseRevision: 9, revision: 12 }, []), state),
    true,
    'forward frame whose baseRevision is not the applied revision is a gap',
  );
  assert.equal(
    isGap(patchFrame({ baseRevision: 10, revision: 11 }, []), state),
    false,
    'in-order frame is not a gap',
  );
  assert.equal(
    isGap(patchFrame({ baseRevision: 10, revision: 9 }, []), state),
    false,
    'stale frame is ignored, not a gap',
  );
  assert.equal(
    isGap(patchFrame({ sessionId: 'cs2', baseRevision: 9, revision: 12 }, []), state),
    false,
    'foreign session is not a gap',
  );
  assert.equal(isGap(patchFrame({ baseRevision: 10, revision: 11 }, []), null), false);
});

test('eventCounts groups reversal/entry/exit per instance', () => {
  const state = applySnapshot(null, snapshot());
  const counts = eventCounts(state);
  assert.deepEqual(counts.trend, { reversal: 1, entry: 1, exit: 0 });
});

test('eventsAt filters by anchorTime and orders by (order, id)', () => {
  const state = applySnapshot(null, snapshot());
  const at = eventsAt(state, 'trend', '2026-11-27T00:05:00Z');
  assert.deepEqual(at.map((ev) => ev.id), ['trend-0001', 'trend-0002']);
  assert.deepEqual(eventsAt(state, 'trend', '2026-11-27T00:00:00Z'), []);
  assert.deepEqual(eventsAt(state, 'missing', '2026-11-27T00:05:00Z'), []);
});

test('sessionCandleUpserts extracts candle rows from a patch', () => {
  const frame = patchFrame({}, [
    { op: 'candle.upsert', row: candle('2026-11-27T00:10:00Z', '102') },
    { op: 'candle.upsert', row: candle('2026-11-27T00:15:00Z', '103') },
    { op: 'series.point.upsert', instanceId: 'trend', seriesId: 'lower', row: { t: '2026-11-27T00:10:00Z', v: '98', segmentId: 'up1' } },
  ]);
  const rows = sessionCandleUpserts(frame);
  assert.deepEqual(
    rows.map((r) => r.openTime),
    ['2026-11-27T00:10:00Z', '2026-11-27T00:15:00Z'],
  );
  assert.equal(rows[0].close, '102');
});

test('study.status op flips studyStatus used by the layer panel', () => {
  const warm = snapshot();
  warm.studies[0].status = 'warmingUp';
  const state = applySnapshot(null, warm);
  assert.equal(state.studies.trend.studyStatus, 'warmingUp');

  const r = applyPatch(state, patchFrame({}, [
    {
      op: 'candle.upsert',
      row: candle('2026-11-27T00:10:00Z', '102'),
    },
    { op: 'study.status', instanceId: 'trend', status: 'ready' },
  ]));
  assert.equal(r.outcome, 'applied');
  assert.equal(r.state!.studies.trend.studyStatus, 'ready');
  // 会话级 status 与其他实例不受影响
  assert.equal(r.state!.status, 'live');
  assert.equal(r.state!.studies.trend.series.lower.points.length, 2);
});

test('study.status replayed on reconnect converges and duplicate patch is ignored', () => {
  const warm = snapshot();
  warm.studies[0].status = 'warmingUp';
  const state = applySnapshot(null, warm);
  const flip = patchFrame({}, [{ op: 'study.status', instanceId: 'trend', status: 'ready' }]);

  const first = applyPatch(state, flip);
  assert.equal(first.outcome, 'applied');
  assert.equal(first.state!.studies.trend.studyStatus, 'ready');
  // 断线补发：同一快照基线重放同一帧（补丁原文）→ 终态一致
  const replay = applyPatch(state, flip);
  assert.equal(replay.outcome, 'applied');
  assert.equal(replay.state!.studies.trend.studyStatus, 'ready');
  // 重复补丁（revision <= 已应用）被忽略，状态保持
  const dup = applyPatch(first.state!, flip);
  assert.equal(dup.outcome, 'ignored');
  assert.equal(dup.state!.revision, first.state!.revision);
  assert.equal(dup.state!.studies.trend.studyStatus, 'ready');
});
