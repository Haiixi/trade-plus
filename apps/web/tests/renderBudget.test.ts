import assert from 'node:assert/strict';
import test from 'node:test';
import {
  countObjects,
  L0_MAX_OBJECTS,
  L1_MAX_OBJECTS,
  resolveRenderPolicy,
  tierFor,
} from '../src/features/markets/renderBudget.ts';
import type { ChartStudiesView } from '../src/features/markets/chartStudyRender.ts';

function viewWith(options: {
  markers?: number;
  lineSegments?: number;
  fillRuns?: number;
  fillsHidden?: boolean;
}): ChartStudiesView {
  const markerCount = options.markers ?? 0;
  const lineSegments = options.lineSegments ?? 0;
  const fillRuns = options.fillRuns ?? 0;
  const values = new Map<number, number>();
  const segments = new Map<number, string>();
  for (let i = 0; i < lineSegments; i++) {
    values.set(1000 + i, 10 + i * 0.01);
    segments.set(1000 + i, `s${i}`);
  }
  const bars = new Map<number, { a: number; b: number }>();
  const fillSegs = new Map<number, string>();
  for (let i = 0; i < fillRuns; i++) {
    bars.set(2000 + i, { a: 10, b: 20 });
    fillSegs.set(2000 + i, `r${i}`);
  }
  return {
    series: [
      {
        instanceId: 'i',
        seriesId: 's',
        kind: 'line',
        title: 's',
        color: '#fff',
        width: 1,
        visible: true,
        display: true,
        data: [],
        values,
        segments,
      },
    ],
    fills: [
      {
        instanceId: 'i',
        fillId: 'f',
        color: '#fff',
        opacity: 0.1,
        display: options.fillsHidden ? false : true,
        bars,
        segments: fillSegs,
      },
    ],
    markers: Array.from({ length: markerCount }, (_, i) => ({
      time: (3000 + i) as never,
      position: 'aboveBar' as const,
      shape: 'arrowDown' as const,
      color: '#f00',
      size: 1,
      id: `m${i}`,
    })),
    eventsByTime: new Map(),
  };
}

test('tierFor: boundaries are 200 / 900 inclusive on the lower tier', () => {
  assert.equal(L0_MAX_OBJECTS, 200);
  assert.equal(L1_MAX_OBJECTS, 900);
  assert.equal(tierFor(0), 'L0');
  assert.equal(tierFor(200), 'L0');
  assert.equal(tierFor(201), 'L1');
  assert.equal(tierFor(900), 'L1');
  assert.equal(tierFor(901), 'L2');
  assert.equal(tierFor(1500), 'L2');
});

test('countObjects: markers + line segments + visible fill runs', () => {
  const counts = countObjects(viewWith({ markers: 58, lineSegments: 40, fillRuns: 12 }));
  assert.deepEqual(counts, { markers: 58, lineSegments: 40, fillRuns: 12, objects: 0, total: 110 });
  // 关掉的填充不计入（它本来就不画）
  const hidden = countObjects(viewWith({ markers: 0, lineSegments: 1, fillRuns: 12, fillsHidden: true }));
  assert.deepEqual(hidden, { markers: 0, lineSegments: 1, fillRuns: 0, objects: 0, total: 1 });
  assert.deepEqual(countObjects(null), { markers: 0, lineSegments: 0, fillRuns: 0, objects: 0, total: 0 });
});

test('resolveRenderPolicy: L0 never degrades, even while interacting', () => {
  for (const interacting of [false, true]) {
    const policy = resolveRenderPolicy(200, interacting);
    assert.deepEqual(policy, { tier: 'L0', showLabels: true, showFills: true, showHint: false });
  }
});

test('resolveRenderPolicy: L1 hides labels and fills only during interaction', () => {
  assert.deepEqual(resolveRenderPolicy(201, false), {
    tier: 'L1',
    showLabels: true,
    showFills: true,
    showHint: false,
  });
  assert.deepEqual(resolveRenderPolicy(900, true), {
    tier: 'L1',
    showLabels: false,
    showFills: false,
    showHint: false,
  });
});

test('resolveRenderPolicy: L2 always hides labels and fills and shows the hint', () => {
  for (const interacting of [false, true]) {
    const policy = resolveRenderPolicy(901, interacting);
    assert.equal(policy.tier, 'L2');
    assert.equal(policy.showLabels, false);
    assert.equal(policy.showFills, false);
    assert.equal(policy.showHint, true);
  }
});

test('resolveRenderPolicy: object layer tiers by its own count, not the global total', () => {
  // 全局总数 1000（如事件标记 904 + 对象 96）→ L2：全局 showLabels=false（隐藏事件标记）
  const global = resolveRenderPolicy(1000, false);
  assert.equal(global.tier, 'L2');
  assert.equal(global.showLabels, false);
  assert.equal(global.showFills, false);
  assert.equal(global.showHint, true);
  // 对象自身只有 96 个 → L0：对象层 showLabels/showFills 全量，不被事件数量连带降级
  const objects = resolveRenderPolicy(96, false);
  assert.equal(objects.tier, 'L0');
  assert.equal(objects.showLabels, true);
  assert.equal(objects.showFills, true);
});

test('resolveRenderPolicy: 500 objects hide while interacting, restore once settled', () => {
  // 交互中（L1）：对象不画标签，色带只画边框不上填充（level 线条照画）
  const interacting = resolveRenderPolicy(500, true);
  assert.equal(interacting.tier, 'L1');
  assert.equal(interacting.showLabels, false);
  assert.equal(interacting.showFills, false);
  // 落定（140ms 后）：对象标签与色带填充恢复
  const settled = resolveRenderPolicy(500, false);
  assert.equal(settled.tier, 'L1');
  assert.equal(settled.showLabels, true);
  assert.equal(settled.showFills, true);
});
