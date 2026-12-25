import assert from 'node:assert/strict';
import test from 'node:test';
import {
  fillContentSig,
  lineContentSig,
  segmentsSig,
  studyDataSig,
} from '../src/features/markets/chartStudySignature.ts';
import type {
  ChartStudyFillView,
  ChartStudySeriesView,
} from '../src/features/markets/chartStudyRender.ts';

const T0 = Math.floor(new Date('2026-11-27T00:00:00Z').getTime() / 1000);
const STEP = 300;

function fillView(bars: [number, number][], segKey = 'r0'): ChartStudyFillView {
  const map = new Map<number, { a: number; b: number }>();
  const segs = new Map<number, string>();
  bars.forEach(([a, b], i) => {
    map.set(T0 + i * STEP, { a, b });
    segs.set(T0 + i * STEP, segKey);
  });
  return {
    instanceId: 'i',
    fillId: 'f',
    color: '#E84A54',
    opacity: 0.1,
    display: true,
    bars: map,
    segments: segs,
  };
}

function lineView(values: number[], segments: string[]): ChartStudySeriesView {
  const data: ChartStudySeriesView['data'] = [];
  const valuesMap = new Map<number, number>();
  const segMap = new Map<number, string>();
  values.forEach((v, i) => {
    data.push({ time: (T0 + i * STEP) as never, value: v });
    valuesMap.set(T0 + i * STEP, v);
    segMap.set(T0 + i * STEP, segments[i]);
  });
  return {
    instanceId: 'i',
    seriesId: 's',
    kind: 'line',
    title: 's',
    color: '#E84A54',
    width: 2,
    visible: true,
    display: true,
    data,
    values: valuesMap,
    segments: segMap,
  };
}

test('fillContentSig: both bounds narrowing inward with the same sum still changes', () => {
  // 评审 E4 的回归：旧签名只用 (a + b)，[9,13] → [10,12] 总和不变，图元不重绘。
  const before = fillView([
    [9, 13],
    [9, 13],
    [9, 13],
  ]);
  const after = fillView([
    [10, 12],
    [10, 12],
    [10, 12],
  ]);
  assert.notEqual(fillContentSig(before, 'rgba(1,2,3,0.1)'), fillContentSig(after, 'rgba(1,2,3,0.1)'));
});

test('fillContentSig: single-side changes and segment/colour/visibility changes matter', () => {
  const base = fillView([
    [10, 12],
    [10, 12],
  ]);
  const aMoved = fillView([
    [10, 12],
    [11, 12],
  ]);
  const bMoved = fillView([
    [10, 12],
    [10, 13],
  ]);
  const otherRun = fillView(
    [
      [10, 12],
      [10, 12],
    ],
    'r1',
  );
  const sig = fillContentSig(base, 'rgba(1,2,3,0.1)');
  assert.notEqual(sig, fillContentSig(aMoved, 'rgba(1,2,3,0.1)'));
  assert.notEqual(sig, fillContentSig(bMoved, 'rgba(1,2,3,0.1)'));
  assert.notEqual(sig, fillContentSig(otherRun, 'rgba(1,2,3,0.1)'));
  assert.notEqual(sig, fillContentSig(base, 'rgba(1,2,3,0.2)'));
  assert.notEqual(sig, fillContentSig({ ...base, display: false }, 'rgba(1,2,3,0.1)'));
  // 同内容同颜色 → 同签名（不触发多余重绘）
  assert.equal(sig, fillContentSig(fillView([[10, 12], [10, 12]]), 'rgba(1,2,3,0.1)'));
});

test('lineContentSig: a segment change alone repaints even when values are identical', () => {
  // [10,10,10,12,12,12,12] 换段：A,A,A,B,B,B,B。段号变化必须进入签名。
  const values = [10, 10, 10, 12, 12, 12, 12];
  const split = ['A', 'A', 'A', 'B', 'B', 'B', 'B'];
  const joined = ['A', 'A', 'A', 'A', 'A', 'A', 'A'];
  const splitSig = lineContentSig(lineView(values, split));
  assert.notEqual(splitSig, lineContentSig(lineView(values, joined)));
  // 值变化、宽度、颜色、显隐同样进入签名
  assert.notEqual(splitSig, lineContentSig(lineView([10, 10, 10, 12, 12, 12, 13], split)));
  assert.notEqual(splitSig, lineContentSig({ ...lineView(values, split), width: 3 }));
  assert.notEqual(splitSig, lineContentSig({ ...lineView(values, split), color: '#000000' }));
  assert.notEqual(splitSig, lineContentSig({ ...lineView(values, split), display: false }));
  assert.equal(splitSig, lineContentSig(lineView(values, [...split])));
});

test('studyDataSig: whitespace and value points differ; float precision is exact', () => {
  const withValue = studyDataSig([{ time: T0 as never, value: 1.0000001 }]);
  const other = studyDataSig([{ time: T0 as never, value: 1.0000002 }]);
  const blank = studyDataSig([{ time: T0 as never }]);
  assert.notEqual(withValue, other); // 1e-7 的差异不能被四舍五入抹掉
  assert.notEqual(withValue, blank);
  assert.equal(blank, studyDataSig([{ time: T0 as never }]));
});

test('segmentsSig: empty map is stable and per-time segment changes differ', () => {
  assert.equal(segmentsSig(new Map()), segmentsSig(new Map()));
  const a = new Map([[T0, 'A']]);
  const b = new Map([[T0, 'B']]);
  assert.notEqual(segmentsSig(a), segmentsSig(b));
});
