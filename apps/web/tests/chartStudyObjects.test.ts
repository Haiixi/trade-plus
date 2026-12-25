import assert from 'node:assert/strict';
import test from 'node:test';
import {
  applyPatch,
  applySnapshot,
  mergeHistoryPage,
  studySourceKey,
} from '../src/features/markets/chartStudyState.ts';
import {
  buildChartStudiesView,
  objectsDisplayKey,
  objectOutsideViewport,
} from '../src/features/markets/chartStudyRender.ts';
import { objectContentSig } from '../src/features/markets/chartStudySignature.ts';
import { countObjects } from '../src/features/markets/renderBudget.ts';
import type { ChartStudyObject, ChartStudySnapshot } from '../src/features/markets/chartStudiesApi.ts';

function snapshot(objects: ChartStudyObject[], extra: ChartStudyObject[] = []): ChartStudySnapshot {
  const all = [...objects, ...extra];
  return {
    schemaVersion: 2,
    sessionId: 's1',
    epoch: 'e1',
    revision: 1,
    snapshotToken: 'tok',
    streamable: false,
    asOf: '2026-11-27T00:00:00Z',
    dataAsOf: '2026-11-27T00:00:00Z',
    calendar: { id: 'crypto-24x7', version: '1', timeZone: 'UTC' },
    candles: [
      {
        openTime: '2026-11-27T00:00:00Z',
        closeTime: '2026-11-27T00:05:00Z',
        open: '100',
        high: '101',
        low: '99',
        close: '100.5',
        volume: '10',
        state: 'confirmed',
      },
    ],
    studies: [
      {
        instanceId: 's0',
        paneId: 'main',
        sourceRef: { kind: 'artifact', artifactId: 'a1' },
        status: 'ready',
        params: {},
        series: [],
        fills: [],
        objects: all,
        events: [],
      },
    ],
  } as ChartStudySnapshot;
}

function block(overrides: Partial<ChartStudyObject> = {}): ChartStudyObject {
  return {
    id: 'ob:1',
    type: 'orderBlock',
    scope: 'swing',
    direction: 'bullish',
    label: 'OB',
    status: 'active',
    price: { top: 110, bottom: 100 },
    style: { color: '#00B883', opacity: 0.12, lineStyle: 'dashed' },
    anchorTime: '2026-11-27T00:00:00Z',
    ...overrides,
  };
}

test('band 对象进入视图：价格几何、颜色、锚点秒数都保留', () => {
  const state = applySnapshot(null, snapshot([block()]));
  const view = buildChartStudiesView(state, {});
  assert.ok(view);
  assert.equal(view.objects.length, 1);
  const obj = view.objects[0];
  assert.equal(obj.id, 'ob:1');
  assert.equal(obj.type, 'orderBlock');
  assert.deepEqual(obj.price, { top: 110, bottom: 100 });
  assert.equal(obj.color, '#00B883');
  assert.equal(obj.opacity, 0.12);
  assert.equal(obj.lineStyle, 'dashed');
  assert.equal(obj.anchorSec, Math.floor(Date.parse('2026-11-27T00:00:00Z') / 1000));
  assert.equal(obj.endSec, null);
  assert.equal(obj.display, true);
});

test('level 对象用 value 几何；缺省颜色按方向回退', () => {
  const state = applySnapshot(
    null,
    snapshot([
      block({ id: 'bos:1', type: 'bos', label: 'BOS', price: { value: 101.5 }, style: undefined, direction: 'bullish' }),
      block({ id: 'choch:1', type: 'choch', label: 'CHoCH', price: { value: 99 }, style: undefined, direction: 'bearish' }),
    ]),
  );
  const view = buildChartStudiesView(state, {});
  assert.ok(view);
  const byId = new Map(view.objects.map((o) => [o.id, o]));
  assert.deepEqual(byId.get('bos:1')?.price, { value: 101.5 });
  assert.equal(byId.get('bos:1')?.color, '#00B883');
  assert.equal(byId.get('choch:1')?.color, '#E84A54');
});

test('已删除对象不进视图；非法价格几何被丢弃', () => {
  const state = applySnapshot(
    null,
    snapshot([
      block({ id: 'ob:deleted', status: 'deleted' }),
      block({ id: 'ob:bad', price: { top: 90, bottom: 100 } as unknown as ChartStudyObject['price'] }),
      block({ id: 'ob:nan', price: { value: Number.NaN } }),
      block({ id: 'ob:ok' }),
    ]),
  );
  const view = buildChartStudiesView(state, {});
  assert.ok(view);
  assert.deepEqual(
    view.objects.map((o) => o.id),
    ['ob:ok'],
  );
});

test('对象图层显隐按类型分组切换（键基于稳定来源标识）', () => {
  const state = applySnapshot(null, snapshot([block(), block({ id: 'bos:1', type: 'bos', price: { value: 101 } })]));
  const owner = studySourceKey(state.studies.s0);
  assert.equal(owner, 'a:a1');
  const view = buildChartStudiesView(state, { [objectsDisplayKey(owner, 'orderBlock')]: false });
  assert.ok(view);
  const byId = new Map(view.objects.map((o) => [o.id, o]));
  assert.equal(byId.get('ob:1')?.display, false);
  assert.equal(byId.get('bos:1')?.display, true);
});

test('对象类别开关：关闭 zone 类别后三个 type 的对象都不可见', () => {
  const state = applySnapshot(
    null,
    snapshot([
      block({ id: 'zone:p', type: 'premiumZone', price: { value: 103 } }),
      block({ id: 'zone:d', type: 'discountZone', price: { value: 97 } }),
      block({ id: 'zone:e', type: 'equilibrium', price: { value: 100 } }),
    ]),
  );
  const owner = studySourceKey(state.studies.s0);
  // 默认全部可见
  const on = buildChartStudiesView(state, {});
  assert.ok(on);
  assert.deepEqual(on.objects.map((o) => o.display), [true, true, true]);
  // 一个类别开关写该类别全部 type 的键：三个 type 一起隐藏
  const off = buildChartStudiesView(state, {
    [objectsDisplayKey(owner, 'premiumZone')]: false,
    [objectsDisplayKey(owner, 'discountZone')]: false,
    [objectsDisplayKey(owner, 'equilibrium')]: false,
  });
  assert.ok(off);
  assert.deepEqual(off.objects.map((o) => o.display), [false, false, false]);
});

test('band 先画、level 后画，同类按锚点升序', () => {
  const state = applySnapshot(
    null,
    snapshot([
      block({ id: 'level:late', type: 'bos', price: { value: 100 }, anchorTime: '2026-11-27T00:10:00Z' }),
      block({ id: 'band:late', price: { top: 105, bottom: 101 }, anchorTime: '2026-11-27T00:20:00Z' }),
      block({ id: 'band:early', price: { top: 103, bottom: 99 }, anchorTime: '2026-11-27T00:00:00Z' }),
    ]),
  );
  const view = buildChartStudiesView(state, {});
  assert.ok(view);
  assert.deepEqual(
    view.objects.map((o) => o.id),
    ['band:early', 'band:late', 'level:late'],
  );
});

test('对象计入渲染预算的对象数', () => {
  const state = applySnapshot(null, snapshot([block(), block({ id: 'bos:1', type: 'bos', price: { value: 101 } })]));
  const view = buildChartStudiesView(state, {});
  const counts = countObjects(view);
  assert.equal(counts.objects, 2);
  assert.equal(counts.total, 2);
});

test('对象签名对状态、几何、颜色、显隐敏感，对顺序不敏感于同内容', () => {
  const base = applySnapshot(null, snapshot([block()]));
  const viewBase = buildChartStudiesView(base, {});
  assert.ok(viewBase);
  const sigBase = objectContentSig(viewBase.objects);

  const mitigated = applySnapshot(null, snapshot([block({ status: 'mitigated' })]));
  const viewMitigated = buildChartStudiesView(mitigated, {});
  assert.ok(viewMitigated);
  assert.notEqual(objectContentSig(viewMitigated.objects), sigBase);

  const moved = applySnapshot(null, snapshot([block({ price: { top: 111, bottom: 100 } })]));
  const viewMoved = buildChartStudiesView(moved, {});
  assert.ok(viewMoved);
  assert.notEqual(objectContentSig(viewMoved.objects), sigBase);

  const hidden = buildChartStudiesView(base, { [objectsDisplayKey(studySourceKey(base.studies.s0), 'orderBlock')]: false });
  assert.ok(hidden);
  assert.notEqual(objectContentSig(hidden.objects), sigBase);

  // 同一内容重复计算稳定
  const viewAgain = buildChartStudiesView(
    applySnapshot(null, snapshot([block()])),
    {},
  );
  assert.ok(viewAgain);
  assert.equal(objectContentSig(viewAgain.objects), sigBase);
});

test('快照更新时被删除的对象从状态里移除', () => {
  const first = applySnapshot(null, snapshot([block()]));
  assert.deepEqual(Object.keys(first.studies.s0.objects), ['ob:1']);
  const second = applySnapshot(first, snapshot([block({ status: 'deleted' })]));
  assert.deepEqual(Object.keys(second.studies.s0.objects), []);
});

test('历史页对象按 id 合并：补入新对象、忽略已有、deleted 移除', () => {
  const state = applySnapshot(null, snapshot([block()]));
  const page = {
    sessionId: state.sessionId,
    epoch: state.epoch,
    nextCursor: null,
    candles: [],
    studies: [
      {
        instanceId: 's0',
        points: {},
        events: [],
        objects: [
          // 已有对象：实时侧优先，不被历史页覆盖
          block({ status: 'mitigated' }),
          // 新对象：补入
          block({ id: 'bos:history', type: 'bos', price: { value: 99 } }),
        ],
      },
    ],
  };
  const merged = mergeHistoryPage(state, page);
  assert.equal(merged.accepted, true);
  const objects = merged.state.studies.s0.objects;
  assert.deepEqual(Object.keys(objects).sort(), ['bos:history', 'ob:1']);
  assert.equal(objects['ob:1'].status, 'active');
  assert.deepEqual(objects['bos:history'].price, { value: 99 });

  const deletePage = {
    ...page,
    studies: [
      {
        instanceId: 's0',
        points: {},
        events: [],
        objects: [block({ status: 'deleted' })],
      },
    ],
  };
  const removed = mergeHistoryPage(state, deletePage);
  assert.deepEqual(Object.keys(removed.state.studies.s0.objects), []);
});
test('对象 patch：upsert 新增/更新、delete 移除、status=deleted 视为移除', () => {
  const state = applySnapshot(null, snapshot([block()]));
  const patchedResult = applyPatch(state, {
    schemaVersion: 2,
    sessionId: state.sessionId,
    epoch: state.epoch,
    revision: state.revision + 1,
    baseRevision: state.revision,
    ops: [
      { op: 'object.upsert', instanceId: 's0', row: block({ id: 'bos:live', type: 'bos', price: { value: 101 } }) },
      { op: 'object.upsert', instanceId: 's0', row: block({ status: 'mitigated' }) },
    ],
  });
  const patched = patchedResult.state!;
  const objects = patched.studies.s0.objects;
  assert.deepEqual(Object.keys(objects).sort(), ['bos:live', 'ob:1']);
  assert.equal(objects['ob:1'].status, 'mitigated');

  const deletedResult = applyPatch(patched, {
    schemaVersion: 2,
    sessionId: state.sessionId,
    epoch: state.epoch,
    revision: state.revision + 2,
    baseRevision: state.revision + 1,
    ops: [
      { op: 'object.delete', instanceId: 's0', id: 'bos:live' },
      { op: 'object.upsert', instanceId: 's0', row: block({ id: 'ob:1', status: 'deleted' }) },
    ],
  });
  const deleted = deletedResult.state!;
  assert.deepEqual(Object.keys(deleted.studies.s0.objects), []);
});
test('startSec: 无 firstVisibleTime → null，从锚点起画', () => {
  const state = applySnapshot(null, snapshot([block({ id: 'ob:nofv' })]));
  const view = buildChartStudiesView(state, {});
  assert.ok(view);
  const obj = view.objects.find((o) => o.id === 'ob:nofv');
  assert.ok(obj);
  assert.equal(obj.startSec, null);
  assert.equal(obj.anchorSec, Math.floor(Date.parse('2026-11-27T00:00:00Z') / 1000));
});

test('startSec: 早于等于锚点 → null；晚于锚点 → 取该值，anchorSec 不动', () => {
  const anchor = '2026-11-27T00:00:00Z';
  const state = applySnapshot(
    null,
    snapshot([
      block({ id: 'ob:equal', firstVisibleTime: anchor }),
      block({ id: 'ob:earlier', firstVisibleTime: '2026-11-26T23:00:00Z' }),
      block({ id: 'ob:later', firstVisibleTime: '2026-11-27T00:05:00Z' }),
    ]),
  );
  const view = buildChartStudiesView(state, {});
  assert.ok(view);
  const byId = new Map(view.objects.map((o) => [o.id, o]));
  assert.equal(byId.get('ob:equal')?.startSec, null);
  assert.equal(byId.get('ob:earlier')?.startSec, null);
  assert.equal(byId.get('ob:later')?.startSec, Math.floor(Date.parse('2026-11-27T00:05:00Z') / 1000));
  // 锚点字段保持原值：排序与签名继续用 anchorSec
  assert.equal(byId.get('ob:later')?.anchorSec, Math.floor(Date.parse(anchor) / 1000));
});

test('startSec: 对象签名对 firstVisibleTime 敏感（首次可见变化必须重绘）', () => {
  const early = buildChartStudiesView(
    applySnapshot(null, snapshot([block({ firstVisibleTime: '2026-11-27T00:05:00Z' })])),
    {},
  );
  const late = buildChartStudiesView(
    applySnapshot(null, snapshot([block({ firstVisibleTime: '2026-11-27T00:10:00Z' })])),
    {},
  );
  assert.ok(early);
  assert.ok(late);
  assert.notEqual(objectContentSig(late.objects), objectContentSig(early.objects));
});

test('objectOutsideViewport: 起点滚出右边界或失效点在可视区左侧之外 → 裁剪', () => {
  // 画布宽 800：起点与失效点都在可视区内 → 不裁
  assert.equal(objectOutsideViewport(10, 500, 800), false);
  // 失效点横坐标 < 0：整个对象在可视区左侧之外
  assert.equal(objectOutsideViewport(-260, -20, 800), true);
  // 失效点恰好 = 0：仍可见（半个像素），不裁
  assert.equal(objectOutsideViewport(-260, 0, 800), false);
  // 起点超出画布右边界
  assert.equal(objectOutsideViewport(801, null, 800), true);
  // 起点恰在右边界 = 宽度：未超出，不裁
  assert.equal(objectOutsideViewport(800, null, 800), false);
  // 失效点不在数据内（null）且起点在可视区内 → 无法判定，不裁
  assert.equal(objectOutsideViewport(10, null, 800), false);
});

test('meta 视觉字段透传到 ChartStudyObjectView 并影响 objectContentSig', () => {
  const state = applySnapshot(
    null,
    snapshot([
      block({
        id: 'sw:1',
        type: 'swingHigh',
        price: { value: 112 },
        meta: { pointOnly: true },
      }),
      block({
        id: 'pdh:1',
        type: 'prevDayHigh',
        price: { value: 115 },
        meta: { extendRight: true, labelAlign: 'right' },
      }),
      block({
        id: 'fvg:1',
        type: 'fvgUp',
        price: { top: 108, bottom: 105 },
        meta: { extendBars: 3, borderless: true, hideLabel: true },
      }),
      block({
        id: 'zone:p',
        type: 'premiumZone',
        price: { top: 120, bottom: 110 },
        meta: { borderless: true, labelPos: 'topCenter' },
      }),
    ]),
  );
  const view = buildChartStudiesView(state, {});
  assert.ok(view);
  const byId = new Map(view.objects.map((o) => [o.id, o]));
  assert.equal(byId.get('sw:1')?.pointOnly, true);
  assert.equal(byId.get('pdh:1')?.extendRight, true);
  assert.equal(byId.get('pdh:1')?.labelAlign, 'right');
  assert.equal(byId.get('fvg:1')?.extendBars, 3);
  assert.equal(byId.get('fvg:1')?.borderless, true);
  assert.equal(byId.get('fvg:1')?.hideLabel, true);
  assert.equal(byId.get('zone:p')?.labelPos, 'topCenter');

  const sig1 = objectContentSig(view.objects);
  const mutated = buildChartStudiesView(
    applySnapshot(
      null,
      snapshot([
        block({
          id: 'sw:1',
          type: 'swingHigh',
          price: { value: 112 },
          meta: { pointOnly: false },
        }),
        block({
          id: 'pdh:1',
          type: 'prevDayHigh',
          price: { value: 115 },
          meta: { extendRight: true, labelAlign: 'right' },
        }),
        block({
          id: 'fvg:1',
          type: 'fvgUp',
          price: { top: 108, bottom: 105 },
          meta: { extendBars: 3, borderless: true, hideLabel: true },
        }),
        block({
          id: 'zone:p',
          type: 'premiumZone',
          price: { top: 120, bottom: 110 },
          meta: { borderless: true, labelPos: 'topCenter' },
        }),
      ]),
    ),
    {},
  );
  assert.ok(mutated);
  assert.notEqual(objectContentSig(mutated.objects), sig1);
});
