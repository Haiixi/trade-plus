import assert from 'node:assert/strict';
import test from 'node:test';
import {
  applyPatch,
  applySnapshot,
  EVENT_GROUP_DEFAULT_VISIBLE,
  EVENT_GROUP_ORDER,
  eventCounts,
  eventGroup,
  eventsAt,
  isGap,
  mergeHistoryPage,
  objectGroupCounts,
  objectGroupOf,
  sessionCandleUpserts,
  studySourceKey,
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

test('eventCounts covers every event group per instance', () => {
  const state = applySnapshot(null, snapshot());
  const counts = eventCounts(state);
  assert.deepEqual(counts.trend, {
    reversal: 1,
    entry: 1,
    exit: 0,
    structure: 0,
    orderBlock: 0,
    equal: 0,
    levelBreak: 0,
    gap: 0,
  });
});

test('eventGroup maps the SMC kinds to their groups and stays null for unknown kinds', () => {
  // 超级趋势的三组保持原映射
  assert.equal(eventGroup('reversalUp'), 'reversal');
  assert.equal(eventGroup('reversalDown'), 'reversal');
  assert.equal(eventGroup('openLong'), 'entry');
  assert.equal(eventGroup('openShort'), 'entry');
  assert.equal(eventGroup('closeLong'), 'exit');
  assert.equal(eventGroup('closeShort'), 'exit');
  // SMC 的 16 个 kind
  assert.equal(eventGroup('bosUp'), 'structure');
  assert.equal(eventGroup('bosDown'), 'structure');
  assert.equal(eventGroup('chochUp'), 'structure');
  assert.equal(eventGroup('chochDown'), 'structure');
  assert.equal(eventGroup('fvgUp'), 'gap');
  assert.equal(eventGroup('fvgDown'), 'gap');
  assert.equal(eventGroup('eqhFormed'), 'equal');
  assert.equal(eventGroup('eqlFormed'), 'equal');
  assert.equal(eventGroup('obCreated'), 'orderBlock');
  assert.equal(eventGroup('obMitigated'), 'orderBlock');
  assert.equal(eventGroup('pdhBreak'), 'levelBreak');
  assert.equal(eventGroup('pdlBreak'), 'levelBreak');
  assert.equal(eventGroup('pwhBreak'), 'levelBreak');
  assert.equal(eventGroup('pwlBreak'), 'levelBreak');
  assert.equal(eventGroup('pmhBreak'), 'levelBreak');
  assert.equal(eventGroup('pmlBreak'), 'levelBreak');
  // 未知 kind 仍返回 null（照旧不受开关影响）
  assert.equal(eventGroup('mystery'), null);
  assert.equal(eventGroup(''), null);
});

test('EVENT_GROUP_ORDER fixes the panel order and EVENT_GROUP_DEFAULT_VISIBLE hides all 5 SMC groups while keeping SuperTrend visible', () => {
  assert.deepEqual(EVENT_GROUP_ORDER, [
    'reversal',
    'entry',
    'exit',
    'structure',
    'orderBlock',
    'equal',
    'levelBreak',
    'gap',
  ]);
  assert.deepEqual(EVENT_GROUP_DEFAULT_VISIBLE, {
    reversal: true,
    entry: true,
    exit: true,
    structure: false,
    orderBlock: false,
    equal: false,
    levelBreak: false,
    gap: false,
  });
});

test('studySourceKey prefers the stable source ref and falls back to the instanceId', () => {
  assert.equal(studySourceKey({ sourceRef: { kind: 'artifact', artifactId: 'art1' }, instanceId: 's0' }), 'a:art1');
  assert.equal(studySourceKey({ sourceRef: { kind: 'indicator', publicId: 'ind9' }, instanceId: 'm0' }), 'i:ind9');
  // 其它/空（无 sourceRef、strategy 等未知 kind）→ 回退 instanceId
  assert.equal(studySourceKey({ sourceRef: null, instanceId: 's3' }), 's3');
  assert.equal(
    studySourceKey({ sourceRef: { kind: 'strategy', publicId: 'p1', versionNo: 2 }, instanceId: 's4' }),
    's4',
  );
});

test('objectGroupOf maps SMC object types to their category keys; unknown types group by themselves', () => {
  assert.equal(objectGroupOf('swingHigh'), 'swing');
  assert.equal(objectGroupOf('swingLow'), 'swing');
  assert.equal(objectGroupOf('bos'), 'structure');
  assert.equal(objectGroupOf('choch'), 'structure');
  assert.equal(objectGroupOf('orderBlock'), 'orderBlock');
  assert.equal(objectGroupOf('fvgUp'), 'fvg');
  assert.equal(objectGroupOf('fvgDown'), 'fvg');
  assert.equal(objectGroupOf('equalHighs'), 'equal');
  assert.equal(objectGroupOf('equalLows'), 'equal');
  assert.equal(objectGroupOf('premiumZone'), 'zone');
  assert.equal(objectGroupOf('discountZone'), 'zone');
  assert.equal(objectGroupOf('equilibrium'), 'zone');
  assert.equal(objectGroupOf('prevDayHigh'), 'prevLevel');
  assert.equal(objectGroupOf('prevWeekLow'), 'prevLevel');
  assert.equal(objectGroupOf('prevMonthHigh'), 'prevLevel');
  assert.equal(objectGroupOf('prevDayHighPreview'), 'prevLevelPreview');
  assert.equal(objectGroupOf('prevMonthLowPreview'), 'prevLevelPreview');
  // 不在表里的 type 以它自身作为类别键
  assert.equal(objectGroupOf('mystery'), 'mystery');
});

test('objectGroupCounts counts live objects per instance and category', () => {
  const state = applySnapshot(null, snapshot());
  const r = applyPatch(state, patchFrame({}, [
    { op: 'object.upsert', instanceId: 'trend', row: { id: 'ob:1', type: 'orderBlock', status: 'active' } },
    { op: 'object.upsert', instanceId: 'trend', row: { id: 'fvg:1', type: 'fvgUp', status: 'active' } },
    { op: 'object.upsert', instanceId: 'trend', row: { id: 'fvg:2', type: 'fvgDown', status: 'active' } },
    { op: 'object.upsert', instanceId: 'trend', row: { id: 'x:1', type: 'mystery', status: 'active' } },
  ]));
  const counts = objectGroupCounts(r.state!);
  assert.deepEqual(counts.trend, { orderBlock: 1, fvg: 2, mystery: 1 });
  // 无对象的实例得到空计数表（用全新快照：applyPatch 会原位归并共享的实例对象）
  assert.deepEqual(objectGroupCounts(applySnapshot(null, snapshot())).trend, {});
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

// ---- 历史翻页合并（AC-07）：只补旧数据，实时侧同 key 记录不被覆盖 ----

function historyPage(overrides: Partial<{
  sessionId: string;
  epoch: string;
  nextCursor: string | null;
  candles: ChartCandleRow[];
  studies: Array<{
    instanceId: string;
    points: Record<string, Array<{ t: string; v: string | null; segmentId?: string }>>;
    events: unknown[];
    objects?: Array<{
      id: string;
      type: string;
      status?: string;
      price?: { value: number } | { top: number; bottom: number };
      anchorTime?: string;
    }>;
  }>;
}> = {}) {
  return {
    sessionId: overrides.sessionId ?? 'cs1',
    epoch: overrides.epoch ?? 'e1',
    nextCursor: overrides.nextCursor === undefined ? 'cur_next' : overrides.nextCursor,
    candles: overrides.candles ?? [candle('2026-11-26T23:55:00Z', '99')],
    studies: overrides.studies ?? [
      {
        instanceId: 'trend',
        points: { lower: [{ t: '2026-11-26T23:55:00Z', v: '95', segmentId: 'up0' }] },
        events: [],
      },
    ],
  };
}

test('mergeHistoryPage: older candles prepend, stay sorted, duplicates keep the live row', () => {
  const state = applySnapshot(null, snapshot());
  const page = historyPage({
    candles: [
      candle('2026-11-26T23:55:00Z', '99'),
      // 与实时侧同 key：实时值（101）必须赢，不能被历史页覆盖
      candle('2026-11-27T00:05:00Z', '111'),
    ],
  });
  const merged = mergeHistoryPage(state, page);
  assert.equal(merged.accepted, true);
  assert.equal(merged.candlesAdded, 1);
  assert.deepEqual(
    merged.state.candles.map((c) => c.openTime),
    ['2026-11-26T23:55:00Z', '2026-11-27T00:00:00Z', '2026-11-27T00:05:00Z'],
  );
  assert.equal(merged.state.candles[2].close, '101');
  assert.equal(merged.state.candles[0].close, '99');
  // revision / asOf 不变（历史页不代表新版本）
  assert.equal(merged.state.revision, state.revision);
  assert.equal(merged.state.asOf, state.asOf);
});

test('mergeHistoryPage: older points prepend per series and existing points win', () => {
  const state = applySnapshot(null, snapshot());
  const page = historyPage({
    studies: [
      {
        instanceId: 'trend',
        points: {
          lower: [
            { t: '2026-11-26T23:50:00Z', v: '94', segmentId: 'up0' },
            { t: '2026-11-27T00:00:00Z', v: '999', segmentId: 'up0' },
          ],
          hl2: [{ t: '2026-11-26T23:50:00Z', v: '97', segmentId: 'src0' }],
          unknownSeries: [{ t: '2026-11-26T23:50:00Z', v: '1' }],
        },
        events: [],
      },
    ],
  });
  const merged = mergeHistoryPage(state, page);
  const lower = merged.state.studies.trend.series.lower.points;
  assert.deepEqual(
    lower.map((p) => p.t),
    ['2026-11-26T23:50:00Z', '2026-11-27T00:00:00Z', '2026-11-27T00:05:00Z'],
  );
  assert.equal(lower[1].v, '96'); // 实时侧原值
  assert.equal(lower[0].v, '94');
  assert.equal(merged.state.studies.trend.series.hl2.points.length, 2);
  assert.equal(merged.state.studies.trend.series.unknownSeries, undefined);
});

test('mergeHistoryPage: older events are added by id, existing events win', () => {
  const state = applySnapshot(null, snapshot());
  const page = historyPage({
    studies: [
      {
        instanceId: 'trend',
        points: {},
        events: [
          { id: 'trend-0001', kind: 'reversalUp', order: 0, anchorTime: '2026-11-27T00:00:00Z', observedAt: null, confirmedAt: null, state: 'confirmed', marker: null },
          { id: 'trend-0000', kind: 'reversalDown', order: 0, anchorTime: '2026-11-26T23:55:00Z', observedAt: null, confirmedAt: null, state: 'confirmed', marker: null },
        ],
      },
    ],
  });
  const originalKind = state.studies.trend.events['trend-0001'].kind;
  const merged = mergeHistoryPage(state, page);
  assert.ok('trend-0000' in merged.state.studies.trend.events);
  assert.ok('trend-0001' in merged.state.studies.trend.events);
  // 已存在的 id 不被历史页覆盖
  assert.equal(merged.state.studies.trend.events['trend-0001'].kind, originalKind);
});

test('mergeHistoryPage: 当前状态对象（前日/周/月高低等）不被历史页重复并入', () => {
  const base = snapshot();
  base.studies[0].objects = [
    {
      id: 'prev:week:high:2967',
      type: 'prevWeekHigh',
      status: 'confirmed',
      price: { value: 65679.2 },
      anchorTime: '2026-11-16T00:00:00Z',
    },
  ];
  const state = applySnapshot(null, base);
  const page = historyPage({
    studies: [
      {
        instanceId: 'trend',
        points: {},
        events: [],
        objects: [
          {
            id: 'prev:week:high:2924',
            type: 'prevWeekHigh',
            status: 'confirmed',
            price: { value: 93614.1 },
            anchorTime: '2026-10-01T00:00:00Z',
          },
          {
            id: 'structure:bos:bull:swing:1',
            type: 'bos',
            status: 'confirmed',
            price: { value: 100 },
            anchorTime: '2026-11-26T00:00:00Z',
          },
        ],
      },
    ],
  });
  const merged = mergeHistoryPage(state, page);
  // 旧周期的同一类高低点不进入会话，避免翻页后出现「多个前日/周/月高低点」
  assert.ok(!('prev:week:high:2924' in merged.state.studies.trend.objects));
  assert.equal(
    (merged.state.studies.trend.objects['prev:week:high:2967'].price as { value: number }).value,
    65679.2,
  );
  // 普通历史对象（结构线）仍按 id 补入
  assert.ok('structure:bos:bull:swing:1' in merged.state.studies.trend.objects);
});

test('mergeHistoryPage: rejects another session/epoch and reports hasMore from the cursor', () => {
  const state = applySnapshot(null, snapshot());
  const rejected = mergeHistoryPage(state, historyPage({ epoch: 'e2' }));
  assert.equal(rejected.accepted, false);
  assert.equal(rejected.state, state);

  const last = mergeHistoryPage(state, historyPage({ nextCursor: null }));
  assert.equal(last.accepted, true);
  assert.equal(last.hasMore, false);
  assert.equal(last.state.hasMore, false);

  const more = mergeHistoryPage(state, historyPage({ nextCursor: 'cur_more' }));
  assert.equal(more.hasMore, true);
  assert.equal(more.state.hasMore, true);
});

test('applySnapshot: page.hasMore becomes state.hasMore', () => {
  const withMore = snapshot();
  withMore.page = { beforeExclusive: '2026-11-27T00:05:00Z', hasMore: true };
  assert.equal(applySnapshot(null, withMore).hasMore, true);
  const withoutPage = snapshot();
  delete withoutPage.page;
  assert.equal(applySnapshot(null, withoutPage).hasMore, false);
});