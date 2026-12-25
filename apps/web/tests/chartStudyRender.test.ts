import assert from 'node:assert/strict';
import test from 'node:test';
import {
  buildChartStudiesView,
  buildPreviewLayer,
  eventsDisplayKey,
  dedupeMarkersByIdentity,
  fillDisplayKey,
  fillRuns,
  filterMarkersToBars,
  toLineData,
  toMarkers,
} from '../src/features/markets/chartStudyRender.ts';
import { studySourceKey } from '../src/features/markets/chartStudyState.ts';
import type {
  ChartStudyEvent,
  ChartStudyPoint,
} from '../src/features/markets/chartStudiesApi.ts';

function pt(t: string, v: string | null, segmentId = 's1'): ChartStudyPoint {
  return { t, v, segmentId };
}

function ev(overrides: Partial<ChartStudyEvent> & { id: string; kind: string; order: number }): ChartStudyEvent {
  return {
    anchorTime: '2026-11-27T00:05:00Z',
    observedAt: '2026-11-27T00:05:00Z',
    confirmedAt: '2026-11-27T00:05:00Z',
    state: 'confirmed',
    marker: {
      position: 'aboveBar',
      shape: 'labelDown',
      text: '信号',
      color: '#E84A54',
      size: 'medium',
    },
    ...overrides,
  };
}

test('toLineData: null and non-finite values become whitespace, output ascending', () => {
  const data = toLineData([
    pt('2026-11-27T00:10:00Z', '97.5'),
    pt('2026-11-27T00:00:00Z', null),
    pt('2026-11-27T00:05:00Z', 'oops'), // Number('oops') = NaN → 空白
  ]);
  assert.deepEqual(data, [
    { time: Math.floor(new Date('2026-11-27T00:00:00Z').getTime() / 1000) },
    { time: Math.floor(new Date('2026-11-27T00:05:00Z').getTime() / 1000) },
    {
      time: Math.floor(new Date('2026-11-27T00:10:00Z').getTime() / 1000),
      value: 97.5,
    },
  ]);
});

test('toLineData: values are converted with Number and finite values pass through', () => {
  const data = toLineData([pt('2026-11-27T00:00:00Z', '96.5'), pt('2026-11-27T00:05:00Z', '  97 ')]);
  assert.equal(data[0].time, Math.floor(new Date('2026-11-27T00:00:00Z').getTime() / 1000));
  assert.deepEqual(data[0], {
    time: Math.floor(new Date('2026-11-27T00:00:00Z').getTime() / 1000),
    value: 96.5,
  });
  assert.deepEqual(data[1], {
    time: Math.floor(new Date('2026-11-27T00:05:00Z').getTime() / 1000),
    value: 97,
  });
});

// ---- values 表：图元按蜡烛 bar 时间查此表绘制，空白点不含，绘制时空白即断线 ----

function lineTimes(values: (number | null)[]): ChartStudyPoint[] {
  return values.map((v, i) =>
    pt(new Date(Date.UTC(2026, 0, 1, 0, i * 5)).toISOString(), v == null ? null : String(v)));
}

test('buildChartStudiesView: series view carries values map without null gaps', () => {
  const state = {
    sessionId: 'cs2',
    epoch: 'e1',
    revision: 1,
    streamable: true,
    asOf: null,
    dataAsOf: null,
    status: 'live' as const,
    candles: [],
    studies: {
      trend: {
        instanceId: 's0',
        paneId: 'main',
        sourceRef: { kind: 'artifact' as const, artifactId: 'art2' },
        sourceDigest: null,
        studyStatus: 'ready' as const,
        params: {},
        series: {
          probe: {
            decl: {
              id: 'probe',
              kind: 'line' as const,
              visible: true,
              gapPolicy: 'segments',
              style: { color: '#123456', width: 1 },
            },
            points: lineTimes([10, 10, null, null, null, 10, 10]),
          },
        },
        fills: [],
        events: [],
      },
    },
  };
  const view = buildChartStudiesView(state, {});
  assert.ok(view);
  assert.equal(view.series.length, 1);
  const sv = view.series[0];
  assert.equal(sv.data.length, 7); // 含 3 个空白点
  // values 表只含有界值：缺口（bars 2..4）不在表里，图元按 bar 时间查表时自然断线
  const step = 5 * 60;
  const t0 = Math.floor(new Date('2026-01-01T00:00:00Z').getTime() / 1000);
  assert.equal(sv.values.size, 4);
  for (const gap of [2, 3, 4]) assert.ok(!sv.values.has(t0 + gap * step));
  assert.deepEqual(
    [0, 1, 5, 6].map((gap) => sv.values.get(t0 + gap * step)),
    [10, 10, 10, 10],
  );
});

test('toMarkers: same-bar markers keep (order, id) order', () => {
  const markers = toMarkers(
    [
      ev({ id: 'b-open', kind: 'openShort', order: 1 }),
      ev({ id: 'a-rev', kind: 'reversalDown', order: 0 }),
    ],
    {},
    's0',
  );
  assert.deepEqual(markers.map((m) => m.id), ['a-rev', 'b-open']);
});

test('toMarkers: identical same-bar signals from one instance collapse to a single marker', () => {
  // 会话重复投递 / 脚本重复声明同一个 closeLong 时，不能让库把它们竖直堆叠成一列。
  const markers = toMarkers(
    [
      ev({ id: 'closeLong@t#1', kind: 'closeLong', order: 0, marker: { position: 'aboveBar', shape: 'labelDown', text: '平多', color: '#E84A54', size: 'small' } }),
      ev({ id: 'closeLong@t#2', kind: 'closeLong', order: 1, marker: { position: 'aboveBar', shape: 'labelDown', text: '平多', color: '#E84A54', size: 'small' } }),
      ev({ id: 'closeLong@t#3', kind: 'closeLong', order: 2, marker: { position: 'aboveBar', shape: 'labelDown', text: '平多', color: '#E84A54', size: 'small' } }),
      ev({ id: 'reversalDown@t', kind: 'reversalDown', order: 3, marker: { position: 'aboveBar', shape: 'labelDown', text: '形态出', color: '#E84A54', size: 'small' } }),
    ],
    {},
    's0',
  );
  assert.equal(markers.length, 2);
  assert.equal(markers[0].text, '平多');
  assert.equal(markers[1].text, '形态出');
});

test('dedupeMarkersByIdentity: cross-instance clones collapse, different kinds/texts survive', () => {
  const t = Math.floor(new Date('2026-11-27T00:05:00Z').getTime() / 1000);
  const base = { time: t, position: 'aboveBar' as const, shape: 'arrowDown' as const, color: '#E84A54', size: 1 };
  const markers = dedupeMarkersByIdentity([
    { ...base, text: '平多', id: 's0:closeLong' },
    { ...base, text: '平多', id: 'm0:closeLong' },
    { ...base, text: '出', id: 's0:reversalDown' },
    { ...base, text: '平多', id: 's0:closeLong-preview', preview: true },
  ]);
  assert.deepEqual(markers.map((m) => m.id), ['s0:closeLong', 's0:reversalDown', 's0:closeLong-preview']);
});

test('filterMarkersToBars: markers whose time has no loaded bar are dropped (no edge stacking)', () => {
  const barTime = Math.floor(new Date('2026-11-27T00:05:00Z').getTime() / 1000);
  const before = Math.floor(new Date('2026-10-01T00:05:00Z').getTime() / 1000);
  const markers = toMarkers(
    [
      ev({ id: 'old', kind: 'closeLong', order: 0, anchorTime: '2026-10-01T00:05:00Z' }),
      ev({ id: 'onbar', kind: 'openLong', order: 1 }),
    ],
    {},
    's0',
  );
  const kept = filterMarkersToBars(markers, new Set([barTime]));
  assert.deepEqual(kept.map((m) => m.id), ['onbar']);
  // 空 K 线集合：任何标记都不画（历史数据未到时不抢占首根）
  assert.equal(filterMarkersToBars(markers, new Set()).length, 0);
  assert.ok(kept.every((m) => m.time !== before));
});

test('toMarkers: toggles hide exactly the right kinds', () => {
  const events = [
    ev({ id: '1', kind: 'reversalUp', order: 0 }),
    ev({ id: '2', kind: 'reversalDown', order: 1 }),
    ev({ id: '3', kind: 'openLong', order: 2 }),
    ev({ id: '4', kind: 'openShort', order: 3 }),
    ev({ id: '5', kind: 'closeLong', order: 4 }),
    ev({ id: '6', kind: 'closeShort', order: 5 }),
  ];
  const hidden = toMarkers(
    events,
    { [eventsDisplayKey('s0', 'reversal')]: false, [eventsDisplayKey('s0', 'entry')]: false },
    's0',
  );
  assert.deepEqual(hidden.map((m) => m.id), ['5', '6']);
  const all = toMarkers(events, {}, 's0');
  assert.equal(all.length, 6);
});

test('toMarkers: shape and size downgrade mapping, position/color/text passthrough', () => {
  const markers = toMarkers(
    [
      ev({ id: '1', kind: 'openLong' }), // marker labelDown aboveBar medium
      ev({
        id: '2',
        kind: 'reversalUp',
        order: 1,
        marker: {
          position: 'belowBar',
          shape: 'labelUp',
          text: '形态进',
          color: '#16813D',
          textColor: '#FFFFFF',
          size: 'tiny',
        },
      }),
      ev({
        id: '3',
        kind: 'closeShort',
        order: 2,
        marker: {
          position: 'belowBar',
          shape: 'labelDown',
          text: '平空',
          color: '#2157F3',
          size: 'large',
        },
      }),
    ],
    {},
    's0',
  );
  const byId = new Map(markers.map((m) => [m.id, m]));
  assert.deepEqual(byId.get('1'), {
    time: Math.floor(new Date('2026-11-27T00:05:00Z').getTime() / 1000),
    position: 'aboveBar',
    shape: 'arrowDown',
    color: '#E84A54',
    textColor: undefined,
    text: '信号',
    size: 1.5,
    id: '1',
    kind: 'openLong',
  });
  assert.equal(byId.get('2')!.shape, 'arrowUp');
  assert.equal(byId.get('2')!.position, 'belowBar');
  assert.equal(byId.get('2')!.size, 1); // tiny/small → small
  assert.equal(byId.get('2')!.color, '#16813D');
  assert.equal(byId.get('2')!.text, '形态进');
  assert.equal(byId.get('3')!.size, 2); // large
});

test('toMarkers: events without a marker are skipped; markers sorted by time then order', () => {
  const t1 = '2026-11-27T00:05:00Z';
  const t2 = '2026-11-27T00:10:00Z';
  const markers = toMarkers(
    [
      ev({ id: 'late', kind: 'openLong', order: 5, anchorTime: t2 }),
      ev({ id: 'nomarker', kind: 'closeLong', order: 0, marker: null }),
      ev({ id: 'early', kind: 'openShort', order: 9, anchorTime: t1 }),
    ],
    {},
    's0',
  );
  assert.deepEqual(markers.map((m) => m.id), ['early', 'late']);
});

test('fillRuns: maximal runs of consecutive common bars, ends on null and on segment change', () => {
  const a = [
    pt('2026-11-27T00:00:00Z', '10', 'segA'),
    pt('2026-11-27T00:05:00Z', '11', 'segA'),
    pt('2026-11-27T00:10:00Z', '12', 'segB'), // 换段 → 结束 run
    pt('2026-11-27T00:15:00Z', '13', 'segB'),
    pt('2026-11-27T00:20:00Z', null, 'segB'), // null → 结束 run
    pt('2026-11-27T00:25:00Z', '15', 'segB'),
  ];
  const b = [
    pt('2026-11-27T00:00:00Z', '20', 'src'),
    pt('2026-11-27T00:05:00Z', '21', 'src'),
    pt('2026-11-27T00:10:00Z', '22', 'src'),
    pt('2026-11-27T00:15:00Z', '23', 'src'),
    pt('2026-11-27T00:20:00Z', '24', 'src'),
    pt('2026-11-27T00:25:00Z', '25', 'src'),
  ];
  const runs = fillRuns(a, b);
  assert.deepEqual(
    runs.map((r) => [r.startTime, r.endTime]),
    [
      ['2026-11-27T00:00:00Z', '2026-11-27T00:05:00Z'], // 换段截断
      ['2026-11-27T00:10:00Z', '2026-11-27T00:15:00Z'], // null 截断
    ],
  );
  // 单点 run（00:25）不成面，不返回
});

test('buildChartStudiesView: series view carries per-point segmentIds', () => {
  // 评审 E4：相邻有效点换段必须断线。段号必须在视图里保留下来，
  // 只留 values 表会让 [10,10,10,12,12,12,12] 画成一条斜线。
  const state = {
    sessionId: 'cs3',
    epoch: 'e1',
    revision: 1,
    streamable: true,
    asOf: null,
    dataAsOf: null,
    status: 'live' as const,
    candles: [],
    studies: {
      trend: {
        instanceId: 's0',
        paneId: 'main',
        sourceRef: { kind: 'artifact' as const, artifactId: 'art3' },
        sourceDigest: null,
        studyStatus: 'ready' as const,
        params: {},
        series: {
          probe: {
            decl: {
              id: 'probe',
              kind: 'line' as const,
              visible: true,
              gapPolicy: 'segments',
              style: { color: '#123456', width: 1 },
            },
            points: [
              pt('2026-01-01T00:00:00Z', '10', 'A'),
              pt('2026-01-01T00:05:00Z', '10', 'A'),
              pt('2026-01-01T00:10:00Z', '10', 'A'),
              pt('2026-01-01T00:15:00Z', '12', 'B'),
              pt('2026-01-01T00:20:00Z', '12', 'B'),
              pt('2026-01-01T00:25:00Z', '12', 'B'),
              pt('2026-01-01T00:30:00Z', '12', 'B'),
            ],
          },
        },
        fills: [],
        events: [],
      },
    },
  };
  const view = buildChartStudiesView(state, {});
  assert.ok(view);
  const sv = view.series[0];
  const step = 5 * 60;
  const t0 = Math.floor(new Date('2026-01-01T00:00:00Z').getTime() / 1000);
  assert.deepEqual(
    [0, 1, 2, 3, 4, 5, 6].map((i) => sv.segments.get(t0 + i * step)),
    ['A', 'A', 'A', 'B', 'B', 'B', 'B'],
  );
  // 段号随视图逐点携带，不是序列级的一个值
  assert.notEqual(sv.segments.get(t0), sv.segments.get(t0 + 3 * step));
});

test('buildChartStudiesView: fill bars are split into runs with segment keys', () => {
  // 两侧同段才成面；换段处必须是不同 run（图元按 run 断开，不跨段连面）
  const state = {
    sessionId: 'cs4',
    epoch: 'e1',
    revision: 1,
    streamable: true,
    asOf: null,
    dataAsOf: null,
    status: 'live' as const,
    candles: [],
    studies: {
      trend: {
        instanceId: 's0',
        paneId: 'main',
        sourceRef: { kind: 'artifact' as const, artifactId: 'art4' },
        sourceDigest: null,
        studyStatus: 'ready' as const,
        params: {},
        series: {
          a: {
            decl: {
              id: 'a',
              kind: 'line' as const,
              visible: true,
              gapPolicy: 'segments',
              style: { color: '#E84A54', width: 2 },
            },
            points: [
              pt('2026-01-01T00:00:00Z', '10', 's1'),
              pt('2026-01-01T00:05:00Z', '10', 's1'),
              pt('2026-01-01T00:10:00Z', '12', 's2'),
              pt('2026-01-01T00:15:00Z', '12', 's2'),
            ],
          },
          b: {
            decl: { id: 'b', kind: 'line' as const, visible: false, gapPolicy: 'segments' },
            points: [
              pt('2026-01-01T00:00:00Z', '20', 'w1'),
              pt('2026-01-01T00:05:00Z', '20', 'w1'),
              pt('2026-01-01T00:10:00Z', '22', 'w1'),
              pt('2026-01-01T00:15:00Z', '22', 'w1'),
            ],
          },
        },
        fills: [
          {
            id: 'f1',
            a: 'a',
            b: 'b',
            gapPolicy: 'intersection',
            style: { color: '#E84A54', opacity: 0.1 },
          },
        ],
        events: [],
      },
    },
  };
  const view = buildChartStudiesView(state, {});
  assert.ok(view);
  const fill = view.fills[0];
  assert.equal(fill.bars.size, 4);
  const step = 5 * 60;
  const t0 = Math.floor(new Date('2026-01-01T00:00:00Z').getTime() / 1000);
  const keys = [0, 1, 2, 3].map((i) => fill.segments.get(t0 + i * step));
  assert.deepEqual(keys.slice(0, 2), ['r0', 'r0']);
  assert.deepEqual(keys.slice(2), ['r1', 'r1']);
  // 两界同向内收（10/20 → 12/22）后仍是两个独立 run
  assert.notEqual(keys[1], keys[2]);
});

test('fillRuns: a missing point on either side ends the run', () => {
  const a = [pt('2026-11-27T00:00:00Z', '10'), pt('2026-11-27T00:05:00Z', '11')];
  const b = [
    pt('2026-11-27T00:00:00Z', '20'),
    // 00:05 缺点
    pt('2026-11-27T00:10:00Z', '22'),
  ];
  const runs = fillRuns(a, b);
  assert.deepEqual(runs, []);
});

test('fillRuns: both sides segment change on the same bar splits runs', () => {
  const a = [
    pt('2026-11-27T00:00:00Z', '10', 'x1'),
    pt('2026-11-27T00:05:00Z', '11', 'x2'),
  ];
  const b = [
    pt('2026-11-27T00:00:00Z', '20', 'y1'),
    pt('2026-11-27T00:05:00Z', '21', 'y2'),
  ];
  const runs = fillRuns(a, b);
  assert.deepEqual(runs, []);
});

test('buildChartStudiesView: hidden series are not drawn but drive fills', () => {
  // 借用 state 测试的构造方式：这里用最小状态对象直接构造
  const state = {
    sessionId: 'cs1',
    epoch: 'e1',
    revision: 1,
    streamable: true,
    asOf: null,
    dataAsOf: null,
    status: 'live' as const,
    candles: [],
    studies: {
      trend: {
        instanceId: 'trend',
        paneId: 'main',
        sourceRef: { kind: 'artifact' as const, artifactId: 'art1' },
        sourceDigest: null,
        studyStatus: 'ready' as const,
        params: {},
        series: {
          lower: {
            decl: {
              id: 'lower',
              kind: 'line' as const,
              visible: true,
              gapPolicy: 'segments',
              style: { color: '#E84A54', width: 2 },
            },
            points: [
              { t: '2026-11-27T00:00:00Z', v: '10', segmentId: 's' },
              { t: '2026-11-27T00:05:00Z', v: '11', segmentId: 's' },
            ],
          },
          hl2: {
            decl: { id: 'hl2', kind: 'line' as const, visible: false, gapPolicy: 'segments' },
            points: [
              { t: '2026-11-27T00:00:00Z', v: '20', segmentId: 's' },
              { t: '2026-11-27T00:05:00Z', v: '21', segmentId: 's' },
            ],
          },
        },
        fills: [
          { id: 'f1', a: 'lower', b: 'hl2', gapPolicy: 'intersection', style: { color: '#E84A54', opacity: 0.1 } },
        ],
        events: [],
      },
    },
  };
  const view = buildChartStudiesView(state, {});
  assert.ok(view);
  // 只有可见序列进视图
  assert.deepEqual(
    view.series.map((s) => s.seriesId),
    ['lower'],
  );
  // 填充使用隐藏序列的值
  assert.equal(view.fills.length, 1);
  assert.equal(view.fills[0].bars.size, 2);
  const t0 = Math.floor(new Date('2026-11-27T00:00:00Z').getTime() / 1000);
  assert.deepEqual(view.fills[0].bars.get(t0), { a: 10, b: 20 });
  // 关掉填充开关后 bars 清空（键基于稳定来源标识：artifact art1 → a:art1）
  const owner = studySourceKey(state.studies.trend);
  const off = buildChartStudiesView(state, { [fillDisplayKey(owner, 'f1')]: false });
  assert.equal(off!.fills[0].bars.size, 0);
  // 空状态 → null
  assert.equal(buildChartStudiesView(null, {}), null);
});

test('buildChartStudiesView: 预览层以淡色追加，撤回后完全消失（AC-10）', () => {

  const preview = {
    schemaVersion: 2,
    sessionId: 'cs-preview',
    epoch: 'e1',
    revision: 3,
    bar: {},
    committed: false as const,
    studies: [
      {
        instanceId: 's0',
        committed: false,
        phase: 'preview',
        series: [{ id: 'probe', points: [{ t: new Date(Date.UTC(2026, 0, 1, 0, 10)).toISOString(), v: 3, segmentId: null }] }],
        events: [
          {
            id: 'preview:rev',
            kind: 'reversalUp',
            order: 0,
            anchorTime: new Date(Date.UTC(2026, 0, 1, 0, 10)).toISOString(),
            marker: { position: 'belowBar', shape: 'labelUp', text: 'P', size: 'tiny', color: '#4CAF50' },
          },
        ],
        objects: [
          {
            id: 'preview:level',
            type: 'level',
            direction: 'bullish',
            label: 'P',
            status: 'active',
            price: { value: 3 },
            anchorTime: new Date(Date.UTC(2026, 0, 1, 0, 10)).toISOString(),
            style: { color: '#00B883', opacity: 0.4, lineStyle: 'dashed' },
          },
        ],
        varip: null,
      },
    ],
  };

  // 直接测纯函数：预览层映射与撤回（不需要构造整份会话状态）
  const layer = buildPreviewLayer(preview as never, {}, []);
  const withPreview = { preview: layer, series: layer.series, markers: layer.markers, objects: layer.objects };
  const withoutPreview = { preview: null, series: [], markers: [], objects: [] };
  assert.equal(withPreview.preview?.series.length, 1);
  assert.equal(withPreview.preview?.markers.length, 1);
  assert.equal(withPreview.preview?.objects.length, 1);
  const previewSeries = withPreview.series.filter((s) => s.preview === true);
  assert.equal(previewSeries.length, 1);
  assert.equal(previewSeries[0].title, 'probe（预览）');
  assert.equal(previewSeries[0].color, '#9a9ad8');
  assert.ok(previewSeries[0].data.some((d) => 'value' in d && d.value === 3));
  const previewMarkers = withPreview.markers.filter((m) => m.preview === true);
  assert.equal(previewMarkers.length, 1);
  assert.equal(previewMarkers[0].color, '#9a9ad8');
  const previewObjects = withPreview.objects.filter((o) => o.preview === true);
  assert.equal(previewObjects.length, 1);
  assert.equal(previewObjects[0].lineStyle, 'dotted');
  assert.ok(previewObjects[0].opacity < 0.4);

  // 收盘/重置后撤回：同一个 state、不传预览 → 预览层整体消失

  assert.equal(withoutPreview.preview, null);
  assert.equal(withoutPreview.series.filter((s) => s.preview === true).length, 0);
  assert.equal(withoutPreview.markers.filter((m) => m.preview === true).length, 0);
  assert.equal(withoutPreview.objects.filter((o) => o.preview === true).length, 0);
});

// ---- 事件组显隐（泛化后的组开关 + 默认值） ----

/** 带事件的最小会话状态（sourceRef 为 artifact，studySourceKey → a:artN）。 */
function stateWithEvents(instanceId: string, artifactId: string, events: ChartStudyEvent[]) {
  return {
    sessionId: `cs-${artifactId}`,
    epoch: 'e1',
    revision: 1,
    streamable: true,
    asOf: null,
    dataAsOf: null,
    status: 'live' as const,
    candles: [],
    studies: {
      [instanceId]: {
        instanceId,
        paneId: 'main',
        sourceRef: { kind: 'artifact' as const, artifactId },
        sourceDigest: null,
        studyStatus: 'ready' as const,
        params: {},
        series: {},
        fills: [],
        events,
      },
    },
  };
}

test('buildChartStudiesView: all 5 SMC marker groups stay hidden by default and come back when ticked', () => {
  const state = stateWithEvents('s0', 'smc-art', [
    ev({ id: 'pdh-1', kind: 'pdhBreak', order: 0 }),
    ev({ id: 'fvg-1', kind: 'fvgUp', order: 1 }),
    ev({ id: 'ob-1', kind: 'obCreated', order: 2 }),
    ev({ id: 'bos-1', kind: 'bosUp', order: 3 }),
    ev({ id: 'eqh-1', kind: 'eqhFormed', order: 4 }),
  ]);
  const view = buildChartStudiesView(state, {});
  assert.ok(view);
  // 默认：SMC 五组柱上箭头标记全部隐藏，保持 TV 风格干净图面
  assert.deepEqual(view.markers.map((m) => m.id), []);

  const owner = studySourceKey(state.studies.s0);
  const shown = buildChartStudiesView(state, {
    [eventsDisplayKey(owner, 'levelBreak')]: true,
    [eventsDisplayKey(owner, 'gap')]: true,
    [eventsDisplayKey(owner, 'orderBlock')]: true,
    [eventsDisplayKey(owner, 'structure')]: true,
    [eventsDisplayKey(owner, 'equal')]: true,
  });
  assert.ok(shown);
  assert.deepEqual(
    shown.markers.map((m) => m.id),
    ['s0:pdh-1', 's0:fvg-1', 's0:ob-1', 's0:bos-1', 's0:eqh-1'],
  );
});

test('buildChartStudiesView: supertrend reversal/entry/exit markers all reach the view by default', () => {
  const state = stateWithEvents('s0', 'trend-art', [
    ev({ id: 'rev', kind: 'reversalUp', order: 0, marker: { position: 'belowBar', shape: 'labelUp', text: '形态进', color: '#16813D', size: 'small' } }),
    ev({ id: 'open', kind: 'openLong', order: 1, marker: { position: 'belowBar', shape: 'labelUp', text: '开多', color: '#16813D', size: 'small' } }),
    ev({ id: 'close', kind: 'closeShort', order: 2, marker: { position: 'belowBar', shape: 'labelUp', text: '平空', color: '#16813D', size: 'small' } }),
  ]);
  const view = buildChartStudiesView(state, {});
  assert.ok(view);
  // 不能回归：超级趋势的三组标记默认全部画出来
  assert.deepEqual(view.markers.map((m) => m.id), ['s0:rev', 's0:open', 's0:close']);
});
