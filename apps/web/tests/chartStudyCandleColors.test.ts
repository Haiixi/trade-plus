import assert from 'node:assert/strict';
import test from 'node:test';
import { applySnapshot } from '../src/features/markets/chartStudyState.ts';
import { buildChartStudiesView } from '../src/features/markets/chartStudyRender.ts';
import type { ChartStudySnapshot } from '../src/features/markets/chartStudiesApi.ts';

function snapshot(candleColors: Record<string, string>): ChartStudySnapshot {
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
        objects: [],
        events: [],
        candleColors,
      },
    ],
  } as ChartStudySnapshot;
}

test('逐 bar 着色映射到 timeSec → 颜色', () => {
  const state = applySnapshot(null, snapshot({
    '2026-11-27T00:00:00Z': '#00B883',
    '2026-11-27T00:05:00Z': '#E84A54',
  }));
  const view = buildChartStudiesView(state, {});
  assert.ok(view);
  assert.equal(view.candleColors.size, 2);
  const t0 = Math.floor(Date.parse('2026-11-27T00:00:00Z') / 1000);
  assert.equal(view.candleColors.get(t0), '#00B883');
});

test('着色签名对颜色与时间敏感，空映射稳定', () => {
  const empty = buildChartStudiesView(applySnapshot(null, snapshot({})), {});
  assert.ok(empty);
  assert.equal(empty.candleColorsSig, '0|');

  const a = buildChartStudiesView(applySnapshot(null, snapshot({ '2026-11-27T00:00:00Z': '#00B883' })), {});
  const b = buildChartStudiesView(applySnapshot(null, snapshot({ '2026-11-27T00:00:00Z': '#E84A54' })), {});
  const c = buildChartStudiesView(applySnapshot(null, snapshot({ '2026-11-27T00:00:00Z': '#00B883' })), {});
  assert.ok(a && b && c);
  assert.notEqual(a.candleColorsSig, b.candleColorsSig);
  // 同内容重算稳定（effect 依赖按值比较，不会因 view 重建而全量 setData）
  assert.equal(a.candleColorsSig, c.candleColorsSig);
  assert.equal(c.candleColorsSig, `1|${a.candleColorsSig.split('|')[1]}`);
});

test('空颜色值被忽略', () => {
  const state = applySnapshot(null, snapshot({ '2026-11-27T00:00:00Z': '' }));
  const view = buildChartStudiesView(state, {});
  assert.ok(view);
  assert.equal(view.candleColors.size, 0);
});
